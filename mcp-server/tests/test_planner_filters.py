"""The family's food rules are strict: these guard the filters in plan_week.py."""
import re

import pytest

from server import RECIPES, planner

OPEN = {'diet': 'non-veg', 'fried_this_week': True, 'allow_sweets': True}


def allowed(**profile):
    return [r for r in RECIPES.values() if planner.fits(r, {**OPEN, **profile})[0]]


@pytest.mark.parametrize('allergy', ['gluten', 'sesame', 'soy', 'egg', 'shellfish', 'fish'])
def test_tagged_allergen_never_gets_through(allergy):
    left = allowed(allergies=[allergy])
    assert left and not [r['name'] for r in left if allergy in r['tags']['allergens'].lower()]


def test_gluten_free_family_never_gets_chapati():
    assert 'Chapati' not in [r['name'] for r in allowed(allergies=['gluten'])]


def test_dairy_that_cannot_be_removed_is_left_out():
    left = allowed(allergies=['dairy'])
    assert not [r['name'] for r in left if 'removes only' in r['tags']['dairy']]
    assert 'Paneer paratha' not in [r['name'] for r in left]


def test_dairy_notes_name_everything_to_leave_out():
    p = {**OPEN, 'no_dairy': True}
    for r in allowed(no_dairy=True):
        dairy, notes = r['tags']['dairy'], ' '.join(planner.fits(r, p)[1])
        for food in ('curd', 'milk'):
            if f'no {food}' in dairy:
                assert re.search('leave out.*' + food, notes), r['name']


def test_dairy_swap_does_not_suggest_another_allergen():
    p = {**OPEN, 'allergies': ['dairy', 'sesame', 'peanut']}
    for r in allowed(allergies=p['allergies']):
        assert not re.search('sesame|groundnut|peanut', ' '.join(n for n in planner.fits(r, p)[1] if n.startswith('Dairy'))), r['name']


@pytest.mark.parametrize('typed, same_as', [('Eggs', 'egg'), ('milk', 'dairy'), ('lactose intolerance', 'dairy'), ('wheat', 'gluten'),
                                            ('soya', 'soy'), ('cashews', 'tree nuts'), ('prawns', 'shellfish'), ('Peanut allergy', 'peanut')])
def test_everyday_allergy_names(typed, same_as):
    assert allowed(allergies=[typed]) == allowed(allergies=[same_as]) != allowed()


def test_untagged_allergy_is_matched_on_ingredients():
    assert not [r['name'] for r in allowed(allergies=['mustard']) if 'mustard' in r['ingredients'].lower()]


@pytest.mark.parametrize('diet', ['vegetarian', 'jain', 'pescatarian', ''])
def test_unknown_diet_never_gets_meat(diet):
    assert all(r['tags']['diet'].startswith('Veg') for r in allowed(diet=diet))


def test_non_veg_spellings():
    assert allowed(diet='Non vegetarian') == allowed(diet='nonveg') == allowed(diet='non-veg')


KID2 = {'kids': [{'age': 6}, {'age': 2}]}


def test_dishes_too_old_for_the_youngest_are_left_out():
    left = {r['name'] for r in allowed(**KID2)}
    too_old = {r['name'] for r in RECIPES.values() if re.match(r'5\+.*(skip (it|them) for under 4|too firm)', r.get('ages') or '')}
    assert too_old and not too_old & left
    assert too_old & {r['name'] for r in allowed(kids=[{'age': 6}])}


def test_dishes_that_can_be_adapted_stay_with_a_note():
    r = next(r for r in RECIPES.values() if (r.get('ages') or '').startswith('5+ as made. Under 4: crush'))
    ok, notes = planner.fits(r, {**OPEN, **KID2})
    assert ok and any('2-year-old' in n and 'crush' in n for n in notes)


def test_choking_advice_is_always_a_note():
    p = {**OPEN, **KID2}
    risky = [r for r in allowed(**KID2) if re.search(r'under 4', r.get('ages') or '', re.I)]
    assert risky and all(any('2-year-old' in n for n in planner.fits(r, p)[1]) for r in risky)


def test_baby_does_not_limit_the_family():
    assert allowed(kids=[{'age': 0.5}]) == allowed()
    assert allowed(kids=[{'age': 0.5}, {'age': 2}]) == allowed(kids=[{'age': 2}])


def test_skipped_dish_is_skipped_inside_other_dishes():
    assert 'Upma pesarattu' in {r['name'] for r in allowed()}
    assert 'Upma pesarattu' not in {r['name'] for r in allowed(skip_dishes=['Rava upma'])}


def test_nut_advice_reaches_toddler_families_however_it_is_worded():
    p = {**OPEN, 'kids': [{'age': 2}]}
    lemon_rice = next(r for r in RECIPES.values() if r['name'].startswith('Lemon rice'))
    assert any('peanuts ground or left out' in n for n in planner.fits(lemon_rice, p)[1])
    assert planner.fits(lemon_rice, {**OPEN, 'kids': [{'age': 8}]})[1] == []


# ---------- short titles and the week page ----------
@pytest.mark.parametrize('name, title', [
    ('Kosambari (moong dal salad)', 'Kosambari'), ('Hemp, banana and ragi smoothie', 'Hemp smoothie'), ('Poori with potato masala', 'Poori'),
    ('Chapati, sabzi and dal box', 'Chapati box'), ('Boiled eggs, pepper and roti or toast', 'Boiled eggs'), ('Thai-style vegetable green curry', 'Green curry'),
    ('Curd and fruit cup', 'Curd cup'), ('(only brackets)', '(only brackets)'), ('Plain', 'Plain')])
def test_short_titles(name, title):
    assert planner.short(name) == title


def test_every_recipe_has_a_short_title():
    for r in RECIPES.values():
        assert 0 < len(planner.short(r['name'])) <= 26 and len(planner.short(r['name']).split()) <= 3, r['name']


def test_page_shows_the_week_and_escapes_text():
    plan = planner.suggest(RECIPES, {'family_name': '<script>x</script>', 'kids': [{'age': 2}]}, 3)
    page = planner.render(plan, RECIPES)
    assert '<script>x' not in page and page.count('<details class="day"') == 7
    for icon in set(re.findall(r'href="#i-([a-z]+)"', page)):
        assert f'id="i-{icon}"' in page
    for d in plan['days']:
        assert f'href="#{d["day"].lower()}"' in page and f'id="{d["day"].lower()}"' in page
        for i in (i for s, m in d['meals'].items() for i in m if not (s == 'dinner' and d['dinner_note'] == 'Same as lunch')):
            assert planner.e(RECIPES[i]['name']) in page
            for note in planner.fits(RECIPES[i], plan['profile'])[1]:
                assert f'<li>{planner.e(note)}</li>' in page   # safety notes are in plain sight


def test_page_copes_with_an_empty_week():
    plan = planner.suggest(RECIPES, {'avoid_foods': ['a'], 'adults': 1}, 1)
    assert 'Nothing planned' in planner.render(plan, RECIPES) and '–' in planner.summary_table(plan, RECIPES)
