# Family meal prep MCP server

MCP is a common way for AI apps to use outside tools. This server gives any app that supports it the same recipes, food rules and planner as the Claude skill. It has no recipes of its own: it reads `skills/family-mealprep/`, so a recipe fixed there is fixed here too. Keep the whole repo together.

## Tools

| Tool | What it does |
| --- | --- |
| `plan_week` | Plans 7 days, with nutrients, calories, swap notes and the batch-cooking plan. Also applies swaps. |
| `grocery_list` | The shopping list for that week. |
| `find_recipes` | Recipes that fit the family, for suggestions and swaps. |
| `get_recipes` | Ingredients, steps, time and storage. |
| `save_week_page` | Saves the week page to `family-mealprep/week.html` in your home folder. Only when the server runs on your own computer. |

**Nothing about the family is stored.** The AI app sends the family's answers, a seed number and any swaps each time, and the server works out the same week again. After a recipe or planner update, the same answers can give a different week.

## Install

Needs Python 3.10 or newer. From the repo root:

```
python3 -m venv .venv
.venv/bin/pip install -r mcp-server/requirements.txt
```

On Windows use `.venv\Scripts\pip` and `.venv\Scripts\python`.

## Use it on your own computer

**Gemini CLI** (`~/.gemini/settings.json`) and **Claude Desktop** (`claude_desktop_config.json`) take the same block. Use full paths:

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

Restart the app and say "plan my family's meals this week".

In Claude, use either the plugin or this server, not both, or it will see two planners.

## Use it from ChatGPT and other web apps

Web apps can't reach your computer, so the server must run somewhere with a public `https://` address:

```
.venv/bin/python mcp-server/server.py --http --host 0.0.0.0 --port 8000 --public-host meals.example.com
```

Replace `meals.example.com` with your address; requests for any other name are refused. The hosting service or a tunnel provides the https part. Then add `https://meals.example.com/mcp` as a custom connector, with no sign-in.

There is no login: anyone who has the address can use the planner. It holds no family data, but families' answers do pass through it, so only host it somewhere you trust.

## Run the tests

```
.venv/bin/pip install -r mcp-server/requirements-dev.txt
.venv/bin/python -m pytest mcp-server
```
