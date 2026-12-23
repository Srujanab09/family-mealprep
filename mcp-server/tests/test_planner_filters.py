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
