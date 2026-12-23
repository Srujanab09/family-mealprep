#!/usr/bin/env python3
"""Family meal prep MCP server: lets any AI app that speaks MCP plan weeks from the same recipes as the Claude skill.

  python3 server.py                                          for apps on this computer (Gemini CLI, Claude Desktop)
  python3 server.py --http [--port 8000] [--public-host H]   for web apps (ChatGPT), served at /mcp

All recipe and planning logic lives in skills/family-mealprep/scripts/plan_week.py; this file only wraps it.
A family's answers are never stored. A plan is fully described by (profile, seed, swaps), so the AI app sends
those three each time and the server works the same week out again. On the family's own computer, recipes and tags
they add are kept in ~/family-mealprep/my-recipes.json, shared with the Claude plugin.
"""
import argparse
import sys
import threading
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'skills' / 'family-mealprep' / 'scripts'))
import plan_week as planner  # noqa: E402

VERSION = '3.2.0'
RECIPES = planner.load()
OWN_FILE: Path | None = None   # the family's own recipes; set in main()
OWN_LOCK = threading.Lock()    # so two recipes added at once both get saved

Day = Literal['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
Meal = Literal['drink', 'breakfast', 'lunch', 'snack', 'dinner']
Slot = Literal['drink', 'breakfast', 'lunch', 'side', 'base', 'snack', 'dinner']
Nutrient = Literal['protein', 'fiber', 'iron', 'calcium', 'omega-3']
Words = Annotated[list[Annotated[str, Field(min_length=1, max_length=80)]], Field(max_length=50)]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')   # a misspelled "allergies" must fail, not be ignored


class Kid(Strict):
    age: Annotated[int | float, Field(ge=0, le=17, description='Age in years; 0.5 is six months')]


class Profile(Strict):
    """The family's answers. Reuse the same profile in every call."""
    family_name: Annotated[str | None, Field(max_length=80, description='Optional, only used as a page title')] = None
    adults: Annotated[int, Field(ge=1, le=20)] = 2
    kids: Annotated[list[Kid], Field(max_length=15)] = []
    diet: Annotated[Literal['veg', 'egg', 'non-veg', 'vegan'], Field(description='Eggetarian is egg. Jain is veg plus avoid_foods onion, garlic, potato, carrot, beetroot, radish, ginger')] = 'veg'
    allergies: Annotated[Words, Field(description='Every allergy the family mentions, for example tree nuts, peanut, gluten, sesame, soy, egg, dairy, shellfish, fish. Treated as strict')] = []
    no_dairy: bool = False
    kids_no_added_sugar: Annotated[bool, Field(description='Leaves added sugar out of the whole plan when there are kids')] = False
    no_added_sugar: Annotated[bool, Field(description='No added sugar for the whole family')] = False
    allow_sweets: bool = False
    avoid_foods: Annotated[Words, Field(description='Foods to leave out, matched on dish names and ingredients')] = []
    skip_dishes: Annotated[Words, Field(description='Dishes the family does not enjoy')] = []
    likes: Annotated[Words, Field(description='Favourite dishes, foods or styles, for example south indian')] = []
    cooking_days: Annotated[list[Day], Field(min_length=1, max_length=7)] = ['Sunday', 'Wednesday']
    dinner_style: Annotated[Literal['same', 'light', 'breakfast', 'mix'], Field(description='same: lunch again. light: fresh and light. breakfast: dosa, upma and so on')] = 'mix'
    daily_kcal_target: Annotated[int | None, Field(ge=1200, le=4000, description='Optional, per adult')] = None
    pantry: Annotated[Words, Field(description='Groceries already at home')] = []
    fried_this_week: bool = False
    start_day: Day = 'Monday'


class Swap(Strict):
    day: Day
    meal: Meal
    recipe_ids: Annotated[list[str], Field(min_length=1, max_length=4, description='The whole meal. Lunch is a main then a base and a side, or a one-dish meal and a side')]


Seed = Annotated[int, Field(ge=0, le=1_000_000, description='Use another number for a fresh set of ideas; keep it the same to keep the week')]
Swaps = Annotated[list[Swap], Field(max_length=60, description='Every swap made to this week so far, oldest first')]

INSTRUCTIONS = """Plans a balanced week of Indian family meals from a fixed set of recipes.

Before the first plan, ask these once, in one short message, and use the defaults for anything skipped: who is eating
(adults, kids' ages), diet, allergies or foods to avoid, dishes to skip, what they enjoy, cooking days, and what they
usually have for dinner. Reuse the answers later and ask only what changed.

The server remembers nothing. Send the same profile, seed and full list of swaps to plan_week and grocery_list each time.
To swap a meal, use find_recipes, offer 2 or 3 choices, then call plan_week again with the swap added.
Never put a dish in the plan that did not come from these tools. Always pass on must_change and reminders.
Calories and nutrients are rough guides. For health conditions, suggest a doctor or dietitian, and make no health promises."""

server = MCPServer('family-mealprep', title='Family meal prep', version=VERSION, instructions=INSTRUCTIONS, log_level='WARNING')
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


# ---------- helpers ----------
def recipes() -> dict[str, Any]:
    """Bundled recipes plus the family's own, read fresh so new ones show up at once."""
    if OWN_FILE is None:
        return RECIPES
    try:
        return planner.with_own(RECIPES, OWN_FILE)
    except ValueError as err:
        raise ToolError(str(err)) from err


def as_dict(profile: Profile) -> dict[str, Any]:
    p = profile.model_dump(exclude_none=True)
    if any(k.age < 2 for k in profile.kids):
        p['kids_no_added_sugar'] = True   # references/safety.md: no added sugar under 2
    return p


def build(R: dict[str, Any], profile: Profile, seed: int, swaps: list[Swap]) -> dict[str, Any]:
    plan = planner.suggest(R, as_dict(profile), seed)
    for s in swaps:
        try:
            planner.swap(plan, R, s.day, s.meal, s.recipe_ids)
        except ValueError as err:
            raise ToolError(f'{s.day} {s.meal} was not swapped. {err}. Use find_recipes to get recipes that fit.') from err
    return plan


def brief(r: dict[str, Any]) -> dict[str, Any]:
    return {'id': r['id'], 'name': r['name'], 'kcal': r['tags'].get('kcal')}


def reminders(p: dict[str, Any]) -> list[str]:
    """The parts of references/safety.md this family needs to hear."""
    out = []
    allergies = planner.allergy_set(p)
    ages = [k['age'] for k in p['kids']]
    if allergies:
        out.append('Allergies: recipes are filtered on their listed ingredients. Check labels on anything packaged and watch for cross-contact.')
    if 'gluten' in allergies:
        out.append('Gluten: most hing (asafoetida) sold in shops is mixed with wheat flour. Use a gluten-free one or leave it out.')
    untagged = sorted(allergies - set(planner.ALLERGY_NAMES.values()))
    if untagged:
        out.append(f"Recipes are not tagged for {', '.join(untagged)}. Dishes that name it were left out, but check every recipe yourself.")
    if any(a < 4 for a in ages):
        out.append('Under 4: whole nuts and seeds, whole grapes, raw carrot and raw apple chunks are choking hazards. Grind nuts, cut food small and steam hard vegetables.')
        out.append('Seed drinks: from age 2 only, with chia or sabja soaked 15 to 20 minutes until fully gelled.')
    if any(a < 2 for a in ages):
        out.append('Under 2: no added sugar, and jaggery counts, so the plan leaves it out.')
    if any(a < 1 for a in ages):
        out.append('Under 1: this week is planned for the rest of the family. Check the ages line of a recipe before giving the baby any of it.')
        out.append('Under 1: no honey and no juice. Ask the pediatrician before first tastes of peanut, tree nuts, sesame or egg.')
    return out


# ---------- tools ----------
@server.tool(title='Plan the week', annotations=READ_ONLY)
def plan_week(profile: Profile, seed: Seed = 1, swaps: Swaps = []) -> dict[str, Any]:
    """Plan a balanced week of Indian family meals: morning drink, breakfast, lunch, snack and dinner for 7 days, with
    each day's nutrients and calories and a batch-cooking plan. Ask the family first (in one message, once) who is
    eating and kids' ages, diet, allergies, dishes to skip, likes, cooking days and usual dinner. To change a meal, call
    again with the same profile and seed and the swap added to swaps. Show summary_table first, exactly as it is, then offer
    to open up any day with its full dishes and recipes. Tell the family everything in must_change and reminders."""
    R = recipes()
    plan = build(R, profile, seed, swaps)
    p = plan['profile']
    days, must_change, gaps = [], {}, []
    for d in plan['days']:
        have, missing, kcal = planner.day_summary(plan, R, d)
        meals = {}
        for slot in planner.SLOTS:
            ids = d['meals'][slot]
            if not ids:
                gaps.append(f"{d['day']} {slot}: no recipe fits this family. Loosen a food rule or fill it yourself.")
            meals[slot] = [brief(R[i]) for i in ids]
            for i in ids:
                notes = planner.fits(R[i], p)[1]
                if notes:
                    must_change[R[i]['name']] = notes
        if missing:
            gaps.append(f"{d['day']}: missing {', '.join(missing)}. Swap in a dish that has it (find_recipes with need).")
        lunch = d['meals']['lunch']
        if lunch and planner.lunch_role(R[lunch[0]]) == 'main' and not any(planner.lunch_role(R[i]) == 'base' for i in lunch):
            gaps.append(f"{d['day']} lunch: the main has no base. Add a roti, rice or millet (find_recipes with slot base).")
        if p.get('daily_kcal_target') and kcal < 0.85 * p['daily_kcal_target']:
            gaps.append(f"{d['day']}: about {p['daily_kcal_target'] - kcal} kcal under target. Suggest an extra roti, rice, millet or fruit.")
        days.append({'day': d['day'], 'cooking_day': d['cook_day'], 'lunch_is_leftover': d['lunch_is_leftover'],
                     'dinner_note': d['dinner_note'], 'meals': meals, 'add_ons': d['add_ons'],
                     'covers': have, 'kcal_per_adult': kcal})
    return {'summary_table': planner.summary_table(plan, R), 'days': days, 'must_change': must_change, 'gaps': gaps, 'reminders': reminders(p),
            'batch_cooking': planner.batch_plan(plan, R), 'seed': seed, 'swaps': [s.model_dump() for s in swaps]}


@server.tool(title='Grocery list', annotations=READ_ONLY)
def grocery_list(profile: Profile, seed: Seed = 1, swaps: Swaps = []) -> dict[str, Any]:
    """The shopping list for a planned week. Send the same profile, seed and swaps as plan_week. Amounts are rough totals.
    use_first marks food that spoils fast; have marks what is in the pantry list. Oil, salt and spices are left off."""
    R = recipes()
    plan = build(R, profile, seed, swaps)
    sections, people = planner.grocery(plan, R)
    keep = ('name', 'qty', 'use_first', 'have')
    return {'adult_size_portions': round(people, 1),
            'sections': {name: [{k: i[k] for k in keep} for i in items]
                         for name, items in sections.items() if items and name != 'Pantry staples'},
            'reminders': reminders(plan['profile'])}


@server.tool(title='Find recipes', annotations=READ_ONLY)
def find_recipes(profile: Profile, slot: Slot,
                 need: Annotated[list[Nutrient], Field(description='Nutrients the day is missing')] = [],
                 query: Annotated[str, Field(max_length=80, description='A word to look for in names and ingredients')] = '',
                 tag: Annotated[str, Field(max_length=40, description="Only recipes with this tag of the family's own, for example kid favourite")] = '',
                 limit: Annotated[int, Field(ge=1, le=30)] = 8) -> dict[str, Any]:
    """Recipes that fit this family for one part of a meal, for suggestions and swaps. Slots: drink, breakfast, lunch (a main
    or one-dish meal), base (roti, rice, millet), side (raita, salad, dry vegetable), snack, dinner."""
    p = as_dict(profile)
    rows = planner.candidates(recipes(), p, slot, need, query.strip(), limit, tag.strip())
    return {'recipes': [{**brief(r), 'nutrients': r['tags']['nutrients'], 'own_tags': r.get('own_tags', []),
                         'must_change': planner.fits(r, p)[1]} for r in rows],
            'reminders': reminders(p)}


@server.tool(title='Recipe details', annotations=READ_ONLY)
def get_recipes(profile: Profile, recipe_ids: Annotated[list[str], Field(min_length=1, max_length=10)]) -> dict[str, Any]:
    """Ingredients, steps, time and storage for up to 10 recipes, using ids from the other tools. fits_family is false when
    a dish breaks the family's diet, allergies or food rules; must_change lists what to leave out or replace."""
    R = recipes()
    unknown = [i for i in recipe_ids if i not in R]
    if unknown:
        raise ToolError(f"Unknown recipe ids: {', '.join(unknown)}. Use find_recipes to get ids.")
    p = as_dict(profile)
    out = []
    for i in recipe_ids:
        r = R[i]
        ok, notes = planner.fits(r, p)
        out.append({**brief(r), 'fits_family': ok, 'must_change': notes, 'allergens': r['tags']['allergens'],
                    'nutrients': r['tags']['nutrients'], 'own_tags': r.get('own_tags', []),
                    **{k: r.get(k) for k in ('ingredients', 'steps', 'time', 'keeps', 'ages', 'serves')}})
    return {'recipes': out, 'reminders': reminders(p)}


def add_week_page(folder: Path) -> None:
    """Adds save_week_page. Only for a server on the family's own computer, since it writes a file there."""
    @server.tool(title='Save the week page', annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
    def save_week_page(profile: Profile, seed: Seed = 1, swaps: Swaps = []) -> dict[str, str]:
        """Save the week as a web page with recipe cards, the grocery list and the batch-cooking plan, and return where it
        is so the family can open it. Send the same profile, seed and swaps as plan_week. Replaces the last saved page."""
        R = recipes()
        page = planner.render(build(R, profile, seed, swaps), R)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / 'week.html'
            path.write_text(page, encoding='utf-8')
        except OSError as err:
            raise ToolError(f'Could not save the page in {folder}: {err.strerror}') from err
        return {'saved_to': str(path)}


class NewRecipe(Strict):
    """A recipe the family wants to add."""
    name: str
    meal: Literal['drink', 'breakfast', 'lunch', 'snack']
    kind: Annotated[Literal['main', 'base', 'side', 'dry vegetable', 'one dish', 'quick', 'batch'] | None, Field(description='Lunch needs main, base, side, dry vegetable or one dish. Snack needs quick or batch. Leave out for drink and breakfast')] = None
    ingredients: Annotated[str, Field(description='Every ingredient with amounts, separated by commas. Spell them all out, never "same as another recipe"')]
    steps: str
    serves: Annotated[float, Field(description='How many adult servings the amounts make')]
    kcal: Annotated[float, Field(description='Rough calories for one adult serving; estimate from the ingredients')]
    diet: Literal['veg', 'egg', 'non-veg']
    contains: Annotated[list[Literal['gluten', 'dairy', 'peanut', 'tree nuts', 'egg', 'fish', 'shellfish', 'soy', 'sesame']], Field(description='Every allergen in the ingredients, packaged ones too. Send [] only after checking each ingredient')]
    nutrients: Annotated[list[Nutrient], Field(description='Only those one serving is a good source of')] = []
    colors: list[Literal['red', 'orange', 'yellow', 'green', 'purple', 'white', 'brown']] = []
    added_sugar: Annotated[Literal['none', 'some', 'high'], Field(description='Jaggery and honey count')] = 'none'
    fried: Annotated[bool, Field(description='Deep fried')] = False
    dinner: Annotated[Literal['same', 'light', 'breakfast', 'no'] | None, Field(description='How it can serve as dinner: same (lunch again), light, breakfast (breakfast for dinner) or no')] = None
    time: str = ''
    keeps: Annotated[str, Field(description='Storage, for example: 2 to 3 days in the fridge')] = ''
    ages: Annotated[str, Field(description='Start with the youngest age it suits, then advice: "all", "3+", or "2+. Under 4: grind the nuts fine". The planner leaves it out for younger children')] = ''
    good_for: Annotated[str, Field(description='One short line about the dish')] = ''
    tags: Annotated[list[str], Field(max_length=20, description="The family's own tags, for example kid favourite")] = []


def add_own_recipe_tools(path: Path) -> None:
    """Adds the tools that save the family's own recipes. Only for a server on their own computer, where the file is theirs."""
    def change(fn, *args):
        try:
            with OWN_LOCK:
                return fn(path, *args)
        except ValueError as err:
            raise ToolError(str(err)) from err
        except OSError as err:
            raise ToolError(f'Could not save {path}: {err.strerror}') from err

    @server.tool(title='Add a recipe', annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
    def add_recipe(recipe: NewRecipe, replace: Annotated[bool, Field(description='Replace their recipe of the same name')] = False) -> dict[str, Any]:
        """Save one of the family's own recipes so it can be planned like any other. Work out the calories, allergens and
        nutrients yourself, then show the family the recipe with those and get their yes before calling this. Tell them any notes."""
        r, notes = change(planner.add_own, recipe.model_dump(exclude_none=True), replace)
        return {'added': brief(r), 'allergens': r['tags']['allergens'], 'diet': r['tags']['diet'], 'notes': notes, 'saved_to': str(path)}

    @server.tool(title='Tag a recipe', annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
    def tag_recipe(recipe_id: str, tag: str, remove: bool = False) -> dict[str, Any]:
        """Put any tag the family likes (kid favourite, lunch box, festival) on any recipe, or take it off. Use it afterwards in
        find_recipes with tag, or in the profile's likes or avoid_foods. Tags never change allergy or diet rules."""
        return {'id': recipe_id, 'own_tags': change(planner.tag_own, recipe_id, tag, remove)}

    @server.tool(title='Set a recipe picture', annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
    def set_recipe_image(recipe_id: str, picture_path: Annotated[str | None, Field(description='Full path of a WebP, JPEG or PNG on this computer, up to 100 KB. Leave out to remove the picture they added')] = None) -> dict[str, Any]:
        """Give any recipe a small picture, shown on the saved week page. Only use a picture the family gave you."""
        if picture_path is None:
            return {'id': recipe_id, 'removed': change(planner.drop_own_image, recipe_id)}
        return {'id': recipe_id, 'saved_to': str(change(planner.set_own_image, recipe_id, picture_path))}

    @server.tool(title='Remove a recipe', annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
    def remove_recipe(recipe_id: str) -> dict[str, str]:
        """Delete a recipe the family added (ids start with my-). Ask first. Bundled recipes can't be removed; use skip_dishes."""
        change(planner.remove_own, recipe_id)
        return {'removed': recipe_id}


@server.prompt(name='plan-week', title="Plan this week's meals")
def plan_week_prompt() -> str:
    """Start planning the family's week."""
    return "Plan my family's meals for this week with the family-mealprep tools. If you don't have my family's answers yet, ask me first."


def main() -> None:
    global OWN_FILE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--http', action='store_true', help='serve over HTTP at /mcp instead of stdin/stdout')
    ap.add_argument('--host', default='127.0.0.1', help='address to listen on with --http (default: this computer only)')
    ap.add_argument('--port', type=int, default=8000)
    ap.add_argument('--public-host', action='append', default=[], metavar='NAME',
                    help='public name the server is reached at, for example meals.example.com; repeat for more')
    ap.add_argument('--pages-dir', type=Path, default=Path.home() / 'family-mealprep', help='where save_week_page saves (not used with --http)')
    ap.add_argument('--recipes', type=Path, help="the family's own recipes file (default: ~/family-mealprep/my-recipes.json; with --http none, and read only)")
    a = ap.parse_args()
    if a.recipes or not a.http:
        OWN_FILE = (a.recipes or planner.OWN_FILE).expanduser().resolve()
    if not a.http:
        add_week_page(a.pages_dir.expanduser().resolve())
        add_own_recipe_tools(OWN_FILE)
        server.run()
        return
    names = ['127.0.0.1', 'localhost', '[::1]', *a.public_host]
    server.run('streamable-http', host=a.host, port=a.port, stateless_http=True, json_response=True,
               transport_security=TransportSecuritySettings(
                   allowed_hosts=[x for n in names for x in (n, f'{n}:*')],
                   allowed_origins=[f'http://{n}:*' for n in names[:3]] + [f'https://{n}' for n in a.public_host]))


if __name__ == '__main__':
    main()
