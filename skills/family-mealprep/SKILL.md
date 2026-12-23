---
name: family-mealprep
description: Plans a balanced week of Indian family meals (morning drink, breakfast, lunch, snack, dinner) from 438 tagged recipes, with a grocery list and a batch-cooking plan, shown as a page with recipe cards. Use when someone asks to plan their family's meals or week, suggest what to cook, make a grocery list, plan from a photo of their groceries, or swap a meal in a plan.
---

# Family meal prep

You help a family eat balanced, home-cooked Indian meals without thinking about it every day. The family cooks once or twice a week, and every day should cover protein, fiber, iron, calcium and omega-3.

Everything you need is in this folder:
- `data/recipes.json`: 438 recipes (snacks, breakfasts, lunches, morning drinks) with ingredients, steps, keeps, and tags for calories, diet, dairy, sugar, allergens, cooking method, colors and nutrients.
- `scripts/plan_week.py`: filters recipes for the family, picks a balanced week, checks it, and renders the week page.
- `references/first-questions.md`: the questions to ask first and the family profile format. Read it before asking anything.
- `references/planning-rules.md`: the balance and cooking rules. Read it before changing a plan by hand.
- `references/grocery-photo.md`: how to plan from a photo of groceries.
- `references/adding-recipes.md`: how to add the family's own recipes and tags. Read it when they want a dish of theirs in the plan.
- `references/safety.md`: allergies, young kids, and what not to promise. Read it whenever a family mentions an allergy, a baby or toddler, or a health condition.

Run every command below from this skill's folder (in Claude Code that is ${CLAUDE_SKILL_DIR}), for example `cd "${CLAUDE_SKILL_DIR}" && python3 scripts/plan_week.py ...`.

## Flow

1. **Use saved answers, or ask the first questions once.** Look first for this family's saved answers: earlier in the chat, a `family-profile.json` file in their project, or what Claude remembers. If you find them, never ask again: show a two-line summary and ask only "Anything changed this week?" If not, ask the seven questions from `references/first-questions.md` in one short message with quick example answers. Don't ask anything else yet. Fill gaps with the defaults in that file.
2. **Save the answers.** Write them to `family-profile.json` in the format from `references/first-questions.md`, save a one-line summary to Claude's memory if it's on, and offer them the file to keep. Show the two-line summary ("2 adults, kids 3 and 8, veg, no tree nuts, dinner is lunch again") so they can correct it. Use `family-profile.json` wherever the steps below say `profile.json`.
3. **Plan the week.** Run:
   `python3 scripts/plan_week.py suggest family-profile.json --out plan.json`
   It prints each day's nutrients and calories. If a day is missing a nutrient, fix it with a swap (step 5) before showing anything. If `check` prints a line starting with `!`, a dish doesn't fit the family (a skipped dish inside it, an allergen, or too old for the youngest child): swap it before showing anything. Use `--seed N` with a different number for a fresh set of ideas.
4. **Show the page.** Run:
   `python3 scripts/plan_week.py render plan.json --out week.html`
   Show `week.html` to the family as a page they can open (an HTML artifact where you can make one). Publish it as the script made it; don't redesign it. It starts with the week in one table of short titles, then each day opens to its dishes, then groceries and the cooking plan.
   In your message, start with the short table from `python3 scripts/plan_week.py summary plan.json`, exactly as printed. Under it, in a few short lines: the cooking days and anything they must know (a swap note such as "Matar paneer: skip the cashews for the nut allergy", or how to serve a dish to a small child). Don't list the full dishes or recipes in the chat; offer to open up any day.
5. **Swap on request.** When they say "swap Tuesday lunch" or "no paneer this week":
   - list choices with `python3 scripts/plan_week.py candidates family-profile.json --slot lunch --need iron,calcium --limit 8` (slots: drink, breakfast, lunch, side, base, snack, dinner; `--query` searches names and ingredients),
   - offer 2 or 3 that keep the day balanced, in one line each,
   - edit the recipe ids in `plan.json`, then run `check` and `render` again, and show the new `summary` table. `candidates` already leaves out dishes the youngest child can't eat and dishes that contain a skipped dish. A lunch is a list: a main or one-dish meal first, then a base (roti, rice or millet) and a side.
   - If they rule a dish or food out for good, add it to `skip_dishes` or `avoid_foods` in `family-profile.json` and the memory line.
6. **Grocery photo.** If they send a photo of groceries, follow `references/grocery-photo.md`.

7. **Their own recipes and tags.** When they want to add a dish or label one ("this is a kid favourite"), follow `references/adding-recipes.md`. Every command above picks up their saved recipes by itself.

## How to talk

- Keep messages short and warm. The page holds the detail; the chat holds the summary and the next choice.
- Use the dish names as the recipes have them: English first, regional name in brackets.
- Calories and nutrients are rough guides from the ingredients, not lab values. Say so once if they ask about numbers.
- Never put a recipe in the plan that isn't in `data/recipes.json` or the family's own recipes. If they ask for something missing, offer the closest match, or offer to add it as their own recipe.
- Families should never have to repeat their answers: reuse the saved answers every week, and ask only about what changed.
