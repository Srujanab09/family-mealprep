# Family meal prep in a browser

A free web page anyone can open, with no Claude, no AI and no sign-in. A family fills in a short form (who's eating, diet, allergies, dishes to skip, likes, cooking days, usual dinner) and gets the same week page the Claude skill makes: the week at a glance, recipes day by day, a grocery list and a cooking plan.

- **Same planner, same rules:** it runs `skills/family-mealprep/scripts/plan_week.py` with the 438 bundled recipes, so allergy, diet, young-child and sugar rules work exactly as in the skill.
- **Nothing is stored:** the answers travel in the page address. Bookmark a plan to come back to the same week, or share the link. **Change answers** opens the form filled in, and **Show a different week** gives fresh ideas for the same answers.
- **Python only:** no packages to install.
- Families can't add their own recipes here, since a public site has no file of theirs to keep them in. That stays in the Claude plugin and the MCP server on their own computer.

## Try it on your computer

From the repo root:

```
python3 web/app.py
```

Then open http://127.0.0.1:8000. Stop it with Ctrl+C.

## Put it online for free on Render

This works once the web app is on `main`. Render's free plan runs a small web service at no cost. It goes to sleep after 15 minutes with no visitors, and the next visit takes about a minute to wake it up, so the first page can be slow. Each account gets 750 free hours a month, and sleeping time doesn't count.

1. Sign up at [render.com](https://render.com) with your GitHub account.
2. Click **New > Web Service** and pick the **family-mealprep** repository. Give Render access to it if it asks.
3. Fill in:
   - **Branch:** `main`
   - **Language:** Python 3
   - **Build command:** `python --version`
   - **Start command:** `python web/app.py --host 0.0.0.0`
   - **Compute plan** (called instance type in older screens): Free
   - Under **Advanced**, set the health check path to `/healthz`
4. Click **Deploy web service**. After a minute or two, Render shows the address, something like `https://family-mealprep.onrender.com`. Open it and plan a week.

Render deploys again by itself each time `main` changes.

The repo also has a `render.yaml` with the same settings, for **New > Blueprint** in Render. Either way works. Check that the plan says **Free** before you confirm, since Render's default for new services is a paid one.

## Other free hosts

`web/app.py` is a standard Python WSGI app named `app`, so any host that runs Python can run it. Give it the start command above; it reads the port from `$PORT`. A busier site can run it with gunicorn instead: `gunicorn --chdir web app:app`.

## Pages

| Address | What it is |
| --- | --- |
| `/` | The form |
| `/plan?...` | The week page for those answers |
| `/api/plan?...` | The same week as JSON: the days and dishes, grocery list, cooking plan and safety reminders |
| `/healthz` | Says `ok`, for the host's health check |

The form fields are: `adults`, `kids` (ages, separated by commas), `diet` (`veg`, `egg`, `non-veg` or `vegan`), `allergy` (repeat for each: `tree nuts`, `peanut`, `gluten`, `dairy`, `egg`, `soy`, `sesame`, `fish`, `shellfish`), `allergy_other`, `no_dairy`, `kids_no_sugar`, `no_sugar`, `jain`, `avoid`, `skip`, `likes`, `pantry` (lists separated by commas), `cook` (repeat for each day), `dinner` (`same`, `light`, `breakfast` or `mix`), `start`, `kcal` and `seed` (the week number).

## Adding AI chat later

The form version is built so a chat can sit on top without changing the planner. A chat would turn a message like "no paneer this week" into a change of answers (here, adding paneer to `avoid`), then call `/api/plan` with the new answers and show the result. For one-off swaps ("change Tuesday lunch"), the planner already has `swap()`, which the MCP server uses, so `/api/plan` could take a list of swaps the same way.

## Tests

```
python3 -m pip install pytest
python3 -m pytest web/tests
```
