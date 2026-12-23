# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=2.4,<3"]
# ///
"""Tests for the meal prep server and the food filters.  Run: uv run server/test_server.py"""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mealprep_server as srv
from mcp import Client, StdioServerParameters

R, W = srv.RECIPES, srv.planner
SAMPLE = json.loads((srv.SKILL / 'examples' / 'sample-profile.json').read_text(encoding='utf-8'))

def passing(**profile):
    return [r for r in R.values() if W.fits(r, {'diet': 'non-veg', **profile})[0]]

class Filters(unittest.TestCase):
    def test_gluten_free_has_no_wheat(self):
        wheat = re.compile(r'\bwheat|\batta\b|maida|semolina|semiya|dalia|\bbread')
        bad = [r['id'] for r in passing(allergies=['gluten']) if wheat.search(r['ingredients'].lower().replace('makki atta', ''))]
        self.assertEqual(bad, [])
        self.assertNotIn('lunch-chapati', [r['id'] for r in passing(allergies=['gluten'])])

    def test_dairy_free_drops_dishes_the_oil_swap_cannot_fix(self):
        for profile in ({'allergies': ['dairy']}, {'no_dairy': True}):
            ids = [r['id'] for r in passing(**profile)]
            self.assertNotIn('breakfast-paneer-paratha', ids)
            self.assertNotIn('breakfast-rava-idli', ids)

    def test_dairy_note_names_the_curd(self):
        self.assertIn('leave out the curd', W.fits(R['lunch-vegetable-tehri'], {'no_dairy': True})[1][0])

    def test_other_wordings_mean_the_same_allergy(self):
        for said, tag in (('eggs', 'egg'), ('Milk allergy', 'dairy'), ('cashews', 'tree nuts'), ('wheat', 'gluten'), ('prawns', 'shellfish')):
            self.assertEqual(passing(allergies=[said]), passing(allergies=[tag]), said)
            self.assertLess(len(passing(allergies=[said])), len(passing()), said)
        self.assertEqual(passing(allergies=['egg and sesame']), passing(allergies=['egg', 'sesame']))

    def test_unknown_allergy_is_matched_on_ingredients(self):
        self.assertFalse([r['id'] for r in passing(allergies=['mustard']) if 'mustard' in r['ingredients'].lower()])

    def test_plural_foods_to_avoid(self):
        self.assertFalse([r['id'] for r in passing(avoid_foods=['mushrooms']) if 'mushroom' in r['ingredients'].lower()])

class Tools(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / 'meals'
        old = os.environ.get('FAMILY_MEALPREP_DIR')
        os.environ['FAMILY_MEALPREP_DIR'] = str(self.dir)
        self.addCleanup(lambda: os.environ.pop('FAMILY_MEALPREP_DIR') if old is None else os.environ.update(FAMILY_MEALPREP_DIR=old))

    async def call(self, name, local=True, **args):
        async with Client(srv.build(local)) as c:
            res = await c.call_tool(name, args)
        text = res.content[0].text
        if res.is_error: raise AssertionError(text)
        return json.loads(text) if text.startswith('{') else text

    async def fails(self, words, name, **args):
        with self.assertRaisesRegex(AssertionError, words): await self.call(name, **args)

    async def test_week_matches_the_skill_script(self):
        out = await self.call('plan_week', profile=SAMPLE)
        self.assertEqual([d['meals'] for d in out['plan']['days']], [d['meals'] for d in W.suggest(R, dict(SAMPLE), 1)['days']])
        self.assertEqual(out['problems'], [])
        self.assertTrue(all(not d['missing'] for d in out['days']))

    async def test_many_families_get_a_clean_week(self):
        for diet in ('veg', 'egg', 'non-veg', 'vegan'):
            for allergies in ([], ['gluten'], ['dairy', 'nuts'], ['gluten', 'dairy', 'nuts', 'sesame', 'soy', 'egg']):
                for style in ('same', 'light', 'breakfast', 'mix'):
                    out = await self.call('plan_week', profile={'diet': diet, 'allergies': allergies, 'dinner_style': style})
                    self.assertEqual(out['problems'], [], (diet, allergies, style))

    async def test_misspelt_field_is_an_error(self):
        await self.fails('allergy', 'plan_week', profile={'allergy': ['peanut']})

    async def test_unknown_allergy_is_flagged(self):
        self.assertIn('mustard', (await self.call('plan_week', profile={'allergies': ['mustard']}))['allergy_warning'])

    async def test_swap_updates_dinner_and_leftovers(self):
        plan = (await self.call('plan_week', profile=SAMPLE))['plan']
        n = next(i for i, d in enumerate(plan['days']) if d['lunch_is_leftover'])
        cook, old = plan['days'][n - 1], plan['days'][n]['meals']['lunch'][0]
        fits = [r for r in R.values() if W.fits(r, SAMPLE)[0] and W.lunch_role(r) == 'main' and r['id'] != old]
        keeps = next(r['id'] for r in fits if W.keeps_days(r)); fresh = next(r['id'] for r in fits if not W.keeps_days(r))
        for new, leftover in ((keeps, True), (fresh, False)):
            ids = [new] + cook['meals']['lunch'][1:]
            out = await self.call('swap_meal', plan=plan, day=cook['day'], slot='lunch', recipe_ids=ids)
            a, b = out['plan']['days'][n - 1], out['plan']['days'][n]
            self.assertEqual((a['meals']['lunch'], a['meals']['dinner']), (ids, ids))
            self.assertEqual(b['lunch_is_leftover'], leftover)
            self.assertEqual(b['meals']['lunch'][0], new if leftover else old)
            self.assertEqual(b['meals']['lunch'], b['meals']['dinner'])

    async def test_swap_refuses_bad_choices(self):
        plan = (await self.call('plan_week', profile=SAMPLE))['plan']
        async def swap(words, slot, i): await self.fails(words, 'swap_meal', plan=plan, day='Monday', slot=slot, recipe_ids=[i])
        nutty = next(r['id'] for r in R.values() if r['meal'] == 'snack' and r['tags']['nut_free'] == 'no')
        await swap('food rules', 'snack', nutty)
        await swap("can't go in lunch", 'lunch', 'lunch-chapati')
        await swap('No recipe', 'lunch', 'made-up')

    async def test_plan_edited_to_break_an_allergy(self):
        plan = (await self.call('plan_week', profile=SAMPLE))['plan']
        plan['days'][0]['meals']['snack'] = [next(r['id'] for r in R.values() if r['meal'] == 'snack' and r['tags']['nut_free'] == 'no')]
        self.assertTrue((await self.call('grocery_list', plan=plan))['problems'])
        await self.fails('Not saved', 'save_week_page', plan=plan)
        self.assertFalse(self.dir.exists())

    async def test_finding_and_reading_recipes(self):
        found = (await self.call('find_recipes', profile=SAMPLE, slot='lunch', need=['iron'], query='paneer', limit=3))['recipes']
        self.assertTrue(0 < len(found) <= 3)
        self.assertTrue((await self.call('get_recipe', recipe_id=found[0]['id'], profile=SAMPLE))['fits_family'])
        await self.fails('No recipe', 'get_recipe', recipe_id='nope')

    async def test_guides_open(self):
        for t in ('first-questions', 'planning-rules', 'grocery-photo', 'safety'):
            self.assertIn('#', await self.call('planning_guide', topic=t))

    async def test_saving(self):
        self.assertIsNone((await self.call('load_family'))['profile'])
        await self.call('save_family', profile=SAMPLE)
        saved = (await self.call('load_family'))['profile']
        self.assertEqual(saved['allergies'], ['tree nuts'])
        plan = (await self.call('plan_week', profile=saved))['plan']
        self.assertIn('Grocery list', Path((await self.call('save_week_page', plan=plan))['saved']).read_text(encoding='utf-8'))
        (self.dir / 'family-profile.json').write_text('{"diet": "??"}')
        await self.fails("can't be read", 'load_family')

    async def test_web_version_cannot_save(self):
        async with Client(srv.build(local=False)) as c:
            names = {t.name for t in (await c.list_tools()).tools}
        self.assertFalse(names & {'save_family', 'load_family', 'save_week_page'})

    async def test_over_a_real_stdio_connection(self):
        params = StdioServerParameters(command=sys.executable, args=[srv.__file__])
        async with Client(params) as c:
            self.assertEqual(len((await c.list_tools()).tools), 10)
            self.assertFalse((await c.call_tool('plan_week', {'profile': SAMPLE})).is_error)

if __name__ == '__main__':
    unittest.main()
