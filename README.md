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

- **v3.0.1: safer for young kids.** Dishes the youngest child (1 or older) can't eat are left out, "under 4" choking advice shows as a note on the card, and a skipped dish is also skipped inside other dishes. Update if you have a child under 5.
- **v3.0.0: MCP server.** Other AI apps can use the planner too: see [mcp-server/README.md](mcp-server/README.md). Also fixes the allergy filters: earlier versions let some wheat dishes into gluten-free plans and some paneer, curd and milk dishes into dairy-free plans, so update if you use either.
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

## Use it in other AI apps

The MCP server in `mcp-server/` works with apps on your computer (Gemini CLI, Claude Desktop) and, once you host it, web apps such as ChatGPT. Setup is in [mcp-server/README.md](mcp-server/README.md).

## Add it to Claude as a skill only

Claude needs a zip of the skill folder itself, with SKILL.md one level down. GitHub's green **Code > Download ZIP** button gives a zip of the whole repo, which Claude won't take as a skill.

1. Make the skill zip: download the repo, unzip it, open `skills/`, and zip the `family-mealprep` folder (on a Mac: right-click it > Compress; on Windows: right-click > Send to > Compressed folder). The zip should open to `family-mealprep/SKILL.md`.
2. In Claude, open **Settings > Capabilities** and turn on code execution.
3. Under **Skills**, upload `family-mealprep.zip`.
4. In a new chat, say "plan my family's meals this week".

## Folder layout

```
.claude-plugin/
  plugin.json           plugin name, version and author
  marketplace.json      catalog that lists this one plugin
skills/plan-week/       /family-mealprep:plan-week shortcut
skills/grocery-list/    /family-mealprep:grocery-list shortcut
skills/family-mealprep/
  SKILL.md              what Claude reads first: when to use the skill and the steps
  data/recipes.json     438 recipes with ingredients, steps and tags
  scripts/plan_week.py  picks the week, checks balance, makes the page and grocery list
  references/           first questions, planning rules, grocery photo flow, safety
  examples/             a sample family, its plan and its week page
mcp-server/
  server.py             the MCP server; uses the recipes and planner above
  tests/                checks for the server and the food-rule filters
```

## Try the planner locally

```
cd skills/family-mealprep
python3 scripts/plan_week.py suggest examples/sample-profile.json --out plan.json
python3 scripts/plan_week.py check plan.json
python3 scripts/plan_week.py render plan.json --out week.html
python3 scripts/plan_week.py candidates examples/sample-profile.json --slot lunch --need iron,calcium
```

Needs Python 3 only, no extra packages. (The MCP server needs one package; see its README.)

## Roadmap

1. Claude skill (v1.0.0).
2. Claude plugin that wraps the skill (v2.0.0).
3. MCP server so other AI tools (Gemini, ChatGPT and more) can plan weeks too (v3.0.0).
4. Mobile app (Android and iOS), only if needed.

## Notes

Calories and nutrients are rough guides worked out from the ingredients, not lab values. Families with allergies should still check labels on anything packaged. For health conditions, check with a doctor or dietitian.
