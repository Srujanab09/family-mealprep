# First questions

Ask these ONCE per family, in ONE message, numbered, each with short example answers. Don't overwhelm: no other questions until the first plan is shown. Anything they skip uses the default.

## Remember the answers (never ask twice)
Before asking anything, look for saved answers: earlier in this chat, in a project file named `family-profile.json`, or in what Claude remembers about this family. If you find them, don't ask again. Show the short summary and ask only "Anything changed this week?"

After they answer the first time:
1. Write `family-profile.json` (format below).
2. If Claude's memory is on, save one line such as "Family food profile: 2 adults, kids 3 and 8, veg, no tree nuts, skip rava upma, cook Sun and Wed, dinner is lunch again."
3. Offer the file so they can keep it, for example in their Claude Project's files, so any chat can find it.
When they change an answer ("we're vegan now"), update the file and the memory line, and say the change back in a few words.

1. **Who's eating?** How many adults, and how many kids with their ages. (Default: 2 adults, no kids.)
2. **Diet?** Veg, egg, non-veg or vegan, plus any limits like no dairy or no added sugar for the kids. (Default: veg.)
3. **Allergies or foods to avoid?** For example nuts, gluten, sesame, mushrooms, or a vegetable someone won't eat. (Default: none.)
4. **One or two dishes to skip?** Dishes the family doesn't enjoy, so they never show up. (Default: none.)
5. **What do you enjoy?** Favourite dishes or styles: South Indian, North Indian, a mix, kid favourites. (Default: a mix.)
6. **Cooking days?** Once or twice a week, which days, and how much time. (Default: Sunday and Wednesday.)
7. **What do you usually have for dinner?** Lunch again (cook once, eat twice), something fresh and light, or a breakfast-style dish like dosa or upma. (Default: a mix of all three.)

Only later, and only if it helps: a daily calorie target per adult, and a photo of the groceries they already have.

Example message:
> To plan your week, I have 7 quick questions. Answer any you like; I'll use sensible defaults for the rest.
> 1. Who's eating? (e.g. 2 adults, kids 3 and 8)
> 2. Diet? (veg / egg / non-veg / vegan; no dairy? no added sugar for kids?)
> 3. Any allergies or foods to avoid? (e.g. nuts, mushrooms)
> 4. One or two dishes your family doesn't like?
> 5. What do you enjoy? (South Indian, North Indian, a mix, kid favourites)
> 6. Which days do you cook? (default Sunday and Wednesday)
> 7. What do you usually have for dinner? (lunch again / something light / breakfast-style like dosa or upma)

## Profile format (profile.json)

```json
{
  "family_name": "The Rao family",
  "adults": 2,
  "kids": [{"age": 3}, {"age": 8}],
  "diet": "veg",                      // veg | egg | non-veg | vegan
  "no_dairy": false,
  "kids_no_added_sugar": true,        // applies to the whole plan when there are kids, since families eat the same food
  "no_added_sugar": false,            // the whole family
  "allow_sweets": false,              // true lets high-sugar sweets in
  "allergies": ["tree nuts"],         // tree nuts | peanut | gluten | sesame | soy | egg | dairy | shellfish | fish
  "avoid_foods": ["mushroom"],        // matched against dish names and ingredients
  "skip_dishes": ["Rava upma"],       // matched against dish names and ingredients, so dishes that contain it are skipped too
  "likes": ["south indian", "paneer"],// small boost, matched against names, sections and ingredients
  "cooking_days": ["Sunday", "Wednesday"],
  "dinner_style": "same",             // same (lunch again, cook once a day) | light | breakfast | mix (default)
  "daily_kcal_target": 1900,          // optional, per adult
  "pantry": ["spinach", "paneer"],    // optional, from a grocery photo or what they say they have
  "fried_this_week": false,           // true allows one deep-fried dish; default is about once a month
  "start_day": "Monday"
}
```
(Write real JSON without the comments.)

Mapping answers: "eggetarian" is egg; "Jain" means veg plus avoid_foods ["onion","garlic","potato","carrot","beetroot","radish","ginger"]; "lactose intolerant" is no_dairy; "nut allergy" without detail is ["tree nuts","peanut"].
