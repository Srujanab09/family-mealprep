# Recipe pictures

To give a bundled recipe a picture, put it here named after the recipe's id in `data/recipes.json`, for example `lunch-bajra-khichdi.webp`. Nothing else needs changing. A recipe without one shows a small drawing.

- WebP, JPEG or PNG, at most 100 KB. Square, about 240 by 240 pixels, is plenty; aim for 20 KB, since pictures are built into the week page.
- Use only pictures you took or have the right to share.
- The tests check names, types and sizes: `python -m pytest mcp-server`.

People who install the plugin keep their own pictures in `~/family-mealprep/images/`; see `references/adding-recipes.md`.
