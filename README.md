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

- **v3.0.0: MCP server.** Adds `mcp-server/`, so other AI apps can use the same planner. Also fixes the allergy filter: a gluten allergy now removes every wheat dish, and no-dairy removes dishes that still have curd, milk or paneer after the oil swap.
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

## Use it from other AI apps (MCP server)

`mcp-server/server.py` gives any app that speaks MCP these tools: `plan_week`, `find_recipes`, `get_recipes`, `swap_meal`, `grocery_list`, `batch_cooking_plan`, and `save_week_page` (only when it runs on your own computer; saves to a `family-mealprep` folder in your home folder). In Claude, keep using the plugin or skill; you don't need this too.

Set it up once from the repo root (needs Python 3.10 or newer):

```
python3 -m venv .venv
.venv/bin/pip install -r mcp-server/requirements.txt
```

On Windows, use `.venv\Scripts\python` and `.venv\Scripts\pip` instead of `.venv/bin/...`.

**Gemini CLI and other apps on your computer.** Add this to the app's MCP settings (for Gemini CLI, `~/.gemini/settings.json`), with the full path to your copy of the repo:

```json
{
  "mcpServers": {
    "family-mealprep": {
      "command": "/full/path/to/family-mealprep/.venv/bin/python",
      "args": ["/full/path/to/family-mealprep/mcp-server/server.py"]
    }
  }
}
```

**ChatGPT and other web apps.** These need the server on the internet at an https address. On the machine that hosts it, behind something that provides https:

```
.venv/bin/python mcp-server/server.py --http --host 0.0.0.0 --port 8000 --allowed-host meals.example.com
```

Then add `https://meals.example.com/mcp` as a custom MCP server in the app ([ChatGPT's instructions](https://help.openai.com/en/articles/12584461)). Requests for any host name you didn't list with `--allowed-host` are refused. The server has no sign-in, so anyone with the address can use it. It doesn't save profiles or plans.

Run the tests with `.venv/bin/python -m unittest discover mcp-server`.

## Folder layout

```
.claude-plugin/
  plugin.json           plugin name, version and author
  marketplace.json      catalog that lists this one plugin
mcp-server/
  server.py             the planner as MCP tools for other AI apps
  test_server.py        tests for the server and the allergy filter
  requirements.txt      the one package it needs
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

Needs Python 3 only, no extra packages (the MCP server needs one).

## Roadmap

1. Claude skill (v1.0.0).
2. Claude plugin that wraps the skill (v2.0.0).
3. MCP server so other AI tools (Gemini, ChatGPT and more) can plan weeks too (v3.0.0). Next for this step: pick where to host it, for ChatGPT.
4. Mobile app (Android and iOS), only if needed.

## Notes

Calories and nutrients are rough guides worked out from the ingredients, not lab values. Families with allergies should still check labels on anything packaged. For health conditions, check with a doctor or dietitian.
