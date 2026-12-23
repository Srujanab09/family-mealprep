# Adding the family's own recipes and tags

Own recipes live in `~/family-mealprep/my-recipes.json`, never in this skill's folder, which is replaced on every update. Don't edit `data/recipes.json`.

## Add a recipe
1. Get the dish name, ingredients and steps from them (typed, a photo or a link). Ask only for what's missing.
2. Fill in the rest yourself and write it to `recipe.json`:

```json
{
  "name": "Jackfruit curry",
  "meal": "lunch",
  "kind": "main",
  "ingredients": "2 cups raw jackfruit, 1 onion, 2 tomatoes, 1 cup coconut milk, 1 tbsp oil, salt",
  "steps": "Boil the jackfruit until soft. Cook the onion and tomato, add the jackfruit and coconut milk, simmer 10 minutes.",
  "serves": 4,
  "kcal": 180,
  "diet": "veg",
  "contains": [],
  "nutrients": ["fiber"],
  "colors": ["yellow", "red"],
  "added_sugar": "none",
  "ages": "1+ with less chili",
  "dinner": "same",
  "time": "40 minutes",
  "keeps": "2 to 3 days in the fridge",
  "tags": ["grandma's"]
}
```

- `meal`: drink, breakfast, lunch or snack. `kind`: for lunch main, base, side, dry vegetable or one dish; for snack quick or batch; leave it out otherwise.
- `ingredients`: spell out every one with amounts, separated by commas. Never "same as dosa batter": allergens are found by reading this.
- `contains`: every allergen from gluten, dairy, peanut, tree nuts, egg, fish, shellfish, soy, sesame. Think about what is inside packaged items. `[]` means you checked and there are none.
- `diet`: veg, egg or non-veg. `kcal`: for one adult serving. `nutrients`: only what a serving is a good source of, from protein, fiber, iron, calcium, omega-3.
- `added_sugar`: none, some or high; jaggery and honey count. `dinner`: same (lunch again), light, breakfast (breakfast for dinner) or no. `fried`: true if deep fried.
- `ages`: start with the youngest age it suits, then any advice: "all", "3+", or "2+. Under 4: grind the nuts fine". Families with a younger child won't get the dish. Think about whole nuts, hard or round pieces, honey and chili.
- Optional: `colors` (red, orange, yellow, green, purple, white, brown), `time`, `keeps`, `good_for` (one short line), `tags`.

3. Show them the recipe with your calories, allergens and diet, and get their yes.
4. Run `python3 scripts/plan_week.py add-recipe recipe.json` (`--replace` to change one they added before). Tell them any notes it prints: it marks allergens it finds even when `contains` missed them.

The dish now shows up in `candidates` and `suggest` and gets a head start over the bundled dishes, so new plans usually include it. To put it in a week already planned, swap it in.

## Tags
Any words they like: `python3 scripts/plan_week.py tag RECIPE_ID "kid favourite"` (`--remove` to take it off). It works on bundled recipes too; get ids from `candidates`. Use a tag with `candidates --tag "kid favourite"`, or add it to `likes` (more of it) or `avoid_foods` (none of it) in the profile. A tag never changes the allergy or diet rules.

## Pictures
Any recipe, bundled or theirs, can have a small picture on its card: `python3 scripts/plan_week.py add-image RECIPE_ID photo.jpg` (`remove-image RECIPE_ID` to take it out). It must be WebP, JPEG or PNG and at most 100 KB; if theirs is bigger, crop it square and shrink it to about 240 by 240 pixels first. Use only pictures they give you. Pictures are saved in `~/family-mealprep/images/`. Without one, the card shows a small drawing.

## See or remove
`python3 scripts/plan_week.py my-recipes` and `python3 scripts/plan_week.py remove-recipe RECIPE_ID` (ask first).

## Where files don't last (claude.ai)
After any change, give them `~/family-mealprep/my-recipes.json` (and the `images` folder beside it, if they added pictures) to keep, for example in their Claude Project's files. In a new chat, look for that file and add `--recipes PATH` to every command (pictures are read from an `images` folder beside it), or copy both back to `~/family-mealprep/` first.
