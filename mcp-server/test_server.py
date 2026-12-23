"""Run with: python3 -m unittest discover mcp-server"""
import json, os, re, socket, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as S
from mcp import Client, StdioServerParameters, stdio_client

P = S.planner
SAMPLE = json.loads((S.ROOT / 'skills/family-mealprep/examples/sample-profile.json').read_text(encoding='utf-8'))
SERVER = str(Path(S.__file__).resolve())


def profile(**k):
    return S.Profile(**k)


def allowed(**k):
    p = S.raw(profile(allow_sweets=True, fried_this_week=True, **k))
    return [r for r in S.RECIPES.values() if P.fits(r, p)[0]]


class Allergies(unittest.TestCase):
    def test_gluten_allergy_removes_every_gluten_dish(self):
        bad = [r['name'] for r in allowed(diet='non-veg', allergies=['gluten']) if 'gluten' in r['tags']['allergens'].lower()]
        self.assertEqual(bad, [])

    def test_no_dairy_removes_dishes_where_only_the_ghee_can_go(self):
        for k in ({'allergies': ['dairy']}, {'no_dairy': True}):
            bad = [r['name'] for r in allowed(diet='non-veg', **k) if 'removes only' in r['tags']['dairy']]
            self.assertEqual(bad, [])

    def test_dairy_note_mentions_the_curd(self):
        ok, notes = P.fits(S.RECIPES[next(i for i, r in S.RECIPES.items() if r['name'] == 'Vegetable tehri')], S.raw(profile(no_dairy=True)))
        self.assertTrue(ok); self.assertIn('no curd', notes[0])

    def test_plural_food_is_avoided_too(self):
        for many, one in (('mushrooms', 'mushroom'), ('tomatoes', 'tomato')):
            self.assertEqual([r['name'] for r in allowed(avoid_foods=[many]) if one in P.low(r)], [])
        self.assertTrue(any('peanut' in P.low(r) for r in allowed(avoid_foods=['peas'])))

    def test_unknown_allergy_or_diet_is_refused(self):
        for k in ({'allergies': ['mustard']}, {'diet': 'jain'}, {'alergies': ['peanut']}):
            with self.assertRaises(ValueError): profile(**k)


class Planning(unittest.TestCase):
    def test_same_plan_as_the_skill(self):
        got = S.plan_week(S.Profile(**SAMPLE)).plan
        want = json.loads((S.ROOT / 'skills/family-mealprep/examples/sample-plan.json').read_text(encoding='utf-8'))
        self.assertEqual([d.model_dump() for d in got.days], want['days'])

    def test_many_families_get_only_dishes_that_fit(self):
        for diet in ('veg', 'egg', 'non-veg', 'vegan'):
            for allergies in ([], ['gluten'], ['dairy'], ['tree nuts', 'peanut'], ['gluten', 'dairy', 'soy', 'sesame']):
                for style in ('same', 'light', 'breakfast', 'mix'):
                    w = S.plan_week(profile(diet=diet, allergies=allergies, dinner_style=style, kids=[{'age': 3}], kids_no_added_sugar=True))
                    self.assertNotIn('does not fit', w.overview)
                    self.assertNotIn('nothing fits', w.overview, (diet, allergies, style))
                    S.grocery_list(w.plan); S.batch_cooking_plan(w.plan); P.render(w.plan.model_dump(exclude_none=True), S.RECIPES)

    def test_misspelled_food_is_reported(self):
        self.assertIn('"mushroon" in avoid_foods', S.plan_week(profile(avoid_foods=['mushroon'])).overview)


class Swapping(unittest.TestCase):
    def setUp(self):
        self.plan = S.plan_week(S.Profile(**SAMPLE)).plan
        self.days = {d.day: d for d in self.plan.days}

    def pick(self, slot, **k):
        used = {i for d in self.plan.days for m in d.meals.model_dump().values() for i in m}
        rows = S.find_recipes(self.plan.profile, slot, limit=30)
        return next(r.id for r in rows if r.id not in used and all(f(S.RECIPES[r.id]) for f in k.values()))

    def test_lunch_swap_updates_dinner_and_leftovers(self):
        self.assertTrue(self.days['Thursday'].lunch_is_leftover)
        new = self.pick('lunch', keeps=P.keeps_days)
        after = {d.day: d for d in S.swap_meal(self.plan, 'Wednesday', 'lunch', [new]).plan.days}
        self.assertEqual(after['Wednesday'].meals.lunch, [new]); self.assertEqual(after['Wednesday'].meals.dinner, [new])
        self.assertEqual(after['Thursday'].meals.lunch[0], new); self.assertEqual(after['Thursday'].meals.dinner, after['Thursday'].meals.lunch)
        self.assertEqual(after['Monday'], self.days['Monday'])

    def test_no_leftover_of_a_dish_that_does_not_keep(self):
        new = self.pick('lunch', keeps=lambda r: not P.keeps_days(r))
        thu = {d.day: d for d in S.swap_meal(self.plan, 'Wednesday', 'lunch', [new]).plan.days}['Thursday']
        self.assertFalse(thu.lunch_is_leftover); self.assertEqual(thu.meals, self.days['Thursday'].meals)

    def test_dinner_swap_is_no_longer_same_as_lunch(self):
        new = self.pick('breakfast')
        mon = S.swap_meal(self.plan, 'Monday', 'dinner', [new]).plan.days[0]
        self.assertEqual(mon.dinner_note, 'Breakfast for dinner'); self.assertEqual(mon.meals.lunch, self.days['Monday'].meals.lunch)

    def test_omega3_add_on_follows_the_drink(self):
        plain = self.pick('drink', plain=lambda r: 'omega-3' not in r['tags']['nutrients'])
        mon = S.swap_meal(self.plan, 'Monday', 'drink', [plain]).plan.days[0]
        self.assertEqual(mon.add_ons, [P.SEED_ADD_ON])

    def test_bad_swaps_are_refused(self):
        nutty = next(r['id'] for r in S.RECIPES.values() if r['meal'] == 'snack' and r['tags']['nut_free'] == 'no')
        for slot, i in (('snack', nutty), ('lunch', self.pick('drink')), ('snack', 'made-up-dish')):
            with self.assertRaises(ValueError): S.swap_meal(self.plan, 'Monday', slot, [i])


class OverTheWire(unittest.IsolatedAsyncioTestCase):
    async def use(self, target):
        async with Client(target) as c:
            tools = {t.name for t in (await c.list_tools()).tools}
            week = await c.call_tool('plan_week', {'profile': SAMPLE})
            self.assertFalse(week.is_error, week.content)
            groceries = await c.call_tool('grocery_list', {'plan': week.structured_content['plan']})
            self.assertFalse(groceries.is_error, groceries.content)
            refused = await c.call_tool('plan_week', {'profile': {'allergies': ['mustard']}})
            self.assertTrue(refused.is_error)
            if 'save_week_page' in tools:
                saved = await c.call_tool('save_week_page', {'plan': week.structured_content['plan']})
                page = Path(re.search(r'Saved to (.*\.html)', saved.content[0].text)[1])
                self.assertIn('Grocery list', page.read_text(encoding='utf-8'))
            return tools

    async def test_stdio(self):
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, 'HOME': home, 'USERPROFILE': home}
            tools = await self.use(stdio_client(StdioServerParameters(command=sys.executable, args=[SERVER], env=env)))
        self.assertIn('save_week_page', tools)

    async def test_http(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
        proc = subprocess.Popen([sys.executable, SERVER, '--http', '--port', str(port), '--allowed-host', 'meals.example.com'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try: socket.create_connection(('127.0.0.1', port), 0.2).close(); break
                except OSError: time.sleep(0.1)
            url = f'http://127.0.0.1:{port}/mcp'
            self.assertNotIn('save_week_page', await self.use(url))
            self.assertEqual(self.status(url, 'evil.example'), 421)
            self.assertNotEqual(self.status(url, 'meals.example.com'), 421)
        finally:
            proc.terminate(); proc.wait()

    def status(self, url, host):
        req = urllib.request.Request(url, b'{}', {'Host': host, 'Content-Type': 'application/json'})
        try: return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req).status
        except urllib.error.HTTPError as err:
            with err: return err.code


if __name__ == '__main__':
    unittest.main()
