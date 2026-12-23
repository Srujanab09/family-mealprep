# family-mealprep

A Claude skill that plans a balanced week of Indian family meals from 438 tagged recipes. Every day covers protein, fiber, iron, calcium and omega-3. It asks a few questions once, then builds a week page with recipe cards, a short grocery list and a batch cooking plan.

## What it does

- **Asks once, remembers:** seven short questions (who's eating, diet, allergies, dishes to skip, likes, cooking days, what you usually have for dinner). Answers are saved, so next week it only asks "Anything changed?"
- **Balanced week:** a morning drink, breakfast, lunch, snack and dinner for each day, picked so all five nutrients show up daily.
- **Cook once or twice a week:** big pots on cooking days, leftovers the next day, and dinner as lunch again, a light meal or a breakfast-style dish.
- **Week page:** each dish is a card with a color tile, calories, tags and nutrient dots, and a "How to make it" dropdown.
- **Short grocery list:** vegetables, fruit, dals and grains, dairy, seeds and nuts. Pantry staples like oil, salt and spices are left off.
- **Grocery photo:** send a photo of what you bought and the plan uses it, spoiling items first.
- **Filters:** veg, egg, non-veg, vegan, no dairy, no added sugar for kids, nut and other allergies, no deep frying most weeks.

## Versions

- **v3.0.0: MCP server.** `server/` lets other AI tools plan weeks from the same recipes and rules. This version also fixes the gluten-free and dairy-free filters, which let some unsafe dishes through in v1 and v2.
- **v2.0.0: Claude plugin.** The repo root is a plugin and a one-plugin marketplace (`.claude-plugin/`), with two shortcuts: `/family-mealprep:plan-week` and `/family-mealprep:grocery-list`.
- **v1.0.0: skill only.** To get the skill-only version back: `git checkout v1.0.0`, or download it from the repo's Tags page on GitHub.

## Add it as a plugin

- **claude.ai, Cowork or the desktop app:** Customize > Plugins > Add > Add marketplace, enter `Srujanab09/family-mealprep`, then add **Family meal prep**. The repo is private, so connect GitHub if the dialog asks.
- **Claude Code:** `/plugin install family-mealprep --marketplace Srujanab09/family-mealprep`, or from your shell:

```
claude plugin marketplace add Srujanab09/family-mealprep
claude plugin install family-mealprep@srujana-plugins
```

To try it from a local clone without installing: `claude --plugin-dir .` from the repo root, then type `/family-mealprep:plan-week`.

To release an update, raise `version` in `.claude-plugin/plugin.json`; installs keep the old copy until it changes.

## Add it to Claude as a skill only

Claude needs a zip of the skill folder itself, with SKILL.md one level down. GitHub's green **Code > Download ZIP** button gives a zip of the whole repo, which Claude won't take as a skill.

1. Make the skill zip: download the repo, unzip it, open `skills/`, and zip the `family-mealprep` folder (on a Mac: right-click it > Compress; on Windows: right-click > Send to > Compressed folder). The zip should open to `family-mealprep/SKILL.md`.
2. In Claude, open **Settings > Capabilities** and turn on code execution.
3. Under **Skills**, upload `family-mealprep.zip`.
4. In a new chat, say "plan my family's meals this week".

## Use it from other AI tools (MCP server)

MCP is a common way for AI apps to use outside tools. The server uses the same recipes and planner as the skill. If you use Claude with the plugin, you don't need it.

**On your own computer** (any app that can start a local MCP server, such as Gemini CLI or Claude Desktop):

1. Install [uv](https://docs.astral.sh/uv/), which fetches what the server needs by itself.
2. Clone this repo.
3. Add this to the app's MCP settings (for Gemini CLI that is `~/.gemini/settings.json`), with the full path to your clone:

```json
{
  "mcpServers": {
    "family-mealprep": {
      "command": "uv",
      "args": ["run", "/full/path/to/family-mealprep/server/mealprep_server.py"]
    }
  }
}
```

4. Restart the app and say "plan my family's meals this week".

Your answers and week pages are saved in a `family-mealprep` folder in your home folder. Set `FAMILY_MEALPREP_DIR` to use another one.

**As a web address** (for apps that only take a link, such as ChatGPT): the server has to run on a hosting service with an https address. It isn't hosted anywhere yet. To run this version:

```
uv run server/mealprep_server.py --http                                               # try it at http://127.0.0.1:8000/mcp
uv run server/mealprep_server.py --http --host 0.0.0.0 --allow-host meals.example.com # on a host, with its public name
```

The web version stores nothing about a family and has no save tools. It also has no login, so anyone with the link can use it.

| Tool | What it does |
| --- | --- |
| `plan_week` | plans a balanced week for a family |
| `check_plan` | checks each day's balance and the food rules |
| `find_recipes`, `get_recipe` | finds recipes that fit, and opens one in full |
| `swap_meal` | changes one meal, and any leftovers or dinner that depend on it |
| `grocery_list` | gives the grocery list and batch-cooking plan |
| `planning_guide` | gives the first questions, planning rules, grocery photo steps and safety notes |
| `load_family`, `save_family` | remembers the family's answers (own computer only) |
| `save_week_page` | saves the week page (own computer only) |

Run the tests with `uv run server/test_server.py`.

## Folder layout

```
.claude-plugin/
  plugin.json           plugin name, version and author
  marketplace.json      catalog that lists this one plugin
server/
  mealprep_server.py    MCP server for other AI tools
  test_server.py        tests for the server and the food filters
skills/plan-week/       /family-mealprep:plan-week shortcut
skills/grocery-list/    /family-mealprep:grocery-list shortcut
skills/family-mealprep/
  SKILL.md              what Claude reads first: when to use the skill and the steps
  data/recipes.json     438 recipes with ingredients, steps and tags
  scripts/plan_week.py  picks the week, checks balance, makes the page and grocery list
  references/           first questions, planning rules, grocery photo flow, safety
  examples/             a sample family, its plan and its week page
```

## Try the planner locally

```
cd skills/family-mealprep
python3 scripts/plan_week.py suggest examples/sample-profile.json --out plan.json
python3 scripts/plan_week.py check plan.json
python3 scripts/plan_week.py render plan.json --out week.html
python3 scripts/plan_week.py candidates examples/sample-profile.json --slot lunch --need iron,calcium
```

The planner needs Python 3 only, no extra packages. The MCP server needs uv, or Python 3.11+ with `pip install "mcp>=2.4,<3"`.

## Roadmap

1. Claude skill (v1.0.0).
2. Claude plugin that wraps the skill (v2.0.0).
3. MCP server so other AI tools (Gemini, ChatGPT and more) can plan weeks too (v3.0.0). Still to do: host it, for apps that need a web address.
4. Mobile app (Android and iOS), only if needed.

## Notes

Calories and nutrients are rough guides worked out from the ingredients, not lab values. Families with allergies should still check labels on anything packaged. For health conditions, check with a doctor or dietitian.
