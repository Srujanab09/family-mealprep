"""Talks to the server the way an AI app does: in-process, over stdin/stdout and over HTTP."""
import asyncio
import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from server import RECIPES, planner, server

SERVER = Path(__file__).resolve().parent.parent / 'server.py'
EXAMPLES = SERVER.parent.parent / 'skills' / 'family-mealprep' / 'examples'
RAO = json.loads((EXAMPLES / 'sample-profile.json').read_text(encoding='utf-8'))


def call(tool, target=server, **args):
    async def go():
        async with Client(target) as c:
            return await c.call_tool(tool, args)
    return asyncio.run(go())


def ok(tool, target=server, **args):
    result = call(tool, target, **args)
    assert not result.is_error, result.content
    return result.structured_content


def ids(week):
    return [{m: [r['id'] for r in d['meals'][m]] for m in d['meals']} for d in week['days']]


def day(week, name):
    return next(d for d in week['days'] if d['day'] == name)


def test_same_week_as_the_skill():
    sample = json.loads((EXAMPLES / 'sample-plan.json').read_text(encoding='utf-8'))
    week = ok('plan_week', profile=RAO)
    assert ids(week) == [d['meals'] for d in sample['days']]
    assert week['summary_table'].count('\n') == 8 and '| **Mon** |' in week['summary_table']
    assert any('3-year-old' in n and 'mashed or halved' in n for n in week['must_change']['Chole (chickpea curry)'])
    assert ok('plan_week', profile=RAO, seed=2) != week


@pytest.mark.parametrize('rules', [
    {}, {'diet': 'vegan'}, {'diet': 'non-veg', 'allergies': ['fish', 'egg']}, {'allergies': ['gluten']},
    {'allergies': ['dairy', 'sesame']}, {'diet': 'vegan', 'allergies': ['gluten', 'nuts', 'soy', 'sesame'], 'no_added_sugar': True},
    {'dinner_style': 'breakfast', 'cooking_days': ['Saturday']}, {'dinner_style': 'light', 'kids': [{'age': 0.5}], 'start_day': 'Sunday'}])
def test_every_dish_in_every_plan_fits(rules):
    for seed in range(5):
        week = ok('plan_week', profile=rules, seed=seed)
        assert len(week['days']) == 7
        p = {**rules, 'kids_no_added_sugar': 'kids' in rules}
        for d in ids(week):
            for meal in d.values():
                assert all(planner.fits(RECIPES[i], p)[0] for i in meal)
        ok('grocery_list', profile=rules, seed=seed)


def test_impossible_rules_are_reported_not_hidden():
    week = ok('plan_week', profile={'avoid_foods': ['a']})
    assert any('no recipe fits' in g for g in week['gaps'])


def test_swap_changes_only_that_meal():
    before = ok('plan_week', profile=RAO)
    choice = next(r for r in ok('find_recipes', profile=RAO, slot='breakfast', query='dosa')['recipes'])
    swaps = [{'day': 'Tuesday', 'meal': 'breakfast', 'recipe_ids': [choice['id']]}]
    after = ok('plan_week', profile=RAO, swaps=swaps)
    expected = ids(before)
    expected[1]['breakfast'] = [choice['id']]
    assert ids(after) == expected and after['swaps'] == swaps


def test_lunch_swap_moves_dinner_and_leftovers():
    # the sample family has lunch again for dinner, and Wednesday's pot is Thursday's lunch
    before = ok('plan_week', profile=RAO)
    assert day(before, 'Thursday')['lunch_is_leftover']
    new = ['lunch-bajra-khichdi', 'lunch-kosambari-moong-dal-salad']
    after = ok('plan_week', profile=RAO, swaps=[{'day': 'Wednesday', 'meal': 'lunch', 'recipe_ids': new}])
    wed = ids(after)[2]
    assert wed['lunch'] == wed['dinner'] == new
    assert not day(after, 'Thursday')['lunch_is_leftover']


def test_swap_recomputes_seed_add_on():
    # Saturday relies on the seed add-on for omega-3; chia lemon water covers it instead
    assert day(ok('plan_week', profile=RAO), 'Saturday')['add_ons']
    week = ok('plan_week', profile=RAO, swaps=[{'day': 'Saturday', 'meal': 'drink', 'recipe_ids': ['drink-chia-lemon-water']}])
    assert day(week, 'Saturday')['add_ons'] == [] and 'omega-3' in day(week, 'Saturday')['covers']


@pytest.mark.parametrize('recipe', ['made-up-dish', 'lunch-chapati'])
def test_bad_swaps_are_refused(recipe):
    result = call('plan_week', profile={'allergies': ['gluten']}, swaps=[{'day': 'Monday', 'meal': 'lunch', 'recipe_ids': [recipe]}])
    assert result.is_error and 'not swapped' in result.content[0].text


@pytest.mark.parametrize('profile', [{'allergy': ['nuts']}, {'diet': 'carnivore'}, {'daily_kcal_target': 500}, {'cooking_days': ['Funday']}])
def test_bad_answers_are_refused(profile):
    assert call('plan_week', profile=profile).is_error


def test_grocery_list_is_short_and_marks_pantry():
    got = ok('grocery_list', profile=RAO)
    assert 'Pantry staples' not in got['sections']
    assert [i for s in got['sections'].values() for i in s if i['name'] == 'paneer' and i['have']]


def test_recipe_details_flag_a_misfit():
    got = ok('get_recipes', profile={'allergies': ['gluten']}, recipe_ids=['lunch-chapati', 'drink-chia-lemon-water'])
    assert [r['fits_family'] for r in got['recipes']] == [False, True]
    assert got['recipes'][0]['steps']
    assert call('get_recipes', profile={}, recipe_ids=['nope']).is_error


def test_reminders_match_the_family():
    baby = ' '.join(ok('plan_week', profile={'kids': [{'age': 0.8}], 'allergies': ['mustard', 'gluten']})['reminders'])
    for word in ('honey', 'choking', 'added sugar', 'not tagged for mustard', 'hing'):
        assert word in baby
    assert ok('plan_week', profile={})['reminders'] == []


def test_stdio_saves_the_page(tmp_path):
    target = StdioServerParameters(command=sys.executable, args=[str(SERVER), '--pages-dir', str(tmp_path / 'pages'), '--recipes', str(tmp_path / 'my.json')])
    saved = ok('save_week_page', target, profile=RAO)
    page = Path(saved['saved_to'])
    assert page.parent == tmp_path / 'pages'
    assert page.read_text(encoding='utf-8') == (EXAMPLES / 'sample-week.html').read_text(encoding='utf-8')


@contextmanager
def http_server(*extra):
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(SERVER), '--http', '--port', str(port), *extra])
    try:
        for _ in range(100):
            assert proc.poll() is None, 'server stopped'
            try:
                socket.create_connection(('127.0.0.1', port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        yield port
    finally:
        proc.terminate()
        proc.wait(10)


def status(port, host):
    body = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
            'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}}}
    req = urllib.request.Request(f'http://127.0.0.1:{port}/mcp', json.dumps(body).encode(), {
        'Host': host, 'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as err:
        return err.code


def test_http_plans_and_never_writes_files():
    with http_server('--public-host', 'meals.example.com') as port:
        url = f'http://127.0.0.1:{port}/mcp'
        assert len(ok('plan_week', url, profile=RAO)['days']) == 7

        async def names():
            async with Client(url) as c:
                return {t.name for t in (await c.list_tools()).tools}
        assert asyncio.run(names()) == {'plan_week', 'grocery_list', 'find_recipes', 'get_recipes'}
        assert status(port, 'meals.example.com') == 200
        assert status(port, 'evil.example.net') == 421
