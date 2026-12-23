#!/usr/bin/env python3
"""Family meal prep as an MCP server, so any AI app that speaks MCP can plan weeks.

  python3 server.py                          for apps on this computer (stdio)
  python3 server.py --http                   web server at http://127.0.0.1:8000/mcp
  python3 server.py --http --host 0.0.0.0 --allowed-host meals.example.com

All the planning is done by skills/family-mealprep/scripts/plan_week.py, the same script the Claude
skill uses. The server keeps nothing between calls: the AI app holds the plan and passes it back.
"""
import argparse, sys
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'skills' / 'family-mealprep' / 'scripts'))
import plan_week as planner

RECIPES = planner.load()
PAGE_DIR = Path.home() / 'family-mealprep'
VERSION = '3.0.0'
SAME = 'Same as lunch'

INSTRUCTIONS = """Plans a balanced week of Indian family meals from 438 tagged recipes.

Before the first plan, ask these once, in one short message, unless you already know the answers:
1. Who's eating (adults, and kids with ages)? 2. Diet (veg, egg, non-veg, vegan; no dairy; no added sugar for kids)?
3. Allergies or foods to avoid? 4. One or two dishes to skip? 5. What do you enjoy? 6. Cooking days (default Sunday
and Wednesday)? 7. Dinner: lunch again, something light, or breakfast-style (default a mix)?
Use the defaults for anything they skip, and remember the answers so they never have to repeat them.

Then call plan_week. Keep the returned plan and pass it back unchanged to the other tools. To swap a meal, call
find_recipes, offer 2 or 3 choices, then call swap_meal. If the family's answers change, call plan_week again.

Rules:
- Never invent recipes or put in a dish these tools didn't return.
- Always pass on the notes, such as "skip the cashews": they are what makes a dish fit the family's allergies.
- For any allergy, remind them to check labels on packaged food. Hing (asafoetida) is often mixed with wheat flour.
- Kids: whole nuts are a choking hazard under 4; no honey under 1; no added sugar or jaggery under 2; soak chia and
  sabja seeds fully, from age 2; check with the pediatrician before a baby's first taste of an allergen.
- Throw away bottle gourd or ash gourd that tastes bitter.
- Calories and nutrients are rough guides, not lab values. Don't promise weight loss or that food treats a condition;
  for health conditions suggest a doctor or dietitian.
"""

# ---------- what the tools accept ----------
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
DayName = Literal['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
Slot = Literal['drink', 'breakfast', 'lunch', 'snack', 'dinner']
Nutrient = Literal['protein', 'fiber', 'iron', 'calcium', 'omega-3']
# only the allergens the recipes are tagged for: anything else must be refused, not silently ignored
Allergy = Literal['tree nuts', 'peanut', 'gluten', 'sesame', 'soy', 'egg', 'dairy', 'shellfish', 'fish']


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Kid(Strict):
    age: float = Field(ge=0, le=18)


class Profile(Strict):
    """The family's answers. Everything is optional; defaults are 2 adults, vegetarian."""
    family_name: Text = 'Your family'
    adults: int = Field(2, ge=1, le=20)
    kids: list[Kid] = Field([], max_length=20)
    diet: Literal['veg', 'egg', 'non-veg', 'vegan'] = Field('veg', description='Jain: use veg and put onion, garlic, potato, carrot, beetroot, radish and ginger in avoid_foods.')
    no_dairy: bool = False
    kids_no_added_sugar: bool = Field(False, description='Applies to the whole plan when there are kids.')
    no_added_sugar: bool = False
    allow_sweets: bool = False
    allergies: list[Allergy] = Field([], description='"Nut allergy" with no detail means both tree nuts and peanut. For an allergy not in this list, use avoid_foods and tell the family it is matched by ingredient name only.')
    avoid_foods: list[Text] = Field([], max_length=50, description='Matched as text in names and ingredients.')
    skip_dishes: list[Text] = Field([], max_length=50, description='Dishes they do not enjoy, by name.')
    likes: list[Text] = Field([], max_length=50, description='For example south indian, paneer, ragi.')
    cooking_days: list[DayName] = Field(['Sunday', 'Wednesday'], min_length=1, max_length=7)
    dinner_style: Literal['same', 'light', 'breakfast', 'mix'] = Field('mix', description='same: lunch again. light: fresh and light. breakfast: dosa, upma and similar. mix: some of each.')
    daily_kcal_target: int | None = Field(None, ge=1200, le=4000, description='Per adult, only if the family asks for one.')
    pantry: list[Text] = Field([], max_length=100, description='What they already have at home, for example read from a photo of their groceries.')
    fried_this_week: bool = False
    start_day: DayName = 'Monday'


class Meals(Strict):
    drink: list[str] = Field([], max_length=6)
    breakfast: list[str] = Field([], max_length=6)
    lunch: list[str] = Field([], max_length=6)
    snack: list[str] = Field([], max_length=6)
    dinner: list[str] = Field([], max_length=6)


class Day(Strict):
    day: DayName
    cook_day: bool
    lunch_is_leftover: bool
    dinner_note: str
    meals: Meals
    add_ons: list[str]


class Plan(Strict):
    """A week plan exactly as plan_week or swap_meal returned it."""
    version: Literal[1] = 1
    profile: Profile
    days: list[Day] = Field(min_length=1, max_length=7)

    @model_validator(mode='after')
    def known_recipes(self):
        names = [d.day for d in self.days]
        if len(set(names)) != len(names):
            raise ValueError('each day can appear only once in the plan')
        ids = [i for d in self.days for m in d.meals.model_dump().values() for i in m]
        check_ids(ids)
        return self


# ---------- what the tools return ----------
class Week(BaseModel):
    overview: str = Field(description='The week in plain text: dishes, nutrients, and notes to pass on.')
    plan: Plan = Field(description='Pass this back unchanged to the other tools.')


class RecipeLine(BaseModel):
    id: str
    name: str
    nutrients: list[str]
    kcal: int | None
    section: str
    notes: list[str] = Field(description='Changes the family must make for this dish to fit them.')


class Recipe(RecipeLine):
    fits_family: bool
    good_for: str
    ages: str
    ingredients: str
    steps: str
    time: str
    keeps: str
    allergens: str


class GroceryItem(BaseModel):
    name: str
    amount: str
    use_first: bool = Field(description='Spoils fast, so cook it early in the week.')
    have_it: bool = Field(description='Already in the pantry list.')
    used_in: list[str]


class GroceryList(BaseModel):
    adult_size_portions: float
    sections: dict[str, list[GroceryItem]]
    note: str


class CookingSession(BaseModel):
    day: str
    covers: str
    tasks: dict[str, list[str]]


# ---------- helpers ----------
def check_ids(ids):
    bad = [i for i in ids if i not in RECIPES]
    if bad:
        raise ValueError('Unknown recipe ids: ' + ', '.join(bad) + '. Use ids from find_recipes.')


def raw(profile: Profile) -> dict:
    """The profile as the plain dict the planner reads. It changes the dict, so always a fresh one."""
    return profile.model_dump(exclude_none=True)


def recipe_line(r, profile: dict) -> dict:
    return dict(id=r['id'], name=r['name'], nutrients=r['tags']['nutrients'], kcal=r['tags'].get('kcal'),
                section=r['section'], notes=planner.fits(r, profile)[1])


def unmatched(profile: dict) -> list[str]:
    """Foods or dishes that match no recipe are often a spelling the planner can't see, so say so."""
    out = []
    for f in profile['avoid_foods']:
        if not any(planner.mentions(planner.low(r), f) for r in RECIPES.values()):
            out.append(f'"{f}" in avoid_foods matches no recipe. Check the spelling, or try another name for it.')
    for s in profile['skip_dishes']:
        if not any(s.lower() in r['name'].lower() for r in RECIPES.values()):
            out.append(f'"{s}" in skip_dishes matches no recipe name. Check the spelling, or try part of the name.')
    return out


def week(plan: dict) -> Week:
    lines = []
    for d in plan['days']:
        lines.append(d['day'] + (' (cooking day)' if d['cook_day'] else ''))
        for s in planner.SLOTS:
            names = ' + '.join(RECIPES[i]['name'] for i in d['meals'][s]) or 'nothing fits: loosen a rule, or pick something with find_recipes'
            if s == 'lunch' and d['lunch_is_leftover']:
                names += ' (main dish is a leftover)'
            if s == 'dinner' and d['meals'][s]:
                names = SAME if d['dinner_note'] == SAME else f"{names} ({d['dinner_note'].lower()})"
            lines.append(f'  {planner.SLOT_NAME[s]}: {names}')
    lines += ['', 'Balance and notes', planner.check(plan, RECIPES)]
    lines += ['Check with the family: ' + x for x in unmatched(plan['profile'])]
    return Week(overview='\n'.join(lines), plan=Plan.model_validate(plan))


def refresh_add_ons(day: dict):
    """Add or drop the seed add-on, depending on whether the dishes now cover omega-3."""
    day['add_ons'] = [a for a in day['add_ons'] if a != planner.SEED_ADD_ON]
    if 'omega-3' in planner.day_summary(None, RECIPES, day)[1]:
        day['add_ons'].append(planner.SEED_ADD_ON)


def set_lunch(day: dict, ids: list[str]):
    day['meals']['lunch'] = list(ids)
    if day['dinner_note'] == SAME:
        day['meals']['dinner'] = list(ids)


def swap(plan: dict, day_name: str, slot: str, ids: list[str]):
    """Change one meal and keep same-as-lunch dinners, leftovers and add-ons in step with it."""
    names = [d['day'] for d in plan['days']]
    if day_name not in names:
        raise ValueError(f'{day_name} is not in this plan')
    at = names.index(day_name); day = plan['days'][at]
    if slot == 'lunch':
        old = day['meals']['lunch'][:1]
        set_lunch(day, ids)
        if ids[:1] != old:
            day['lunch_is_leftover'] = False
            after = plan['days'][at + 1] if at + 1 < len(names) else None
            if after and day['cook_day'] and after['lunch_is_leftover'] and after['meals']['lunch'][:1] == old:
                new = RECIPES[ids[0]]
                if not planner.keeps_days(new):
                    after['lunch_is_leftover'] = False      # the old dish stays, cooked fresh that day
                elif planner.lunch_role(new) == planner.lunch_role(RECIPES[old[0]]):
                    set_lunch(after, ids[:1] + after['meals']['lunch'][1:])
                else:                                       # a one-dish meal needs different sides than a curry
                    set_lunch(after, ids)
                refresh_add_ons(after)
    else:
        day['meals'][slot] = list(ids)
        if slot == 'dinner':
            if ids == day['meals']['lunch']:
                day['dinner_note'] = SAME
            else:
                bfd = RECIPES[ids[0]]['meal'] == 'breakfast'
                day['dinner_note'] = 'Breakfast for dinner' if bfd else 'Fresh dinner'
    refresh_add_ons(day)


# ---------- the tools ----------
mcp = MCPServer('family-mealprep', title='Family meal prep', version=VERSION, instructions=INSTRUCTIONS)
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


@mcp.tool(title='Plan a week', annotations=READ_ONLY)
def plan_week(profile: Profile, seed: Annotated[int, Field(description='Use another number for a fresh set of ideas.')] = 1) -> Week:
    """Plan a balanced week of Indian family meals: morning drink, breakfast, lunch, snack and dinner each day.
    Ask about diet and allergies first if you don't know them. Pass on the notes in the overview."""
    return week(planner.suggest(RECIPES, raw(profile), seed))


@mcp.tool(title='Find recipes', annotations=READ_ONLY)
def find_recipes(
    profile: Profile,
    slot: Annotated[Literal['drink', 'breakfast', 'lunch', 'side', 'base', 'snack', 'dinner'],
                    Field(description='lunch gives mains and one-dish meals; base is roti, rice or millet; side is raita, salad or dry vegetable.')],
    need: Annotated[list[Nutrient], Field(description='Nutrients to put first.')] = [],
    query: Annotated[str, Field(max_length=80, description='A word to look for in names and ingredients, such as spinach.')] = '',
    limit: Annotated[int, Field(ge=1, le=30)] = 8,
) -> list[RecipeLine]:
    """List recipes that fit the family, for swapping a meal or answering "what can I cook?"."""
    p = raw(profile)
    return [RecipeLine(**recipe_line(r, p)) for r in planner.find_candidates(RECIPES, p, slot, need, query.strip(), limit)]


@mcp.tool(title='Get recipes', annotations=READ_ONLY)
def get_recipes(recipe_ids: Annotated[list[str], Field(min_length=1, max_length=10)], profile: Profile) -> list[Recipe]:
    """Get full recipes: ingredients, steps, time and storage. The steps are the standard ones, so apply the notes
    to them. If fits_family is false, don't offer the dish to this family."""
    check_ids(recipe_ids)
    p = raw(profile); out = []
    for r in (RECIPES[i] for i in recipe_ids):
        text = {k: r.get(k) or '' for k in ('good_for', 'ages', 'ingredients', 'steps', 'time', 'keeps')}
        out.append(Recipe(**recipe_line(r, p), **text, fits_family=planner.fits(r, p)[0], allergens=r['tags'].get('allergens') or ''))
    return out


@mcp.tool(title='Swap a meal', annotations=READ_ONLY)
def swap_meal(
    plan: Plan, day: DayName, slot: Slot,
    recipe_ids: Annotated[list[str], Field(min_length=1, max_length=6, description='The whole new meal, main dish first. A lunch is a main, a base and a side, or a one-dish meal and a side.')],
) -> Week:
    """Replace one meal in a plan and get the updated plan back. Use ids from find_recipes. When dinner is the same as
    lunch, or the next day's lunch is a leftover, those change too."""
    check_ids(recipe_ids)
    data = plan.model_dump(exclude_none=True)
    allowed = ('lunch', 'breakfast') if slot == 'dinner' else (slot,)
    for r in (RECIPES[i] for i in recipe_ids):
        if r['meal'] not in allowed:
            raise ValueError(f"{r['name']} is a {r['meal']} recipe, so it can't be used for {slot}")
        if not planner.fits(r, data['profile'])[0]:
            raise ValueError(f"{r['name']} does not fit this family's diet, allergies or skipped foods")
    swap(data, day, slot, recipe_ids)
    return week(data)


@mcp.tool(title='Grocery list', annotations=READ_ONLY)
def grocery_list(plan: Plan) -> GroceryList:
    """Make the week's grocery list from a plan, grouped by store section, with rough amounts."""
    sections, people = planner.grocery(plan.model_dump(exclude_none=True), RECIPES)
    return GroceryList(
        adult_size_portions=round(people, 1),
        sections={name: [GroceryItem(name=i['name'], amount=i['qty'], use_first=i['use_first'], have_it=i['have'], used_in=i['uses']) for i in items]
                  for name, items in sections.items() if items and name != 'Pantry staples'},
        note='Amounts are rough. Oil, salt, spices and other pantry staples are left off. Ingredients a note says to skip may still be listed.')


@mcp.tool(title='Batch cooking plan', annotations=READ_ONLY)
def batch_cooking_plan(plan: Plan) -> list[CookingSession]:
    """List what to cook and prepare on each cooking day, and which days it covers."""
    return [CookingSession(day=b['day'], covers=b['covers'], tasks=b['prep'])
            for b in planner.batch_plan(plan.model_dump(exclude_none=True), RECIPES)]


def save_week_page(plan: Plan) -> str:
    """Save the week as a page with recipe cards, the grocery list and the cooking plan, on this computer.
    Saving again on the same day replaces that day's page. Tell the family where the file is."""
    PAGE_DIR.mkdir(parents=True, exist_ok=True)
    path = PAGE_DIR / f'week-{date.today().isoformat()}.html'
    path.write_text(planner.render(plan.model_dump(exclude_none=True), RECIPES), encoding='utf-8')
    return f'Saved to {path}. Open it in a web browser.'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--http', action='store_true', help='run as a web server instead of stdio')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8000)
    ap.add_argument('--allowed-host', action='append', default=[], metavar='NAME',
                    help='public host name the server is reached at, such as meals.example.com (repeatable)')
    a = ap.parse_args()
    if not a.http:
        # only here: a web server should not write files for whoever calls it
        mcp.tool(title='Save the week page', annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))(save_week_page)
        mcp.run()
        return
    hosts = ['127.0.0.1:*', 'localhost:*']; origins = ['http://127.0.0.1:*', 'http://localhost:*']
    for h in a.allowed_host:
        hosts += [h, h + ':*']; origins.append('https://' + h)
    mcp.run('streamable-http', host=a.host, port=a.port, stateless_http=True, json_response=True,
            transport_security=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins))


if __name__ == '__main__':
    main()
