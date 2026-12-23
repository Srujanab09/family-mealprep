"""Recipes and tags people add themselves."""
import asyncio
import json
import subprocess
import sys

import pytest
from mcp import Client, StdioServerParameters

from server import RECIPES, planner
from test_server import EXAMPLES, SERVER, http_server, ok

SCRIPT = planner.__file__
CURRY = {'name': 'Jackfruit curry', 'meal': 'lunch', 'kind': 'main', 'diet': 'veg', 'contains': [], 'serves': 4, 'kcal': 180,
         'ingredients': '2 cups raw jackfruit, 1 onion, 1 cup coconut milk, 1 tbsp oil, salt', 'steps': 'Boil, then simmer.',
         'nutrients': ['fiber'], 'colors': ['yellow'], 'keeps': '2 to 3 days in the fridge', 'tags': ["Grandma's"]}


def with_(**changes):
    return {**CURRY, **changes}


@pytest.fixture
def own(tmp_path):
    return tmp_path / 'home' / 'my-recipes.json'


def test_added_recipe_is_planned_listed_and_bought(own):
    r, notes = planner.add_own(own, CURRY)
    R = planner.load(own)
    assert not notes and r['id'] == 'my-lunch-jackfruit-curry' and len(R) == len(RECIPES) + 1
    p = {'diet': 'vegan', 'allergies': ['gluten', 'dairy', 'nuts'], 'likes': ["grandma's"]}
    assert r['id'] in [c['id'] for c in planner.candidates(R, p, 'lunch', [], 'jackfruit', 9)]
    plan = planner.suggest(R, p, 1)
    planner.swap(plan, R, 'Monday', 'lunch', [r['id'], 'lunch-plain-rice' if 'lunch-plain-rice' in R else r['id']])
    assert 'raw jackfruit' in [i['name'] for i in planner.grocery(plan, R)[0]['Other']]
    assert 'Jackfruit curry' in planner.render(plan, R) and 'does not fit' not in planner.check(plan, R)


def test_planner_picks_own_recipes_by_itself(own):
    planner.add_own(own, CURRY)
    R = planner.load(own)
    for seed in range(5):
        plan = planner.suggest(R, {}, seed)
        assert any('my-lunch-jackfruit-curry' in m for d in plan['days'] for m in d['meals'].values())
        assert not [d['day'] for d in plan['days'] if planner.day_summary(plan, R, d)[1]]   # still balanced


@pytest.mark.parametrize('ingredients, allergen, allergy', [
    ('1 cup atta, water', 'gluten', 'wheat'), ('2 slices bread', 'gluten', 'gluten'), ('200 g paneer', 'dairy', 'milk'),
    ('1 tbsp ghee', 'dairy', 'dairy'), ('groundnuts', 'peanut', 'peanut'), ('10 cashews', 'tree nuts', 'nuts'),
    ('tofu', 'soy', 'soya'), ('1 tsp til', 'sesame', 'sesame'), ('2 tbsp mayonnaise', 'egg', 'eggs')])
def test_forgotten_allergen_is_caught(own, ingredients, allergen, allergy):
    r, notes = planner.add_own(own, with_(ingredients=ingredients))
    assert allergen in r['tags']['allergens'] and any(allergen in n for n in notes)
    assert not planner.fits(planner.load(own)[r['id']], {'diet': 'non-veg', 'allergies': [allergy]})[0]


@pytest.mark.parametrize('ingredients', ['1 cup coconut milk', '2 cups makki atta', 'rice noodles', '2 tbsp gluten-free soy-free sauce', 'a pinch of nutmeg', '1 eggplant', 'buckwheat'])
def test_harmless_lookalikes_are_not_flagged(ingredients):
    assert planner.own_recipe(with_(ingredients=ingredients))[0]['tags']['allergens'] == 'none'


def test_word_finder_agrees_with_the_bundled_tags():
    """The hand-tagged recipes are the yardstick; those written as "same as X" can't be read, hence the allowance."""
    for allergen in ('gluten', 'peanut', 'egg', 'sesame'):
        tagged = [r for r in RECIPES.values() if allergen in r['tags']['allergens']]
        missed = [r['name'] for r in tagged if not planner.finds(planner.FOUND_BY[allergen], planner.low(r) + ' ' + r['steps'].lower(), allergen)]
        assert len(missed) <= 9, (allergen, missed)


@pytest.mark.parametrize('changes, says', [
    ({'ingredients': '500 g chicken'}, 'non-veg'), ({'contains': ['fish']}, 'non-veg'), ({'contains': ['nutz']}, 'contains'), ({'kcal': 'lots'}, 'kcal'),
    ({'serves': 0}, 'serves'), ({'kind': None}, 'kind'), ({'meal': 'brunch'}, 'meal'), ({'name': ' '}, 'name'), ({'allergens': []}, 'unknown fields'), ({'steps': 5}, 'steps')])
def test_bad_recipes_are_refused_and_nothing_saved(own, changes, says):
    with pytest.raises(ValueError, match=says):
        planner.add_own(own, with_(**changes))
    assert not own.exists()
    with pytest.raises(ValueError, match='contains'):
        planner.own_recipe({k: v for k, v in CURRY.items() if k != 'contains'})


def test_sugar_egg_and_frying_are_worked_out():
    r, _ = planner.own_recipe(with_(ingredients='jaggery, 2 eggs', steps='Deep fry.'))
    assert (r['tags']['no_added_sugar'], r['tags']['diet'], planner.is_fried(r)) == ('no', 'Egg', True)


def test_replace_and_remove(own):
    r, _ = planner.add_own(own, CURRY)
    with pytest.raises(ValueError, match='already'):
        planner.add_own(own, CURRY)
    planner.add_own(own, with_(kcal=300), replace=True)
    assert planner.load(own)[r['id']]['tags']['kcal'] == 300
    planner.remove_own(own, r['id'])
    assert r['id'] not in planner.load(own)
    with pytest.raises(ValueError, match='skip_dishes'):
        planner.remove_own(own, 'lunch-chapati')


def test_tags_work_on_any_recipe_and_reach_the_filters(own):
    planner.add_own(own, CURRY)
    assert planner.tag_own(own, 'lunch-bajra-khichdi', ' Kid  Favourite ') == ['kid favourite']
    assert planner.tag_own(own, 'my-lunch-jackfruit-curry', 'kid favourite') == ["grandma's", 'kid favourite']
    R = planner.load(own)
    assert {r['id'] for r in planner.candidates(R, {}, 'lunch', [], '', 99, 'Kid favourite')} == {'lunch-bajra-khichdi', 'my-lunch-jackfruit-curry'}
    khichdi = R['lunch-bajra-khichdi']
    assert planner.like_bonus(khichdi, {'likes': ['kid favourite']}) == 1
    assert not planner.fits(khichdi, {'avoid_foods': ['kid favourite']})[0]
    assert planner.tag_own(own, 'my-lunch-jackfruit-curry', "grandma's", remove=True) == ['kid favourite']
    with pytest.raises(ValueError, match='Unknown'):
        planner.tag_own(own, 'nope', 'x')


def test_damaged_file_is_never_overwritten(own):
    own.parent.mkdir()
    own.write_text('{oops', encoding='utf-8')
    with pytest.raises(ValueError, match='nothing was changed'):
        planner.add_own(own, CURRY)
    assert own.read_text(encoding='utf-8') == '{oops'


def test_names_in_other_scripts_get_their_own_id():
    a, b = (planner.own_recipe(with_(name=n))[0]['id'] for n in ('పనస కూర', 'பலாக்காய் கறி'))
    assert a != b


def test_command_line(own, tmp_path):
    def run(*args):
        return subprocess.run([sys.executable, SCRIPT, *map(str, args), '--recipes', str(own)], capture_output=True, text=True)
    f = tmp_path / 'r.json'
    f.write_text(json.dumps(with_(ingredients='1 cup atta')), encoding='utf-8')
    assert 'gluten' in run('add-recipe', f).stdout
    assert run('tag', 'lunch-chapati', 'daily').returncode == 0
    listed = run('my-recipes').stdout
    assert 'my-lunch-jackfruit-curry' in listed and 'lunch-chapati' in listed
    assert 'jackfruit' in run('candidates', EXAMPLES / 'sample-profile.json', '--slot', 'lunch', '--tag', "grandma's").stdout
    assert run('add-recipe', f).stderr.startswith('error: ')
    assert run('remove-recipe', 'my-lunch-jackfruit-curry').returncode == 0


def test_mcp_add_then_use(own):
    async def go():
        async with Client(StdioServerParameters(command=sys.executable, args=[str(SERVER), '--recipes', str(own)])) as c:
            both = await asyncio.gather(*(c.call_tool('add_recipe', {'recipe': with_(name=n)}) for n in ('Curry A', 'Curry B')))
            assert not any(r.is_error for r in both), both
            assert (await c.call_tool('add_recipe', {'recipe': with_(name='Curry A')})).is_error
            await c.call_tool('tag_recipe', {'recipe_id': 'lunch-bajra-khichdi', 'tag': 'fun'})
            found = (await c.call_tool('find_recipes', {'profile': {}, 'slot': 'lunch', 'tag': 'fun'})).structured_content['recipes']
            week = await c.call_tool('plan_week', {'profile': {}, 'swaps': [{'day': 'Monday', 'meal': 'lunch', 'recipe_ids': ['my-lunch-curry-a']}]})
            gone = await c.call_tool('remove_recipe', {'recipe_id': 'my-lunch-curry-a'})
            return found, week, gone
    found, week, gone = asyncio.run(go())
    assert [r['id'] for r in found] == ['lunch-bajra-khichdi']
    assert not week.is_error and not gone.is_error
    assert [r['name'] for r in json.loads(own.read_text(encoding='utf-8'))['recipes']] == ['Curry B']


def test_hosted_server_can_offer_extra_recipes(own):
    planner.add_own(own, CURRY)
    with http_server('--recipes', str(own)) as port:
        got = ok('find_recipes', f'http://127.0.0.1:{port}/mcp', profile={}, slot='lunch', query='jackfruit')
    assert 'my-lunch-jackfruit-curry' in [r['id'] for r in got['recipes']]


# ---------- pictures ----------
PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 50
JPEG = b'\xff\xd8\xff' + b'0' * 50


def pictures_on_page(R):
    plan = planner.suggest(R, {}, 1)
    planner.swap(plan, R, 'Monday', 'breakfast', ['breakfast-vegetable-adai'])
    return planner.render(plan, R).count('<img class="tile pic" src="data:image/')


def test_bundled_pictures_are_usable():
    for f in planner.IMAGES.iterdir():
        if f.name != 'README.md':
            assert f.stem in RECIPES, f'{f.name} does not match a recipe id'
            assert f.suffix in ('.webp', '.jpg', '.jpeg', '.png') and planner.image_type(f.read_bytes()), f.name
            assert f.stat().st_size <= planner.IMAGE_MAX, f'{f.name} is too big'


def test_bundled_picture_is_found_by_name(tmp_path, monkeypatch):
    before = pictures_on_page(planner.load())
    (tmp_path / 'breakfast-vegetable-adai.png').write_bytes(PNG)
    monkeypatch.setattr(planner, 'IMAGES', tmp_path)
    assert before == 0 or list(planner.IMAGES.iterdir())
    assert pictures_on_page(planner.load()) >= 1


def test_own_picture_shows_replaces_and_goes(own, tmp_path):
    rid, photo = 'breakfast-vegetable-adai', tmp_path / 'photo.png'
    photo.write_bytes(PNG)
    planner.set_own_image(own, rid, photo)
    assert pictures_on_page(planner.load(own)) >= 1
    photo.write_bytes(JPEG)   # the name says png; what's inside counts
    assert planner.set_own_image(own, rid, photo).name == rid + '.jpeg'
    assert len(list((own.parent / 'images').iterdir())) == 1
    assert planner.drop_own_image(own, rid) and planner.load(own)[rid]['image'] == RECIPES[rid]['image']


def test_removing_a_recipe_removes_its_picture(own, tmp_path):
    photo = tmp_path / 'photo.png'
    photo.write_bytes(PNG)
    r, _ = planner.add_own(own, CURRY)
    saved = planner.set_own_image(own, r['id'], photo)
    planner.remove_own(own, r['id'])
    assert not saved.exists()


@pytest.mark.parametrize('data, says', [(b'<svg onload=x>', 'WebP'), (PNG + b'0' * 100_000, '100 KB'), (None, 'No picture')])
def test_bad_pictures_are_refused(own, tmp_path, data, says):
    photo = tmp_path / 'photo.png'
    if data:
        photo.write_bytes(data)
    with pytest.raises(ValueError, match=says):
        planner.set_own_image(own, 'lunch-chapati', photo)
    with pytest.raises(ValueError, match='Unknown'):
        planner.set_own_image(own, '../escape', photo)


def test_mcp_sets_a_picture(own, tmp_path):
    photo = tmp_path / 'photo.png'
    photo.write_bytes(PNG)
    target = StdioServerParameters(command=sys.executable, args=[str(SERVER), '--recipes', str(own)])
    ok('set_recipe_image', target, recipe_id='lunch-chapati', picture_path=str(photo))
    assert (own.parent / 'images' / 'lunch-chapati.png').read_bytes() == PNG
    assert ok('set_recipe_image', target, recipe_id='lunch-chapati')['removed'] is True


# ---------- ages ----------
@pytest.mark.parametrize('ages, fits_two, says', [('5+', False, ''), ('3 years+', False, ''), ('1+', True, None), ('all', True, None),
                                                  ('5+. Under 4: crush it', True, 'crush it'), ('', True, 'no age advice'), ('big kids only', True, 'big kids only')])
def test_ages_apply_to_own_recipes(ages, fits_two, says):
    r, notes = planner.own_recipe(with_(ages=ages))
    ok_, told = planner.fits(r, {'kids': [{'age': 2}]})
    assert ok_ is fits_two
    assert told == [] if not says else says in ' '.join(told)
    assert bool(notes) == (ages == 'big kids only')
    assert planner.fits(r, {'kids': [{'age': 9}]}) == (True, [])
