"""Checks for the web app. Run from the repo root: python3 -m pytest web/tests"""
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from wsgiref.simple_server import make_server

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as web  # noqa: E402

planner = web.planner
RAO = [('adults', '2'), ('kids', '3, 8'), ('diet', 'veg'), ('allergy', 'tree nuts'), ('kids_no_sugar', '1'), ('avoid', 'mushroom'),
       ('skip', 'Rava upma, Bread upma'), ('likes', 'south indian, paneer, ragi'), ('cook', 'Sunday'), ('cook', 'Wednesday'),
       ('dinner', 'same'), ('kcal', '1900'), ('pantry', 'spinach, paneer, carrot')]


def get(path, query=(), method='GET'):
    out = {}
    def start(status, headers):
        out['status'] = int(status.split()[0]); out['headers'] = dict(headers)
    body = b''.join(web.app({'REQUEST_METHOD': method, 'PATH_INFO': path, 'QUERY_STRING': urlencode(query)}, start)).decode()
    return out['status'], out['headers'], body


def plan_ids(query):
    status, _, body = get('/api/plan', query)
    assert status == 200, body
    week = json.loads(body)
    return week, [m['id'] for d in week['days'] for s in planner.SLOTS for m in d['meals'][s]]


def test_form_page():
    status, headers, body = get('/')
    assert status == 200 and headers['Content-Type'].startswith('text/html')
    for field in ('name="adults"', 'name="kids"', 'name="diet"', 'name="allergy"', 'name="cook"', 'name="dinner"', 'action="plan"'):
        assert field in body
    assert 'value="Sunday" checked' in body and 'value="Wednesday" checked' in body   # the default cooking days


def test_change_answers_fills_the_form_back_in():
    _, _, body = get('/', RAO)
    assert 'value="3, 8"' in body and 'value="tree nuts" checked' in body and '<option value="same" selected>' in body


def test_typed_text_is_never_run_as_html():
    evil = '"><script>alert(1)</script>'
    for path in ('/', '/plan'):
        _, _, body = get(path, [('family', evil), ('likes', evil)])
        assert '<script>alert(1)' not in body


def test_week_page_uses_the_same_planner():
    status, _, body = get('/plan', RAO)
    assert status == 200
    p, seed, errors = web.profile_from({k: [v for kk, v in RAO if kk == k] for k, _ in RAO})
    assert not errors and seed == 1
    plan = planner.suggest(planner.load(), dict(p), 1)
    for d in plan['days']:
        for ids in d['meals'].values():
            for i in ids:
                assert planner.e(web.RECIPES[i]['name']) in body
    assert 'Groceries' in body and 'Cooking plan' in body and 'The week at a glance' in body


def test_week_page_speaks_to_web_visitors_not_chat_users():
    _, _, body = get('/plan', RAO)
    assert 'Change answers' in body and 'Show a different week' in body and 'seed=2' in body
    assert 'swap Tuesday lunch' not in body and 'won&#x27;t be asked again' not in body
    assert 'Under 4: whole nuts' in body   # safety reminders show at the top


def test_a_different_week_gives_different_dishes():
    _, first = plan_ids(RAO)
    _, second = plan_ids(RAO + [('seed', '2')])
    assert first != second
    assert plan_ids(RAO)[1] == first   # same answers, same week, so a bookmark keeps working


@pytest.mark.parametrize('extra', [
    [('diet', 'vegan')],
    [('allergy', 'gluten'), ('allergy', 'peanut'), ('allergy', 'dairy')],
    [('no_dairy', '1'), ('no_sugar', '1')],
    [('jain', '1')],
    [('diet', 'egg'), ('allergy_other', 'sesame, soy')],
    [('kids', '1.5')],
])
def test_every_dish_follows_the_food_rules(extra):
    query = [(k, v) for k, v in RAO if k not in {k for k, _ in extra}] + extra
    week, ids = plan_ids(query)
    assert ids
    for i in ids:
        assert planner.fits(web.RECIPES[i], week['profile'])[0], (i, extra)


def test_jain_and_young_kids_change_the_answers():
    week, _ = plan_ids([('jain', '1'), ('kids', '1')])
    assert {'onion', 'garlic', 'potato'} <= set(week['profile']['avoid_foods'])
    assert week['profile']['kids_no_added_sugar'] is True   # no added sugar under 2
    assert any(r.startswith('Under 2') for r in week['reminders'])


def test_json_has_the_whole_week():
    week, ids = plan_ids(RAO)
    assert len(week['days']) == 7 and len(ids) > 20
    assert week['grocery']['sections'] and week['batch_cooking'] and week['summary_table'].startswith('| Day |')
    assert 'Pantry staples' not in week['grocery']['sections']


@pytest.mark.parametrize('query, message', [
    ([('adults', '0')], 'Adults'),
    ([('adults', 'two')], 'Adults'),
    ([('kids', '3, 40')], "kid's age"),
    ([('kcal', '500')], 'calorie target'),
    ([('cook', 'Funday')], 'cooking day'),
    ([('avoid', 'x' * 81)], '80 characters'),
])
def test_bad_answers_come_back_with_a_reason(query, message):
    status, _, body = get('/plan', query)
    assert status == 400 and 'Please fix these' in body
    status, _, body = get('/api/plan', query)
    assert status == 400 and any(message.lower() in x.lower() for x in json.loads(body)['errors'])


def test_unknown_choices_fall_back_safely():
    week, _ = plan_ids([('dinner', 'feast'), ('start', 'Someday'), ('seed', '-4')])
    assert week['profile']['dinner_style'] == 'mix' and week['profile']['start_day'] == 'Monday' and week['seed'] == 1
    status, _, _ = get('/plan', [('diet', 'carnivore')])
    assert status == 400


def test_other_requests():
    assert get('/healthz')[0] == 200
    assert get('/nope')[0] == 404
    status, headers, _ = get('/plan', RAO, 'POST')
    assert status == 405 and headers['Allow'] == 'GET, HEAD'
    status, headers, body = get('/plan', RAO, 'HEAD')
    assert status == 200 and body == '' and int(headers['Content-Length']) > 1000
    assert get('/plan', [('likes', 'a,' * 3000)])[0] == 414


def test_security_headers():
    headers = get('/')[1]
    assert "default-src 'none'" in headers['Content-Security-Policy'] and "frame-ancestors 'none'" in headers['Content-Security-Policy']
    assert headers['X-Content-Type-Options'] == 'nosniff' and headers['Referrer-Policy'] == 'no-referrer'


def test_the_planner_page_is_unchanged_without_the_web_extras():
    plan = planner.suggest(web.RECIPES, dict(web.profile_from({})[0]), 1)
    page = planner.render(plan, web.RECIPES)
    assert 'swap Tuesday lunch' in page and 'webbar' not in page


def test_many_visitors_at_once():
    server = make_server('127.0.0.1', 0, web.app, server_class=web.ThreadingServer, handler_class=web.QuietHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f'http://127.0.0.1:{server.server_port}/api/plan?{urlencode(RAO)}'
        with ThreadPoolExecutor(8) as pool:
            weeks = list(pool.map(lambda _: urlopen(url, timeout=30).read(), range(8)))
        assert len(set(weeks)) == 1   # every visitor gets the same week for the same answers
    finally:
        server.shutdown()
        server.server_close()
