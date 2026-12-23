#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=2.4,<3"]
# ///
"""Family meal prep as an MCP server, so any AI tool that speaks MCP can plan a week.

  uv run server/mealprep_server.py            for apps on this computer (stdio)
  uv run server/mealprep_server.py --http     as a web address, http://127.0.0.1:8000/mcp

All the planning comes from the skill's own plan_week.py and recipes.json; this file only exposes it as tools.
Plans go back and forth as plain JSON. Only the tools for this computer save anything, and only in one folder
(~/family-mealprep, or FAMILY_MEALPREP_DIR). Over --http nothing is stored.
"""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

SKILL = Path(__file__).resolve().parent.parent / 'skills' / 'family-mealprep'
sys.path.insert(0, str(SKILL / 'scripts'))
import plan_week as planner  # noqa: E402

VERSION = '3.0.0'
RECIPES = planner.load()

# ---------- what the tools accept ----------
def _title(v): return v.strip().capitalize() if isinstance(v, str) else v

def _diet(v):
    if not isinstance(v, str): return v
    v = v.strip().lower()
    return {'vegetarian': 'veg', 'eggetarian': 'egg', 'non veg': 'non-veg', 'nonveg': 'non-veg', 'non-vegetarian': 'non-veg'}.get(v, v)

Day = Annotated[Literal['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'], BeforeValidator(_title)]
Slot = Literal['drink', 'breakfast', 'lunch', 'snack', 'dinner']
Nutrient = Literal['protein', 'fiber', 'iron', 'calcium', 'omega-3']

class Strict(BaseModel):
    # a misspelt field (say "allergy") must be an error, not quietly dropped
    model_config = ConfigDict(extra='forbid')

class Kid(Strict):
    age: float = Field(ge=0, le=19)

class Profile(Strict):
    """The family's answers to the first questions."""
    family_name: str = 'Your family'
    adults: int = Field(2, ge=1, le=20)
    kids: list[Kid] = Field([], max_length=20)
    diet: Annotated[Literal['veg', 'egg', 'non-veg', 'vegan'], BeforeValidator(_diet)] = 'veg'
    no_dairy: bool = False
    kids_no_added_sugar: bool = Field(False, description='Applies to the whole plan when there are kids')
    no_added_sugar: bool = False
    allow_sweets: bool = False
    allergies: list[str] = Field([], max_length=30, description='One each, e.g. tree nuts, peanut, gluten, sesame, soy, egg, dairy, shellfish, fish. Anything else is matched against ingredients.')
    avoid_foods: list[str] = Field([], max_length=50, description='Foods to leave out, matched against ingredients. Jain: onion, garlic, potato, carrot, beetroot, radish, ginger')
    skip_dishes: list[str] = Field([], max_length=50, description='Dishes they do not enjoy, matched against dish names')
    likes: list[str] = Field([], max_length=50, description='e.g. south indian, paneer')
    cooking_days: list[Day] = Field(['Sunday', 'Wednesday'], min_length=1, max_length=7)
    dinner_style: Literal['same', 'light', 'breakfast', 'mix'] = Field('mix', description='same = lunch again; light = fresh and light; breakfast = dosa, upma and so on')
    daily_kcal_target: int | None = Field(None, gt=0, description='Per adult. Only if they ask for it.')
    pantry: list[str] = Field([], max_length=100, description='Food they already have')
    fried_this_week: bool = False
    start_day: Day = 'Monday'

class Meals(Strict):
    drink: list[str] = []
    breakfast: list[str] = []
    lunch: list[str] = []
    snack: list[str] = []
    dinner: list[str] = []

class PlanDay(Strict):
    day: Day
    cook_day: bool = False
    lunch_is_leftover: bool = False
    dinner_note: str = ''
    meals: Meals
    add_ons: list[str] = []

class Plan(Strict):
    """A week plan. Pass back exactly the `plan` another tool returned."""
    version: int = 1
    profile: Profile
    days: list[PlanDay] = Field(min_length=1, max_length=7)

# ---------- helpers ----------
def as_plan(plan: Plan) -> dict:
    p = plan.model_dump(exclude_none=True)
    unknown = sorted({i for d in p['days'] for ids in d['meals'].values() for i in ids if i not in RECIPES})
    if unknown:
        raise ToolError(f"Unknown recipe ids: {', '.join(unknown)}. Use ids from find_recipes.")
    return p

def recipe_line(r, profile):
    t = r['tags']
    out = {'id': r['id'], 'name': r['name'], 'about': r.get('good_for') or '', 'kcal': t.get('kcal'), 'nutrients': t['nutrients']}
    changes = planner.fits(r, profile)[1]
    if changes: out['must_change'] = changes
    return out

def problems(plan):
    """Anything in the plan the family must not be served, or a meal that is empty."""
    out = []
    for d in plan['days']:
        for slot in planner.SLOTS:
            ids = d['meals'][slot]
            if not ids:
                out.append(f"{d['day']} {slot}: no dish. The food rules may be too tight; try find_recipes, or tell the family.")
            for i in ids:
                if not planner.fits(RECIPES[i], plan['profile'])[0]:
                    out.append(f"{d['day']} {slot}: {RECIPES[i]['name']} does not fit the family's food rules. Swap it before showing the plan.")
    return out

def summary(plan):
    days, changes = [], {}
    for d in plan['days']:
        have, missing, kcal = planner.day_summary(plan, RECIPES, d)
        row = {'day': d['day'], 'cooking_day': d['cook_day']}
        for slot in planner.SLOTS:
            row[slot] = ', '.join(RECIPES[i]['name'] for i in d['meals'][slot])
            for i in d['meals'][slot]:
                notes = planner.fits(RECIPES[i], plan['profile'])[1]
                if notes: changes[RECIPES[i]['name']] = notes
        if d['lunch_is_leftover']: row['lunch'] += ' (leftover main)'
        if d['dinner_note'] == 'Same as lunch': row['dinner'] = 'Same as lunch'
        row.update(covers=have, missing=missing, kcal_per_adult=kcal, add_ons=d['add_ons'])
        target = plan['profile'].get('daily_kcal_target')
        if target and kcal < 0.85 * target:
            row['calorie_note'] = f'About {target - kcal} kcal under target: suggest an extra roti, rice or millet, or fruit.'
        days.append(row)
    out = {'days': days, 'must_change': changes, 'problems': problems(plan)}
    other = planner.allergy_groups(plan['profile'])[1]
    if other:
        out['allergy_warning'] = (f"No allergen tag for: {', '.join(sorted(other))}. Dishes naming it in their ingredients were left out, "
                                  'but tell the family to check every recipe and label themselves.')
    return out

def fix_add_ons(day, plan):
    """Keep the omega-3 seed add-on only on days that need it."""
    day['add_ons'] = [a for a in day['add_ons'] if a != planner.SEED_ADD_ON]
    if 'omega-3' in planner.day_summary(plan, RECIPES, day)[1]:
        day['add_ons'].append(planner.SEED_ADD_ON)

def check_slot(slot, ids):
    for n, i in enumerate(ids):
        r = RECIPES[i]; role = planner.lunch_role(r)
        if slot in ('drink', 'breakfast', 'snack'): ok = r['meal'] == slot
        elif slot == 'lunch': ok = role in ('main', 'one_dish') if n == 0 else role is not None
        else: ok = role is not None or r['meal'] == 'breakfast'
        if not ok:
            why = ' Lunch is a list: a main or one-dish meal first, then a base (roti, rice or millet) and a side.' if slot == 'lunch' else ''
            raise ToolError(f"{r['name']} can't go in {slot}.{why}")

# ---------- the server ----------
INSTRUCTIONS = """Plans a balanced week of Indian family meals (morning drink, breakfast, lunch, snack, dinner) from 438 tagged recipes. Each day should cover protein, fiber, iron, calcium and omega-3.

1. Reuse the family's saved answers if you have them (load_family where available, or earlier in the chat) and ask only "Anything changed this week?" Otherwise call planning_guide("first-questions") and ask its seven questions once, in one short message.
2. Call plan_week. Fix anything under `problems` or `missing` with find_recipes and swap_meal before showing the week.
3. Show the week briefly: the dishes, the cooking days, and every `must_change` note (such as "skip the cashews"). Always pass on must_change and allergy_warning.
4. Offer the recipes (get_recipe), the grocery and batch-cooking lists (grocery_list), or a swap.

If they mention an allergy, a baby or toddler, or a health condition, read planning_guide("safety") first. Pass the latest `plan` back exactly as returned. Never invent a recipe that is not in the set. Calories and nutrients are rough guides, not lab values."""

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
SAVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)

def plan_week(profile: Profile, seed: Annotated[int, Field(description='Change it for a fresh set of ideas')] = 1) -> dict:
    """Plan a balanced week for a family. Returns the plan, and a summary of each day with nutrients, calories and notes."""
    plan = planner.suggest(RECIPES, profile.model_dump(exclude_none=True), seed)
    return {'plan': plan, **summary(plan)}

def check_plan(plan: Plan) -> dict:
    """Check a plan: each day's nutrients and calories, and any dish that breaks the family's food rules."""
    return summary(as_plan(plan))

def find_recipes(profile: Profile, slot: Literal['drink', 'breakfast', 'lunch', 'side', 'base', 'snack', 'dinner'],
                 need: Annotated[list[Nutrient], Field(description='Nutrients the day is missing')] = [],
                 query: Annotated[str, Field(description='One word or phrase to find in names and ingredients')] = '',
                 limit: Annotated[int, Field(ge=1, le=30)] = 8) -> dict:
    """Find recipes that fit the family, for a swap or for ideas. base = roti, rice or millet; side = raita, salad or dry vegetable."""
    found = planner.find_candidates(RECIPES, profile.model_dump(exclude_none=True), slot, need, query.strip(), limit)
    return {'recipes': [recipe_line(r, profile.model_dump()) for r in found]}

def get_recipe(recipe_id: str, profile: Annotated[Profile | None, Field(description="Include it to get this family's must-change notes")] = None) -> dict:
    """Get one recipe in full: ingredients, steps, time, how long it keeps, ages and tags."""
    r = RECIPES.get(recipe_id)
    if not r:
        raise ToolError(f'No recipe with id {recipe_id!r}. Use an id from find_recipes or a plan.')
    out = {k: r[k] for k in ('id', 'name', 'meal', 'section', 'good_for', 'ages', 'ingredients', 'steps', 'time', 'keeps', 'serves', 'clean_swap') if r.get(k)}
    out['tags'] = {k: v for k, v in r['tags'].items() if k != 'colors_list'}
    if profile:
        out['fits_family'], out['must_change'] = planner.fits(r, profile.model_dump())
    return out

def swap_meal(plan: Plan, day: Day, slot: Slot,
              recipe_ids: Annotated[list[str], Field(min_length=1, max_length=5, description='Every dish for that meal, not just the new one')]) -> dict:
    """Replace one meal in a plan. Leftovers and "same as lunch" dinners that depend on it are updated too."""
    p = as_plan(plan)
    for i in recipe_ids:
        if i not in RECIPES:
            raise ToolError(f'No recipe with id {i!r}. Use an id from find_recipes.')
        if not planner.fits(RECIPES[i], p['profile'])[0]:
            raise ToolError(f"{RECIPES[i]['name']} doesn't fit this family's food rules. Pick another with find_recipes.")
    check_slot(slot, recipe_ids)
    at = next((n for n, d in enumerate(p['days']) if d['day'] == day), None)
    if at is None:
        raise ToolError(f'{day} is not in this plan.')
    d = p['days'][at]; touched = [d]; also = []

    def set_lunch(target, ids):
        same = target['dinner_note'] == 'Same as lunch'
        target['meals']['lunch'] = list(ids)
        if same: target['meals']['dinner'] = list(ids)
        return same

    if slot == 'lunch':
        old, new = d['meals']['lunch'][:1], recipe_ids[0]
        if set_lunch(d, recipe_ids): also.append(f'{day} dinner is still the same as lunch, so it changed too.')
        if old != [new]:
            d['lunch_is_leftover'] = False      # a new main has to be cooked, so it belongs on the grocery list
            after = p['days'][at + 1] if at + 1 < len(p['days']) else None
            if after and after['lunch_is_leftover'] and after['meals']['lunch'][:1] == old:
                touched.append(after)
                if planner.keeps_days(RECIPES[new]):
                    # a one-dish meal needs no separate base
                    rest = [i for i in after['meals']['lunch'][1:]
                            if planner.lunch_role(RECIPES[new]) == 'main' or planner.lunch_role(RECIPES[i]) != 'base']
                    set_lunch(after, [new] + rest)
                    also.append(f"{after['day']} lunch used the leftovers, so its main is now {RECIPES[new]['name']}.")
                else:
                    after['lunch_is_leftover'] = False
                    also.append(f"{RECIPES[new]['name']} doesn't keep, so {after['day']} lunch is now cooked fresh.")
    else:
        d['meals'][slot] = list(recipe_ids)
        if slot == 'dinner':
            breakfast = RECIPES[recipe_ids[0]]['meal'] == 'breakfast'
            d['dinner_note'] = 'Same as lunch' if recipe_ids == d['meals']['lunch'] else 'Breakfast for dinner' if breakfast else 'Light dinner'
    for x in touched: fix_add_ons(x, p)
    return {'plan': p, 'also_changed': also, **summary(p)}

def grocery_list(plan: Plan) -> dict:
    """Get the week's grocery list and batch-cooking plan. Oil, salt, spices and other pantry staples are left off."""
    p = as_plan(plan)
    items, people = planner.grocery(p, RECIPES)
    return {'groceries': {sec: [{k: v for k, v in it.items() if v} for it in rows] for sec, rows in items.items() if rows and sec != 'Pantry staples'},
            'adult_size_portions': round(people, 1), 'batch_cooking': planner.batch_plan(p, RECIPES), 'problems': problems(p),
            'note': 'Amounts are rough totals. use_first = spoils fast, cook it early. have = already in their pantry.'}

def planning_guide(topic: Literal['first-questions', 'planning-rules', 'grocery-photo', 'safety']) -> str:
    """Read the guide for one topic: the questions to ask first, the balance rules, planning from a grocery photo, or food safety."""
    text = (SKILL / 'references' / f'{topic}.md').read_text(encoding='utf-8')
    return ('Written for the Claude skill. Here, `suggest` is plan_week, `check` is check_plan, `candidates` is find_recipes, '
            'and family-profile.json is the `profile` argument (kept with save_family where that tool exists).\n\n' + text)

# ---------- only on the family's own computer ----------
def home() -> Path:
    return Path(os.environ.get('FAMILY_MEALPREP_DIR') or Path.home() / 'family-mealprep').expanduser()

def write(name: str, text: str) -> str:
    try:
        home().mkdir(parents=True, exist_ok=True)
        (home() / name).write_text(text, encoding='utf-8')
    except OSError as err:
        raise ToolError(f"Couldn't save {home() / name}: {err.strerror}")
    return str(home() / name)

def save_family(profile: Profile) -> dict:
    """Save the family's answers on this computer so they are never asked twice. Replaces the earlier answers."""
    return {'saved': write('family-profile.json', json.dumps(profile.model_dump(exclude_none=True), indent=2, ensure_ascii=False))}

def load_family() -> dict:
    """Get the family's saved answers. Call this before asking any questions."""
    path = home() / 'family-profile.json'
    if not path.exists():
        return {'profile': None, 'next': 'Nothing saved yet. Ask the questions in planning_guide("first-questions"), then call save_family.'}
    try:
        return {'profile': Profile.model_validate_json(path.read_text(encoding='utf-8')).model_dump(exclude_none=True)}
    except (OSError, ValueError) as err:
        detail = '; '.join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in err.errors()) if isinstance(err, ValidationError) else str(err)
        raise ToolError(f"The saved answers in {path} can't be read ({detail}). Ask the family again, then call save_family.")

def save_week_page(plan: Plan) -> dict:
    """Save the week as a web page on this computer, with recipe cards, grocery checklist and batch-cooking plan. Give the family the path."""
    p = as_plan(plan); bad = problems(p)
    if any('does not fit' in x for x in bad):
        raise ToolError('Not saved. ' + ' '.join(bad))
    return {'saved': write(f'week-{date.today().isoformat()}.html', planner.render(p, RECIPES)), 'problems': bad}

def build(local: bool = True) -> MCPServer:
    """Make the server. local=False leaves out everything that saves to disk."""
    server = MCPServer('family-mealprep', title='Family meal prep', version=VERSION, instructions=INSTRUCTIONS, log_level='WARNING')
    for f in (plan_week, check_plan, find_recipes, get_recipe, swap_meal, grocery_list, planning_guide):
        server.tool(annotations=READ)(f)
    if local:
        server.tool(annotations=READ)(load_family)
        for f in (save_family, save_week_page):
            server.tool(annotations=SAVE)(f)
    return server

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--http', action='store_true', help='serve a web address instead of stdio')
    ap.add_argument('--host', default='127.0.0.1', help='address to listen on (0.0.0.0 on a hosting service)')
    ap.add_argument('--port', type=int, default=int(os.environ.get('PORT', 8000)))
    ap.add_argument('--allow-host', action='append', default=[], metavar='NAME', help='public name people reach it by, e.g. meals.example.com')
    a = ap.parse_args()
    if not a.http:
        build().run()
        return
    names = ['127.0.0.1', 'localhost', '[::1]']
    security = TransportSecuritySettings(
        allowed_hosts=[f'{n}:*' for n in names] + [h for n in a.allow_host for h in (n, f'{n}:*')],
        allowed_origins=[f'http://{n}:*' for n in names] + [f'https://{n}' for n in a.allow_host])
    build(local=False).run('streamable-http', host=a.host, port=a.port, stateless_http=True, json_response=True, transport_security=security)

if __name__ == '__main__':
    main()
