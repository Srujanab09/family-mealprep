#!/usr/bin/env python3
"""Family meal prep on the web: a form anyone can fill in a browser to get a week plan, with no AI and no sign-in.

  python3 web/app.py                       open http://127.0.0.1:8000 on this computer
  python3 web/app.py --host 0.0.0.0        what a host such as Render runs (the port comes from $PORT)

Needs Python 3 only, no extra packages. Every rule, recipe and page comes from skills/family-mealprep/scripts/plan_week.py,
the same planner the Claude skill and the MCP server use. Nothing is stored: the family's answers travel in the page
address, so a plan can be bookmarked or shared, and the same answers always give the same week.

Pages: /  the form.  /plan?...  the week page.  /api/plan?...  the same week as JSON, for a chat or app built on top later.
"""
import argparse
import html
import json
import os
import re
import sys
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlencode
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'skills' / 'family-mealprep' / 'scripts'))
import plan_week as planner  # noqa: E402

RECIPES = planner.load()   # bundled recipes only: a public site has no family's own recipe file
MAX_QUERY = 4000
DIETS = {'veg': 'Vegetarian', 'egg': 'Eggetarian (veg plus eggs)', 'non-veg': 'Non-vegetarian', 'vegan': 'Vegan'}
ALLERGIES = ['tree nuts', 'peanut', 'gluten', 'dairy', 'egg', 'soy', 'sesame', 'fish', 'shellfish']
DINNERS = {'same': 'Lunch again (cook once, eat twice)', 'light': 'Something fresh and light',
           'breakfast': 'A breakfast-style dish, like dosa or upma', 'mix': 'A mix of these'}
JAIN = ['onion', 'garlic', 'potato', 'carrot', 'beetroot', 'radish', 'ginger']
LISTS = {'avoid': 'avoid_foods', 'skip': 'skip_dishes', 'likes': 'likes', 'pantry': 'pantry'}
SECURITY = [('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
                                        "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"),
            ('X-Content-Type-Options', 'nosniff'), ('Referrer-Policy', 'no-referrer')]


# ---------- answers ----------
def words(text):
    """A comma-separated box as a list: at most 50 items of up to 80 characters."""
    out = [w.strip() for w in re.split(r'[,\n]', text or '') if w.strip()]
    if len(out) > 50 or any(len(w) > 80 for w in out):
        raise ValueError('Keep each list to 50 items of up to 80 characters.')
    return out


def number(text, low, high, what, whole=True):
    try:
        n = float(text)
    except (TypeError, ValueError):
        raise ValueError(f'{what} should be a number.') from None
    if not low <= n <= high or (whole and n != int(n)):
        raise ValueError(f'{what} should be a {"whole " if whole else ""}number from {low} to {high:,}.')
    return int(n) if n == int(n) else n


def profile_from(q):
    """The family's answers from the form, checked. Returns (profile, seed, errors). q maps a field to its list of values."""
    one = lambda k, d='': (q.get(k) or [d])[0].strip()
    errors, p = [], {}
    def check(fn):
        try:
            fn()
        except ValueError as err:
            errors.append(str(err))
    p['family_name'] = one('family')[:80] or None
    check(lambda: p.__setitem__('adults', number(one('adults', '2'), 1, 20, 'Adults')))
    def kids():
        ages = [a for a in re.split(r'[,\s]+', one('kids')) if a]
        if len(ages) > 15:
            raise ValueError('Add up to 15 kids.')
        p['kids'] = [{'age': number(a, 0, 17, "Each kid's age", whole=False)} for a in ages]
    check(kids)
    diet = one('diet', 'veg')
    if diet not in DIETS:
        errors.append('Pick a diet from the list.')
    p['diet'] = diet if diet in DIETS else 'veg'
    def allergies():
        picked = [a for a in q.get('allergy', []) if a in ALLERGIES]
        p['allergies'] = picked + [a for a in words(one('allergy_other')) if a.lower() not in picked]
    check(allergies)
    p['no_dairy'] = bool(one('no_dairy'))
    p['kids_no_added_sugar'] = bool(one('kids_no_sugar'))
    p['no_added_sugar'] = bool(one('no_sugar'))
    for field, key in LISTS.items():
        check(lambda field=field, key=key: p.__setitem__(key, words(one(field))))
    if one('jain'):
        p['avoid_foods'] = p.get('avoid_foods', []) + [f for f in JAIN if f not in p.get('avoid_foods', [])]
    cook = [d for d in planner.DAYS if d in q.get('cook', [])]
    if 'cook' in q and not cook:
        errors.append('Pick at least one cooking day.')
    p['cooking_days'] = cook or ['Sunday', 'Wednesday']
    dinner = one('dinner', 'mix')
    p['dinner_style'] = dinner if dinner in DINNERS else 'mix'
    if one('kcal'):
        check(lambda: p.__setitem__('daily_kcal_target', number(one('kcal'), 1200, 4000, 'The calorie target')))
    start = one('start', 'Monday')
    p['start_day'] = start if start in planner.DAYS else 'Monday'
    if any(k['age'] < 2 for k in p.get('kids', [])):
        p['kids_no_added_sugar'] = True   # references/safety.md: no added sugar under 2
    seed = 1
    if one('seed'):
        try:
            seed = number(one('seed'), 0, 1_000_000, 'The week number')
        except ValueError:
            seed = 1
    return {k: v for k, v in p.items() if v is not None}, seed, errors


def plan_for(p, seed):
    plan = planner.suggest(RECIPES, dict(p), seed)
    empty = [f"{d['day']} {s}" for d in plan['days'] for s in planner.SLOTS if not d['meals'][s]]
    return plan, empty


# ---------- pages ----------
def e(s):
    return html.escape(str(s), quote=True)


PAGE_CSS = (':root{color-scheme:light;' + planner.LIGHT + '}@media(prefers-color-scheme:dark){:root{color-scheme:dark;' + planner.DARK + '}}'
            '''*{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);color:var(--ink)}
header{background:var(--top);color:var(--topink);padding:22px 16px}header h1{margin:0;font-size:1.6rem}header p{margin:4px 0 0}
main{max-width:760px;margin:0 auto;padding:16px}fieldset{border:1px solid var(--line);border-radius:12px;margin:0 0 16px;padding:12px 16px 16px;background:var(--soft)}
legend{font-weight:700;padding:0 6px}label{display:block;margin:10px 0 4px;font-weight:600}.hint{color:var(--mute);font-size:.9rem;font-weight:400}
input[type=text],input[type=number],select{width:100%;padding:9px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink);font:inherit}
.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:0 16px}
.checks{display:flex;flex-wrap:wrap;gap:6px 18px;margin-top:6px}.checks label{display:flex;gap:6px;align-items:center;margin:0;font-weight:400}
button{font:inherit;font-weight:700;background:var(--lunch);color:#fff;border:0;border-radius:10px;padding:12px 22px;cursor:pointer}
.errors{background:var(--warnbg);color:var(--warn);border-radius:10px;padding:10px 16px;margin-bottom:16px}.errors li{margin:2px 0}
footer{color:var(--mute);font-size:.9rem;max-width:760px;margin:0 auto;padding:0 16px 32px}a{color:var(--link)}''')

TOP_CSS = ('.webbar{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}.webbar a,.webbar button{font:inherit;font-size:.95rem;padding:7px 14px;border-radius:999px;'
           'border:1px solid var(--line);background:var(--soft);color:var(--ink);text-decoration:none;cursor:pointer}'
           '.webnote{background:var(--warnbg);color:var(--warn);border-radius:10px;padding:8px 16px;margin:0 0 12px}.webnote li{margin:2px 0}'
           '@media print{.webbar{display:none}}')


def form_page(q=None, errors=()):
    q = q or {}
    one = lambda k, d='': (q.get(k) or [d])[0]
    many = lambda k, d=(): q.get(k, list(d))
    checked = lambda on: ' checked' if on else ''
    text = lambda name, label, hint, ph='': (f'<label for="{name}">{label} <span class="hint">{hint}</span></label>'
                                            f'<input type="text" id="{name}" name="{name}" maxlength="1000" placeholder="{e(ph)}" value="{e(one(name))}">')
    opts = lambda choices, cur: ''.join(f'<option value="{e(k)}"{" selected" if k == cur else ""}>{e(v)}</option>' for k, v in choices.items())
    boxes = lambda name, values, cur: ''.join(f'<label><input type="checkbox" name="{name}" value="{e(v)}"{checked(v in cur)}>{e(v.capitalize())}</label>' for v in values)
    err = ('<div class="errors" role="alert"><b>Please fix these:</b><ul>' + ''.join(f'<li>{e(x)}</li>' for x in errors) + '</ul></div>') if errors else ''
    cook = many('cook', ['Sunday', 'Wednesday'])
    body = f'''{err}<form action="plan" method="get">
<fieldset><legend>Who's eating</legend><div class="row">
<div><label for="adults">Adults</label><input type="number" id="adults" name="adults" min="1" max="20" value="{e(one('adults', '2'))}"></div>
<div><label for="kids">Kids' ages <span class="hint">for example 3, 8</span></label><input type="text" id="kids" name="kids" maxlength="100" value="{e(one('kids'))}"></div>
</div>{text('family', 'Family name', 'optional, shown on the page', 'The Rao family')}</fieldset>
<fieldset><legend>Food rules</legend>
<label for="diet">Diet</label><select id="diet" name="diet">{opts(DIETS, one('diet', 'veg'))}</select>
<div class="checks"><label><input type="checkbox" name="jain" value="1"{checked(one('jain'))}>Jain (no onion, garlic or root vegetables)</label>
<label><input type="checkbox" name="no_dairy" value="1"{checked(one('no_dairy'))}>No dairy</label>
<label><input type="checkbox" name="kids_no_sugar" value="1"{checked(one('kids_no_sugar'))}>No added sugar for kids</label>
<label><input type="checkbox" name="no_sugar" value="1"{checked(one('no_sugar'))}>No added sugar for anyone</label></div>
<label>Allergies <span class="hint">treated as strict</span></label><div class="checks">{boxes('allergy', ALLERGIES, many('allergy'))}</div>
{text('allergy_other', 'Other allergies', 'separate with commas')}
{text('avoid', 'Foods to avoid', 'separate with commas', 'mushroom, brinjal')}
{text('skip', 'Dishes you skip', 'separate with commas', 'Rava upma')}</fieldset>
<fieldset><legend>What you like</legend>
{text('likes', 'Favourite dishes or styles', 'separate with commas', 'south indian, paneer, ragi')}
{text('pantry', 'Already at home', 'used first, separate with commas', 'spinach, carrot')}</fieldset>
<fieldset><legend>How you cook</legend>
<label>Cooking days</label><div class="checks">{boxes('cook', planner.DAYS, cook)}</div>
<label for="dinner">Usual dinner</label><select id="dinner" name="dinner">{opts(DINNERS, one('dinner', 'mix'))}</select>
<div class="row"><div><label for="start">Week starts on</label><select id="start" name="start">{opts({d: d for d in planner.DAYS}, one('start', 'Monday'))}</select></div>
<div><label for="kcal">Calories per adult a day <span class="hint">optional</span></label><input type="number" id="kcal" name="kcal" min="1200" max="4000" step="50" value="{e(one('kcal'))}"></div></div>
</fieldset><button type="submit">Plan my week</button></form>'''
    return page('Plan your family\'s week', 'Plan your family\'s week',
                'Balanced Indian family meals for 7 days, with a grocery list and a cooking plan. Free, no sign-in, nothing saved.', body)


def page(title, h1, lead, body):
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)}</title><style>{PAGE_CSS}</style></head><body><header><h1>{e(h1)}</h1><p>{e(lead)}</p></header><main>{body}</main>'
            '<footer>Calories and nutrients are rough guides from the ingredients, not lab values. Families with allergies should check labels on anything '
            'packaged. For health conditions, check with a doctor or dietitian.</footer></body></html>')


def week_page(q, p, seed):
    plan, empty = plan_for(p, seed)
    answers = {k: v for k, v in q.items() if k != 'seed'}
    notes = planner.reminders(plan['profile'])
    if empty:
        notes.insert(0, f"No recipe fits {len(empty)} meal{'s' if len(empty) != 1 else ''} this week ({', '.join(empty[:4])}{', and more' if len(empty) > 4 else ''}). "
                        'Loosen a food rule to fill them.')
    top = (f'<style>{TOP_CSS}</style><nav class="webbar" aria-label="Plan actions"><a href="./?{e(urlencode(answers, doseq=True))}">Change answers</a>'
           f'<a href="plan?{e(urlencode({**answers, "seed": [str(seed + 1)]}, doseq=True))}">Show a different week</a>'
           '<button type="button" onclick="print()">Print</button></nav>'
           + (('<ul class="webnote">' + ''.join(f'<li>{e(n)}</li>' for n in notes) + '</ul>') if notes else ''))
    return planner.render(plan, RECIPES, {
        'top': top,
        'answers_end': 'Not saved anywhere. Bookmark this page to come back to the same week, or use Change answers.',
        'end': 'Want a change? Use Change answers, for example to add a dish to skip, or Show a different week for fresh ideas.'})


def week_json(p, seed):
    plan, empty = plan_for(p, seed)
    sections, people = planner.grocery(plan, RECIPES)
    name = lambda i: {'id': i, 'name': RECIPES[i]['name'], 'kcal': RECIPES[i]['tags'].get('kcal')}
    days = []
    for d in plan['days']:
        have, missing, kcal = planner.day_summary(plan, RECIPES, d)
        days.append({'day': d['day'], 'cooking_day': d['cook_day'], 'dinner_note': d['dinner_note'], 'add_ons': d['add_ons'],
                     'meals': {s: [name(i) for i in d['meals'][s]] for s in planner.SLOTS}, 'covers': have, 'missing': missing, 'kcal_per_adult': kcal})
    return {'profile': plan['profile'], 'seed': seed, 'summary_table': planner.summary_table(plan, RECIPES), 'days': days,
            'empty_meals': empty, 'reminders': planner.reminders(plan['profile']), 'batch_cooking': planner.batch_plan(plan, RECIPES),
            'grocery': {'adult_size_portions': round(people, 1),
                        'sections': {s: [{k: i[k] for k in ('name', 'qty', 'use_first', 'have')} for i in items]
                                     for s, items in sections.items() if items and s != 'Pantry staples'}}}


# ---------- the web app ----------
def app(environ, start_response):
    """A plain WSGI app, so any Python host can run it (the server below, gunicorn, and so on)."""
    method, path = environ.get('REQUEST_METHOD', 'GET'), environ.get('PATH_INFO', '/')
    raw = environ.get('QUERY_STRING', '')

    def send(status, body, kind='text/html; charset=utf-8', extra=()):
        data = body.encode('utf-8')
        start_response(status, [('Content-Type', kind), ('Content-Length', str(len(data))), *SECURITY, *extra])
        return [b''] if method == 'HEAD' else [data]

    if method not in ('GET', 'HEAD'):
        return send('405 Method Not Allowed', 'Only GET is supported.', 'text/plain; charset=utf-8', [('Allow', 'GET, HEAD')])
    if len(raw) > MAX_QUERY:
        return send('414 URI Too Long', form_page(errors=['Those answers are too long. Shorten the lists and try again.']))
    q = parse_qs(raw, max_num_fields=200)
    if path == '/healthz':
        return send('200 OK', 'ok', 'text/plain; charset=utf-8')
    if path == '/':
        return send('200 OK', form_page(q))
    if path in ('/plan', '/api/plan'):
        p, seed, errors = profile_from(q)
        if path == '/api/plan':
            body = {'errors': errors} if errors else week_json(p, seed)
            return send('400 Bad Request' if errors else '200 OK', json.dumps(body, ensure_ascii=False), 'application/json; charset=utf-8')
        if errors:
            return send('400 Bad Request', form_page(q, errors))
        return send('200 OK', week_page(q, p, seed))
    return send('404 Not Found', page('Not found', 'Page not found', 'That page does not exist.', '<p><a href="/">Plan a week</a></p>'))


class ThreadingServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True   # one slow visitor doesn't hold up the rest


class QuietHandler(WSGIRequestHandler):
    def log_message(self, fmt, *args):   # log the page only, never the family's answers in the address
        sys.stderr.write(f'{self.command} {self.path.split("?")[0]} {args[1] if len(args) > 1 else ""}\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--host', default='127.0.0.1', help='address to listen on (default: this computer only; a host needs 0.0.0.0)')
    ap.add_argument('--port', type=int, default=int(os.environ.get('PORT', 8000)), help='default: $PORT, or 8000')
    a = ap.parse_args()
    with make_server(a.host, a.port, app, server_class=ThreadingServer, handler_class=QuietHandler) as server:
        print(f'Family meal prep: open http://{"127.0.0.1" if a.host == "0.0.0.0" else a.host}:{a.port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
