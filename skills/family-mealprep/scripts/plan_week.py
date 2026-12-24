#!/usr/bin/env python3
"""Family meal prep: pick a balanced week from data/recipes.json and render it as an HTML page.

Commands
  suggest    PROFILE.json --out PLAN.json [--seed N]      pick a balanced week for the family
  check      PLAN.json                                    print each day's nutrients, calories and gaps
  candidates PROFILE.json --slot lunch|breakfast|snack|drink|dinner|side|base
             [--need iron,calcium] [--query text] [--limit 15]   list recipes that fit, for swaps
  summary    PLAN.json                                    the week at a glance, as a short table for the chat
  render     PLAN.json --out WEEK.html                    build the week page with grocery list and batch plan
  add-recipe    RECIPE.json [--replace]                 add one of the family's own recipes (see references/adding-recipes.md)
  tag           RECIPE_ID "kid favourite" [--remove]    put a tag of the family's own on any recipe
  remove-recipe RECIPE_ID                               take out a recipe the family added
  add-image     RECIPE_ID PICTURE                       give any recipe a small picture (WebP, JPEG or PNG, up to 100 KB)
  remove-image  RECIPE_ID                               take out a picture the family added
  my-recipes                                            list the family's own recipes and tags
Own recipes and tags are kept in ~/family-mealprep/my-recipes.json, outside this folder, so updates never touch them.
Every command takes --recipes FILE to use another file.
A plan is plain JSON: edit a day's recipe ids (from `candidates`) and run `check` and `render` again.
"""
import argparse, base64, html, json, os, random, re, sys
from collections import defaultdict, OrderedDict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / 'data' / 'recipes.json'
NUTS = ['protein', 'fiber', 'iron', 'calcium', 'omega-3']
DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
SLOTS = ['drink', 'breakfast', 'lunch', 'snack', 'dinner']
THEMES = ['paneer', 'rajma', 'chana', 'chole', 'chickpea', 'moong', 'toor', 'masoor', 'urad', 'egg', 'chicken', 'fish', 'mutton', 'ragi', 'oats', 'potato', 'aloo', 'tofu', 'soya', 'besan', 'poha', 'rava', 'millet', 'curd']
OWN_BOOST = 10   # enough for a family's own dish to show up in the week even when others have more nutrients
SEED_ADD_ON = 'Seeds on the plate: 1 tbsp hemp hearts, or 1 tsp ground flax or soaked chia, on breakfast or in curd (covers omega-3)'

OWN_FILE = Path.home() / 'family-mealprep' / 'my-recipes.json'

def load(own=None):
    """The bundled recipes, plus the family's own recipes and tags when given their file."""
    R = {r['id']: r for r in json.load(open(DATA, encoding='utf-8'))['recipes']}
    add_pictures(R, IMAGES)
    return with_own(R, own) if own else R

# ---------- pictures ----------
IMAGES = DATA.parent.parent / 'images'   # bundled pictures, named <recipe id>.webp, .jpg or .png
IMAGE_MAX = 100_000

def image_type(data):
    """What the file really is, whatever its name says."""
    if data[:8] == b'\x89PNG\r\n\x1a\n': return 'png'
    if data[:3] == b'\xff\xd8\xff': return 'jpeg'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP': return 'webp'
    return None

def add_pictures(R, folder):
    for f in sorted(folder.glob('*')) if folder.is_dir() else []:
        if f.stem in R and f.suffix.lower() in ('.webp', '.jpg', '.jpeg', '.png'):
            R[f.stem] = {**R[f.stem], 'image': str(f)}

def picture(r):
    """The recipe's picture as a data link, so the week page works as one file. None if there isn't a usable one."""
    try:
        data = Path(r['image']).read_bytes() if r.get('image') else b''
    except OSError:
        return None
    kind = image_type(data)
    return f'data:image/{kind};base64,{base64.b64encode(data).decode()}' if kind and len(data) <= IMAGE_MAX else None

def drop_own_image(path, rid):
    found = [f for f in (Path(path).parent / 'images').glob('*') if f.stem == rid]
    for f in found: f.unlink()
    return bool(found)

def set_own_image(path, rid, source):
    """Copy a picture next to the family's recipes file and use it for a recipe, bundled or own."""
    if rid not in load(path): raise ValueError(f'Unknown recipe id: {rid}')
    source = Path(source).expanduser()
    if not source.is_file(): raise ValueError(f'No picture at {source}')
    if source.stat().st_size > IMAGE_MAX: raise ValueError('That picture is over 100 KB. Make it smaller first; about 240 by 240 pixels is plenty.')
    data = source.read_bytes(); kind = image_type(data)
    if not kind: raise ValueError('The picture must be a WebP, JPEG or PNG file')
    folder = Path(path).parent / 'images'; folder.mkdir(parents=True, exist_ok=True)
    drop_own_image(path, rid)
    out = folder / f'{rid}.{kind}'; out.write_bytes(data)
    return out

def low(r):
    return ' '.join([r['name'], r.get('section', ''), r.get('ingredients', ''), r.get('good_for', '')] + r.get('own_tags', [])).lower()

# ---------- the family's own recipes and tags ----------
# kind -> section, so own recipes land in the same groups the planner already uses
KINDS = {
    'drink': {'drink': 'Morning drinks with breakfast'},
    'breakfast': {'breakfast': 'Family breakfasts'},
    'snack': {'quick': 'Quick daily snacks', 'batch': 'Weekend batch snacks'},
    'lunch': {'main': 'Dals and legume curries', 'base': 'Rotis and breads', 'side': 'Raitas, pachadis, salads and chutneys',
              'dry vegetable': 'Dry sabzis', 'one dish': 'Family one-dish meals'}}
DINNERS = {'same': 'same', 'light': 'light', 'breakfast': 'breakfast_for_dinner', 'no': None}
CONTAINS = ['gluten', 'dairy', 'peanut', 'tree nuts', 'egg', 'fish', 'shellfish', 'soy', 'sesame']
COLORS = ['red', 'orange', 'yellow', 'green', 'purple', 'white', 'brown']
# Words that give an allergen away. Better to flag a dish that is fine than to miss one that isn't.
FOUND_BY = {
    'gluten': 'wheat, atta, maida, rava, rawa, sooji, suji, semolina, dalia, bulgur, barley, rye, oats?, oatmeal, couscous, seitan, breads?, breadcrumbs, pav, buns?, naan, chapatis?, chapathi, phulkas?, rotis?, parathas?, puris?, pooris?, kulcha, noodles?, maggi, pasta, macaroni, spaghetti, penne, vermicelli, semiya, seviyan, tortillas?, pita, pizza, toasts?, theplas?, farsan, sev, biscuits?, cookies?, rusks?, crackers?, cake, soy sauce, soya sauce, all[- ]purpose flour, plain flour, white flour, self[- ]raising flour, malt',
    'dairy': 'milk, curd, yogh?urt, dahi, paneer, chee?se, butter, ghee, cream, buttermilk, chaas, lassi, raita, khoya, khoa, mawa, malai, rabri, whey, casein, custard, feta, mozzarella, parmesan, cheddar, ricotta',
    'peanut': 'peanuts?, groundnuts?, moongphali, mungfali',
    'tree nuts': 'nuts?, cashews?, cashewnuts?, kaju, almonds?, badam, walnuts?, akhrot, pistachios?, pista, hazelnuts?, pecans?, macadamias?, nutella, marzipan',
    'egg': 'eggs?, anda, omelettes?, omelets?, mayonnaise, mayo, meringue',
    'fish': 'fish, salmon, tuna, sardines?, anchov(?:y|ies), mackerel, cod, tilapia, pomfret, rohu, hilsa, surmai, basa, trout, worcestershire, curry paste',
    'shellfish': 'prawns?, shrimps?, crabs?, lobsters?, clams?, mussels?, oysters?, squid, scallops?, curry paste',
    'soy': 'soy, soya, soybeans?, tofu, edamame, miso, tempeh',
    'sesame': 'sesame, til, tahini, gingelly, nuvvulu, ellu, podi'}
MEAT = 'chicken, mutton, lamb, beef, pork, meat, keema, kheema, turkey, ham, bacon, sausages?, pepperoni, salami, duck, gelatine?'
SWEET = 'sugar, jaggery, gud, gur, honey, syrup, molasses, condensed milk, chocolate, nutella'
# taken out before looking for the words above: "coconut milk" is not dairy, "makki atta" is not wheat
GRAIN_FREE = r'(?:rice|idli|millet|makki|makai|maize|corn|jowar|bajra|bajre|ragi|foxtail|besan|kuttu|singhara|quinoa|sorghum)(?: ki| ka| di)?'
NOT_THESE = {
    'gluten': GRAIN_FREE + r' (?:atta|rava|rawa|sooji|suji|semolina|noodles?|vermicelli|semiya|rotis?|tortillas?|bread)|gluten[- ]free (?:[a-z]+ )?[a-z]+',
    'dairy': r'(?:coconut|almond|soya?|oat|cashew|rice|peanut|nut|plant|vegan|cocoa|dairy[- ]free|non[- ]dairy) (?:based )?(?:milk|curd|yogh?urt|butter|cream|cheese)',
    'meat': r'(?:soya?|veg|vegetable|vegetarian|vegan|paneer|mushroom|tofu) (?:keema|kheema|meat|sausages?)|(?:mango|coconut|jackfruit) meat'}

def finds(words, text, kind=None):
    text = re.sub(r'\b[a-z]+[- ]free\b(?! [a-z]+)' if kind in ('gluten', 'dairy') else r'\b(?:sugar|egg|nut|meat|soy)[- ]free\b', ' ', text)
    if kind in NOT_THESE: text = re.sub(r'\b(?:' + NOT_THESE[kind] + r')\b', ' ', text)
    return re.findall(r'\b(?:' + '|'.join(w.strip() for w in words.split(',')) + r')\b', text)

OWN_FIELDS = {'name', 'meal', 'kind', 'ingredients', 'steps', 'time', 'keeps', 'ages', 'good_for', 'serves', 'kcal', 'diet', 'contains',
              'nutrients', 'colors', 'added_sugar', 'fried', 'dinner', 'tags'}

def clean_tag(t):
    t = ' '.join(str(t).lower().split())
    if not t or len(t) > 40: raise ValueError('A tag needs 1 to 40 characters')
    return t

def own_recipe(x):
    """Check one of the family's own recipes and turn it into the same shape as the bundled ones.
    Returns (recipe, notes); notes say what was added because the ingredients or steps showed it."""
    if not isinstance(x, dict): raise ValueError('A recipe must be a JSON object')
    who = str(x.get('name') or 'This recipe')
    def bad(msg): raise ValueError(f'{who}: {msg}')
    extra = set(x) - OWN_FIELDS
    if extra: bad('unknown fields: ' + ', '.join(sorted(extra)))
    for f in ('name', 'ingredients', 'steps'):
        if not isinstance(x.get(f), str) or not x[f].strip(): bad(f'needs {f}')
    for f, most in (('name', 100), ('ingredients', 3000), ('steps', 6000), ('time', 300), ('keeps', 300), ('ages', 300), ('good_for', 300)):
        if not isinstance(x.get(f, ''), str) or len(x.get(f, '')) > most: bad(f'{f} must be text of at most {most} characters')
    def one_of(f, choices, default=None):
        v = x.get(f, default)
        if v not in list(choices): bad(f"{f} must be one of: {', '.join(choices)}")
        return v
    def some_of(f, choices):
        v = x.get(f, [])
        if not isinstance(v, list) or [i for i in v if i not in choices]: bad(f"{f} must be a list from: {', '.join(choices)}")
        return v
    meal = one_of('meal', KINDS)
    kind = one_of('kind', KINDS[meal], next(iter(KINDS[meal])) if len(KINDS[meal]) == 1 else None)
    diet = one_of('diet', ['veg', 'egg', 'non-veg'])
    if 'contains' not in x: bad('needs contains: the allergens in it, or [] for none')
    contains = set(some_of('contains', CONTAINS))
    nutrients = some_of('nutrients', NUTS); colors = some_of('colors', COLORS)
    kcal, serves = x.get('kcal'), x.get('serves')
    if type(kcal) not in (int, float) or not 0 <= kcal <= 2000: bad('needs kcal for one adult serving, 0 to 2000')
    if type(serves) not in (int, float) or not 0 < serves <= 50: bad('needs serves, 1 to 50')
    if not isinstance(x.get('fried', False), bool): bad('fried must be true or false')
    if not isinstance(x.get('tags', []), list): bad('tags must be a list')
    sugar = one_of('added_sugar', ['none', 'some', 'high'], 'none')
    dinner = one_of('dinner', DINNERS, 'same' if kind in ('main', 'one dish') else 'no')

    notes = []; text = ' '.join([x['name'], x['ingredients'], x['steps']]).lower()
    for a, words in FOUND_BY.items():
        hit = finds(words, text, a)
        if hit and a not in contains:
            contains.add(a); notes.append(f'marked as containing {a}, because it mentions {hit[0]}')
    meat = finds(MEAT, text, 'meat')
    if (meat or contains & {'fish', 'shellfish'}) and diet != 'non-veg':
        bad(f"diet says {diet}, but it has {(meat or sorted(contains & {'fish', 'shellfish'}))[0]}. Make it non-veg or fix the ingredients")
    if 'egg' in contains and diet == 'veg':
        diet = 'egg'; notes.append('diet set to egg, because it has egg')
    sweet = finds(SWEET, text)
    if sweet and sugar == 'none':
        sugar = 'some'; notes.append(f'marked as having added sugar, because it mentions {sweet[0]}')
    fried = x.get('fried', False)
    if not fried and re.search(r'deep[- ]?fr(?:y|ied)', text):
        fried = True; notes.append('marked as deep fried')
    if x.get('ages') and not AGE_LINE.match(x['ages']):
        notes.append('the planner could not read the ages; start it with "all" or an age such as 3+')
    nuts = contains & {'peanut', 'tree nuts'}
    vegan = diet == 'veg' and 'dairy' not in contains and 'honey' not in sweet
    slug = re.sub(r'[^a-z0-9]+', '-', x['name'].lower()).strip('-')
    if not slug: slug = 'recipe-' + format(sum(ord(c) * 31 ** n for n, c in enumerate(x['name'])) % 16 ** 8, '08x')   # names in other scripts
    return {'id': f'my-{meal}-{slug}', 'name': x['name'].strip(), 'meal': meal, 'section': KINDS[meal][kind],
            'good_for': x.get('good_for', ''), 'ages': x.get('ages', ''), 'ingredients': x['ingredients'], 'steps': x['steps'],
            'time': x.get('time', ''), 'keeps': x.get('keeps', ''), 'serves': serves, 'dinner_ok': DINNERS[dinner], 'image': None,
            'own': True, 'own_tags': sorted({clean_tag(t) for t in x.get('tags', [])}),
            'tags': {'kcal': int(kcal), 'kcal_text': f'about {int(kcal)} kcal', 'diet': diet.capitalize(), 'vegan': 'yes' if vegan else 'no',
                     'dairy': 'yes' if 'dairy' in contains else 'no', 'sugar': sugar, 'no_added_sugar': 'yes' if sugar == 'none' else 'no',
                     'nut_free': 'no' if nuts else 'yes', 'allergens': ', '.join(a for a in CONTAINS if a in contains) or 'none',
                     'cooking': 'deep fried' if fried else '', 'colors': ', '.join(colors), 'colors_list': list(colors),
                     'nutrients': list(nutrients)}}, notes

def read_own(path):
    """The family's file as saved: {'version': 1, 'recipes': [...], 'tags': {recipe id: [tags]}}"""
    path = Path(path)
    if not path.exists(): return {'version': 1, 'recipes': [], 'tags': {}}
    try:
        own = json.loads(path.read_text(encoding='utf-8'))
        good = isinstance(own['recipes'], list) and isinstance(own.get('tags', {}), dict) and all(isinstance(v, list) for v in own.get('tags', {}).values())
    except (ValueError, KeyError, TypeError):
        good = False
    if not good: raise ValueError(f'{path} is not a recipes file I can read. Fix or move it; nothing was changed.')
    own.setdefault('tags', {})
    return own

def write_own(path, own):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(own, indent=1, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, path)   # so a crash halfway never loses the family's recipes

def with_own(R, path):
    own = read_own(path); R = dict(R)
    for x in own['recipes']:
        r = own_recipe(x)[0]; R[r['id']] = r
    for i, tags in own['tags'].items():
        if i in R: R[i] = {**R[i], 'own_tags': sorted(set(R[i].get('own_tags', [])) | {clean_tag(t) for t in tags})}
    add_pictures(R, Path(path).parent / 'images')
    return R

def add_own(path, x, replace=False):
    r, notes = own_recipe(x); own = read_own(path)
    rest = [y for y in own['recipes'] if own_recipe(y)[0]['id'] != r['id']]
    if len(rest) < len(own['recipes']) and not replace:
        raise ValueError(f"{r['name']} is already in your recipes. Replace it, or use another name.")
    own['recipes'] = rest + [x]; write_own(path, own)
    return r, notes

def remove_own(path, rid):
    own = read_own(path); rest = [y for y in own['recipes'] if own_recipe(y)[0]['id'] != rid]
    if len(rest) == len(own['recipes']): raise ValueError(f'{rid} is not one of your own recipes. To hide a bundled dish, add it to skip_dishes.')
    own['recipes'] = rest; own['tags'].pop(rid, None); write_own(path, own)
    drop_own_image(path, rid)

def tag_own(path, rid, tag, remove=False):
    """Link a tag to any recipe, bundled or own, or unlink it. Returns the recipe's tags."""
    tag = clean_tag(tag)
    if rid not in load(path): raise ValueError(f'Unknown recipe id: {rid}')
    own = read_own(path)
    links = {clean_tag(t) for t in own['tags'].get(rid, [])}
    links = links - {tag} if remove else links | {tag}
    if remove:   # it may have come with the recipe itself
        for y in own['recipes']:
            if own_recipe(y)[0]['id'] == rid: y['tags'] = [t for t in y.get('tags', []) if clean_tag(t) != tag]
    if links: own['tags'][rid] = sorted(links)
    else: own['tags'].pop(rid, None)
    write_own(path, own)
    return load(path)[rid].get('own_tags', [])

# ---------- what kind of dish a lunch recipe is ----------
def lunch_role(r):
    s = r['section']
    if r['meal'] != 'lunch':
        return None
    if s.startswith('Rotis and breads') or 'Plain rice and millet bases' in s:
        return 'base'
    if s.startswith('Raitas, pachadis, salads and chutneys'):
        return 'side'
    if s.startswith('South Indian dry vegetables') or 'Dry sabzis' in s:
        return 'veg'
    if any(s.startswith(x) for x in ('Dals and legume curries', 'Sambar, rasam', 'North and West Indian sabzis and gravies / Gravies',
                                     'Egg, chicken, mutton and fish curries')):
        return 'main'
    return 'one_dish'   # variety rice, khichdi, pulao, one-box meals, other cuisines

def is_fried(r):
    return 'deep fried' in r['tags'].get('cooking', '') or 'fried' in r['section'].lower()

# ---------- filters from the family profile ----------
ALLERGY_NAMES = {   # other ways families say an allergy the recipes are tagged for
    'nuts': 'nuts', 'nut': 'nuts', 'tree nuts': 'nuts', 'tree nut': 'nuts', 'peanut': 'nuts', 'peanuts': 'nuts', 'groundnut': 'nuts',
    'groundnuts': 'nuts', 'cashew': 'nuts', 'cashews': 'nuts', 'almond': 'nuts', 'almonds': 'nuts', 'walnut': 'nuts', 'walnuts': 'nuts',
    'pistachio': 'nuts', 'pistachios': 'nuts', 'gluten': 'gluten', 'wheat': 'gluten', 'celiac': 'gluten', 'coeliac': 'gluten',
    'dairy': 'dairy', 'milk': 'dairy', 'lactose': 'dairy', 'egg': 'egg', 'eggs': 'egg', 'soy': 'soy', 'soya': 'soy',
    'sesame': 'sesame', 'til': 'sesame', 'fish': 'fish', 'shellfish': 'shellfish', 'prawn': 'shellfish', 'prawns': 'shellfish', 'shrimp': 'shellfish'}

def allergy_set(p):
    """The family's allergies as the recipe tags name them. One the tags don't cover stays as typed."""
    names = [a.strip().lower() for a in p.get('allergies', []) if a.strip()]
    names = [re.sub(r'\s+(allergy|intolerance|intolerant|free)$', '', n) for n in names]
    return {ALLERGY_NAMES.get(n, n) for n in names}

def dairy_note(r, allergies):
    """What to change so a recipe with removable dairy has none."""
    dy = r['tags']['dairy'].lower()
    if dy == 'optional':
        return 'leave out the optional dairy (milk, curd, butter, cheese or paneer) or use the non-dairy choice'
    swap = r.get('dairy_free_swap') or 'use oil instead of ghee or butter'
    if ('sesame' in allergies and 'sesame' in swap) or ('nuts' in allergies and ('groundnut' in swap or 'peanut' in swap)):
        swap = 'use sunflower oil instead of ghee or butter.'
    leave_out = [w for w in ('curd', 'milk', 'saffron milk') if re.search(r'\bno ' + w + r'\b', dy)]
    if leave_out and 'leave out' not in swap:
        swap = swap.rstrip('.') + ', and leave out the ' + ' and the '.join(leave_out) + '.'
    return swap

def fits(r, p):
    """Return (ok, notes). notes list the swaps the family must use for this recipe."""
    t = r['tags']; notes = []
    diet = (p.get('diet') or 'veg').strip().lower()
    if diet.startswith('non'): diet = 'non-veg'
    elif diet not in ('egg', 'eggetarian', 'vegan'): diet = 'veg'   # an unknown diet gets the safest answer, never meat
    allergies = allergy_set(p); text = low(r)
    d = (t.get('diet') or '').lower()
    if diet == 'veg' and not d.startswith('veg'):
        return False, []
    if diet in ('egg', 'eggetarian') and d.startswith('non-veg'):
        return False, []
    if diet == 'vegan':
        v = (t.get('vegan') or '').lower()
        if not v.startswith('yes'):
            return False, []
        if v != 'yes':
            notes.append('Vegan: ' + v)
    if p.get('no_dairy') or 'dairy' in allergies:
        dy = (t.get('dairy') or '').lower()
        if dy.startswith('yes') and 'dairy-free' not in dy:   # "the oil swap removes only the ghee" still has dairy
            return False, []
        if dy != 'no':
            notes.append('Dairy-free: ' + dairy_note(r, allergies))
    sugar_rule_kids = p.get('kids_no_added_sugar') and p.get('kids')
    nas = (t.get('no_added_sugar') or '').lower()
    if p.get('no_added_sugar') or sugar_rule_kids:
        if not nas.startswith('yes'):
            return False, []
        if nas != 'yes':
            notes.append('No added sugar: ' + nas)
    if (t.get('sugar') or '').startswith('high') and not p.get('allow_sweets'):
        return False, []
    al = (t.get('allergens') or '').lower()
    for a in sorted(allergies):
        if a == 'nuts':
            nf = (t.get('nut_free') or '').lower()
            if not nf.startswith('yes'):
                return False, []
            if nf != 'yes':
                notes.append('Nut-free: ' + nf)
        elif a in ('gluten', 'sesame', 'soy', 'egg', 'shellfish', 'fish'):
            if a in al or (a == 'egg' and d.startswith('egg')):
                return False, []
        elif a != 'dairy' and a in text:   # not a tagged allergen (mustard, say): go by the listed ingredients
            return False, []
    for f in p.get('avoid_foods', []):
        if f.lower() in text:
            return False, []
    # a skipped dish is skipped wherever it shows up: as the dish itself, or inside another
    # dish (Upma pesarattu is pesarattu wrapped around rava upma)
    name_ing = (r['name'] + ' ' + (r.get('ingredients') or '')).lower()
    for s in p.get('skip_dishes', []):
        if s.strip() and (s.strip().lower() in r['name'].lower() or re.search(r'\b' + re.escape(s.lower().strip()) + r'\b', name_ing)):
            return False, []
    if is_fried(r) and not p.get('fried_this_week'):
        return False, []
    ok, age_note = fits_youngest(r, p)
    if not ok:
        return False, []
    if age_note:
        notes.append(age_note)
    return True, notes

# ---------- ages: every shared dish must suit the youngest child ----------
ADAPT = re.compile(r'(under \d+\s*:|younger|little ones|toddlers?:|mild (version|batch)|give plain|plain version|'
                   r'leave [^.;]* (off|out)|without the|can have)', re.I)
# how to serve it safely to a small child, even when the line doesn't say "under 4" ("with peanuts ground or left out")
PREPARE = re.compile(r'peanut|cashew|\bnuts\b|\bwhole\b|\bbones?\b|mashed|halved|grated|ground|crushed|toddlers|little ones|small kids', re.I)
AGE_LINE = re.compile(r'\s*(all\b|(from )?(about )?\d+\s*(years?|yrs?|months?)?\s*\+)', re.I)
def min_age(r):
    """Youngest age in years the recipe's `ages` line allows as made (0 when it gives none)."""
    a = r.get('ages') or ''
    m = re.search(r'(\d+)\s*(?:years?|yrs?)?\s*\+', a)
    if m and not re.match(r'\s*(months?)', a[m.end(1):]):
        return int(m.group(1))
    return 0

def fits_youngest(r, p):
    """(ok, note). A dish whose minimum age is above the youngest child is left out, unless its ages line
    says how to make it for younger kids. That advice, and any "under 4" advice, goes on the card as a note.
    Babies under 1 eat separately from the family pot, so they don't decide what everyone else can have."""
    ages = [k['age'] for k in p.get('kids', []) if isinstance(k.get('age'), (int, float)) and k['age'] >= 1]
    if not ages:
        return True, ''
    young = min(ages)
    a = r.get('ages') or ''
    if r.get('own') and young < 4 and not AGE_LINE.match(a):   # nobody has said it suits a small child
        return True, f'For your {young:g}-year-old: this recipe has no age advice' + (f' we can read ("{a}")' if a else '') + '. Check it for whole nuts, hard or round pieces and chili'
    note = f'For your {young:g}-year-old: {a}'
    if min_age(r) <= young:
        needed = any(young < int(n) for n in re.findall(r'\bunder (\d+)', a, re.I)) or (young < 4 and PREPARE.search(a))
        return True, note if needed else ''
    if ADAPT.search(a) and not re.search(r'\bskip (it|them|for|this)\b|too (firm|hard)', a, re.I):
        return True, note
    return False, ''

def like_bonus(r, p):
    text = low(r)
    return sum(1 for l in p.get('likes', []) if l.lower() in text)

# ---------- picking ----------
class Picker:
    def __init__(self, recipes, profile, seed):
        self.R = recipes; self.p = profile; self.rng = random.Random(seed)
        self.used = defaultdict(int)
        self.theme_week = defaultdict(int); self.theme_day = defaultdict(int)
        self.ok = {i: fits(r, profile) for i, r in recipes.items()}
    def themes(self, r):
        t = (r['name'] + ' ' + (r.get('ingredients') or '')[:120]).lower()
        return {w for w in THEMES if re.search(r'\b' + w, t)}
    def new_day(self):
        self.theme_day = defaultdict(int)
    def pool(self, pred):
        return [r for i, r in self.R.items() if self.ok[i][0] and pred(r)]
    def score(self, r, missing, colors):
        n = set(r['tags']['nutrients'])
        s = 3 * len(n & missing) + len(n) + min(like_bonus(r, self.p), 1)
        s += 0.5 * len(set(r['tags']['colors_list']) - colors)
        s -= (1 if r['meal'] == 'drink' else 5) * self.used[r['id']]
        for w in self.themes(r):
            s -= 1.5 * self.theme_week[w] + 3 * self.theme_day[w]
        if r['id'] in self.p.get('pantry_ids', []): s += 1
        if r.get('own') and not self.used[r['id']]: s += OWN_BOOST
        return s + self.rng.random()
    def best(self, cands, missing, colors):
        if not cands: return None
        r = max(cands, key=lambda r: self.score(r, missing, colors))
        self.used[r['id']] += 1
        for w in self.themes(r):
            self.theme_week[w] += 1; self.theme_day[w] += 1
        return r

def keeps_days(r):
    k = (r.get('keeps') or '').lower()
    if 'freez' in k or re.search(r'\b(2|3|4|5) (to \d+ )?days', k) or 'week' in k:
        return 2
    return 0

def suggest(recipes, p, seed):
    pk = Picker(recipes, p, seed)
    cook = [c.capitalize() for c in p.get('cooking_days', ['Sunday', 'Wednesday'])]
    start = p.get('start_day', 'Monday').capitalize()
    order = DAYS[DAYS.index(start):] + DAYS[:DAYS.index(start)]
    pantry = [x.lower() for x in p.get('pantry', [])]
    p['pantry_ids'] = [i for i, r in recipes.items() if pantry and any(x in (r.get('ingredients') or '').lower() for x in pantry)]
    # dinner_style: 'same' (lunch again, cook once a day), 'light' (fresh light dinner),
    # 'breakfast' (breakfast-style dinner like dosa or upma) or 'mix' (default)
    style = p.get('dinner_style') or ('same' if p.get('dinner_same_as_lunch') else 'mix')
    p['dinner_style'] = style
    same_mode = style == 'same'
    days = []; carry_main = None; carry_left = 0; batch_snack = None
    for idx, day in enumerate(order):
        is_cook = day in cook
        pk.new_day()
        missing = set(NUTS); colors = set(); items = OrderedDict()
        def take(slot, r):
            if r is None: return
            items.setdefault(slot, []).append(r['id'])
            missing.difference_update(r['tags']['nutrients']); colors.update(r['tags']['colors_list'])
        # lunch: leftover main from a cooking day, or a new main or one-dish meal
        if carry_main and carry_left > 0 and not is_cook:
            main = recipes[carry_main]; carry_left -= 1; leftover = True
        else:
            leftover = False
            mains = pk.pool(lambda r: lunch_role(r) in ('main', 'one_dish'))
            if is_cook:
                pref = [r for r in mains if r.get('dinner_ok') == 'same' and keeps_days(r)]
                mains = pref or mains
            main = pk.best(mains, missing, colors)
            if is_cook and main and keeps_days(main): carry_main, carry_left = main['id'], 1
        take('lunch', main)
        if main and lunch_role(main) == 'main':
            take('lunch', pk.best(pk.pool(lambda r: lunch_role(r) == 'base'), missing, colors))
            take('lunch', pk.best(pk.pool(lambda r: lunch_role(r) in ('veg', 'side')), missing, colors))
        elif main:
            take('lunch', pk.best(pk.pool(lambda r: lunch_role(r) in ('side', 'veg')), missing, colors))
        # breakfast
        take('breakfast', pk.best(pk.pool(lambda r: r['meal'] == 'breakfast' and 'The batters' not in r['section']), missing, colors))
        # dinner: same as lunch on cooking days, else a light lunch dish or breakfast-for-dinner
        if main and (same_mode or (style == 'mix' and is_cook and main.get('dinner_ok') == 'same')):
            items['dinner'] = list(items['lunch']); dinner_note = 'Same as lunch'
        else:
            light = lambda r: r.get('dinner_ok') == 'light' and lunch_role(r) in ('main', 'one_dish')
            bfd = lambda r: r.get('dinner_ok') == 'breakfast_for_dinner'
            want = {'light': light, 'breakfast': bfd}.get(style, lambda r: light(r) or bfd(r))
            dl = pk.pool(want) or pk.pool(lambda r: light(r) or bfd(r))
            dl = [r for r in dl if r['id'] not in items.get('lunch', []) + items.get('breakfast', [])]
            dm = pk.best(dl, missing, colors); take('dinner', dm)
            if dm and lunch_role(dm) == 'main':
                take('dinner', pk.best(pk.pool(lambda r: lunch_role(r) == 'base'), missing, colors))
            dinner_note = 'Breakfast for dinner' if dm and dm.get('dinner_ok') == 'breakfast_for_dinner' else 'Light dinner'
        # snack: the batch snack made on the last cooking day, or a quick one that fills a gap
        if is_cook or batch_snack is None:
            batch_snack = pk.best(pk.pool(lambda r: r['meal'] == 'snack' and r['section'] in ('Weekend batch snacks', 'Twice-a-week prep')), missing, colors)
            take('snack', batch_snack)
        elif idx % 2 == 0 and batch_snack:
            take('snack', batch_snack); pk.used[batch_snack['id']] += 1
        else:
            take('snack', pk.best(pk.pool(lambda r: r['meal'] == 'snack' and r['section'] == 'Quick daily snacks'), missing, colors))
        # morning drink last, so it can fill omega-3 or another gap
        take('drink', pk.best(pk.pool(lambda r: r['meal'] == 'drink'), missing, colors))
        add_ons = [SEED_ADD_ON] if 'omega-3' in missing else []
        days.append({'day': day, 'cook_day': is_cook, 'lunch_is_leftover': leftover, 'dinner_note': dinner_note,
                     'meals': {s: items.get(s, []) for s in SLOTS}, 'add_ons': add_ons})
    prof = {k: v for k, v in p.items() if k != 'pantry_ids'}
    return {'version': 1, 'profile': prof, 'days': days}

# ---------- swapping ----------
def swap(plan, R, day, slot, ids):
    """Replace one meal in the plan, keeping leftovers, same-as-lunch dinners and the seed add-on right.
    Raises ValueError if a recipe is unknown or doesn't fit the family."""
    for i in ids:
        if i not in R: raise ValueError(f'Unknown recipe id: {i}')
        if not fits(R[i], plan['profile'])[0]: raise ValueError(f"{R[i]['name']} does not fit this family's diet, allergies or foods to avoid")
    n = next((n for n, x in enumerate(plan['days']) if x['day'].lower() == day.lower()), None)
    if n is None: raise ValueError(f'Unknown day: {day}')
    d = plan['days'][n]
    d['meals'][slot] = list(ids)
    if slot == 'lunch':
        d['lunch_is_leftover'] = False
        if d.get('dinner_note') == 'Same as lunch': d['meals']['dinner'] = list(ids)
        if d['cook_day'] and n + 1 < len(plan['days']):   # its leftovers are gone, so the next lunch is cooked fresh
            plan['days'][n + 1]['lunch_is_leftover'] = False
    elif slot == 'dinner':
        d['dinner_note'] = 'Breakfast for dinner' if ids and R[ids[0]].get('dinner_ok') == 'breakfast_for_dinner' else 'Light dinner'
    d['add_ons'] = [a for a in d.get('add_ons', []) if a != SEED_ADD_ON]
    if 'omega-3' in day_summary(plan, R, d)[1]: d['add_ons'].append(SEED_ADD_ON)

# ---------- checking ----------
def day_summary(plan, R, day):
    nuts = set(); kcal = 0; seen = set()
    for s in SLOTS:
        for i in day['meals'].get(s, []):
            r = R.get(i)
            if not r: continue
            nuts.update(r['tags']['nutrients'])
            kcal += r['tags'].get('kcal') or 0
    for a in day.get('add_ons', []):
        if 'omega-3' in a: nuts.add('omega-3'); kcal += 50
    return [n for n in NUTS if n in nuts], [n for n in NUTS if n not in nuts], kcal

def check(plan, R):
    out = []
    bad = [i for d in plan['days'] for s in SLOTS for i in d['meals'].get(s, []) if i not in R]
    if bad: out.append('Unknown recipe ids: ' + ', '.join(bad))
    tgt = plan['profile'].get('daily_kcal_target')
    for d in plan['days']:
        have, miss, kcal = day_summary(plan, R, d)
        line = f"{d['day']}: covers {', '.join(have) or 'nothing'}"
        if miss: line += f" | missing {', '.join(miss)}"
        line += f" | about {kcal} kcal per adult" + (f" (target {tgt})" if tgt else '')
        out.append(line)
        if tgt and kcal < 0.85 * tgt:
            out.append(f"  low: about {tgt - kcal} kcal under target; suggest an extra roti, a bowl of rice or millet, fruit, or a bigger portion")
        for a in d.get('add_ons', []): out.append('  add-on: ' + a)
        for s in SLOTS:
            for i in d['meals'].get(s, []):
                if i in R:
                    ok, notes = fits(R[i], plan['profile'])
                    if not ok: out.append(f"  ! {R[i]['name']} ({s}) does not fit the family profile")
                    for n in notes: out.append(f"  note {R[i]['name']}: {n}")
    return '\n'.join(out)

# ---------- grocery list ----------
def _w(x): return [w.strip() for w in x.split(',') if w.strip()]
SECTIONS = OrderedDict([
    ('Vegetables and greens', _w('spinach, palak, methi leaves, fenugreek leaves, amaranth, greens, moringa, drumstick, carrot, french beans, cluster beans, beans, green peas, peas, cabbage, cauliflower, broccoli, okra, bhindi, brinjal, eggplant, bottle gourd, ash gourd, ridge gourd, bitter gourd, gourd, pumpkin, beetroot, capsicum, bell pepper, sweet potato, potato, onion, tomato, cucumber, radish, mushroom, corn, zucchini, garlic, ginger, green chili, green chilli, chili, chilli, coriander leaves, coriander, mint, curry leaves, spring onion, lemon, lime, dill, yam, colocasia, raw banana, shallot, lettuce, kale')),
    ('Fruit', _w('banana, apple, mango, papaya, guava, orange, pomegranate, berries, pear, grapes, dates, amla, avocado, raisins')),
    ('Dals, beans and grains', _w('moong dal, toor dal, urad dal, chana dal, masoor dal, dal, lentil, moong, masoor, toor, urad, kala chana, chana, chickpea, rajma, lobia, black-eyed, sprouts, sattu, besan, gram flour, basmati, brown rice, red rice, idli rice, rice flour, rice, poha, rava, semolina, oats, atta, whole wheat flour, wheat flour, dalia, broken wheat, ragi flour, ragi, jowar, bajra, foxtail millet, millet, quinoa, vermicelli, semiya, soya chunks, noodles, bread, tortilla')),
    ('Dairy, eggs, tofu, meat and fish', _w('curd, yogurt, milk, paneer, cheese, butter, buttermilk, ghee, egg, tofu, chicken, mutton, fish, prawn')),
    ('Seeds and nuts', _w('chia, sabja, hemp, flax, sesame, til, peanut, cashew, almond, walnut, pumpkin seeds, sunflower seeds, melon seeds, makhana, coconut')),
])
STAPLES = _w('salt, oil, turmeric, cumin, jeera, mustard seeds, mustard, hing, asafoetida, chili powder, chilli powder, red chili, garam masala, sambar powder, rasam powder, coriander powder, pepper, black salt, amchur, sugar, jaggery, tamarind, fenugreek seeds, methi seeds, cardamom, cinnamon, cloves, bay leaf, ajwain, kasuri methi, baking soda, baking powder, yeast, vinegar, soy sauce, chaat masala')
PERISHABLE = _w('spinach, palak, methi leaves, amaranth, greens, moringa, coriander leaves, coriander, mint, curry leaves, dill, curd, yogurt, paneer, milk, buttermilk, fish, chicken, mutton, prawn, mushroom, berries, banana, cucumber, sprouts, bread, tofu, coconut, avocado, lettuce')
DESC = r'\b(chopped|finely|grated|fresh|small|large|medium|big|ripe|thinly|sliced|diced|boiled|cooked|roasted|soaked|peeled|deseeded|cubed|crushed|mashed|plain|thick|thin|whole|split|optional|to taste|a few|few|a little|some|handful of|a handful of|pinch of|a pinch of|each|about|heaped|level|cups?|tbsp|tsp|g|kg|ml|l|inch|cloves?|pieces?|of|and|or|for|the|to serve|for garnish)\b'
QTY = re.compile(r'^\s*((?:\d+\s*)?[½¼¾⅓⅔⅛]|\d+(?:\.\d+)?)(?:\s*(?:to|-)\s*(?:\d+\s*)?[½¼¾⅓⅔⅛\d.]+)?\s*(cups?|tbsp|tsp|g|kg|ml|inch|cloves?|pieces?)?\b', re.I)
FR = {'½': .5, '¼': .25, '¾': .75, '⅓': 1/3, '⅔': 2/3, '⅛': .125}

def qnum(s):
    s = s.strip(); v = 0.0
    for ch, f in FR.items():
        if ch in s: v += f; s = s.replace(ch, '')
    s = s.strip()
    return v + (float(s) if s else 0)

def canon(item):
    t = item.lower()
    if re.search(r'\bwater\b', t) and len(t.split()) <= 4 and 'coconut' not in t:
        return None, None
    for w in ('powder', 'masala', 'seeds of'):
        pass
    for w in sorted(STAPLES, key=len, reverse=True):
        if ' ' in w and re.search(r'\b' + re.escape(w) + r'\b', t):
            return w, 'Pantry staples'
    for sec, words in SECTIONS.items():
        for w in sorted(words, key=len, reverse=True):
            if re.search(r'\b' + re.escape(w) + r'\b', t):
                return w, sec
    for w in STAPLES:
        if re.search(r'\b' + re.escape(w) + r'\b', t):
            return w, 'Pantry staples'
    return None, None

def grocery(plan, R):
    fam = plan['profile']; adults = fam.get('adults', 2)
    kid_eq = sum(0.4 if k.get('age', 8) < 5 else (0.7 if k.get('age', 8) < 13 else 1.0) for k in fam.get('kids', []))
    people = adults + kid_eq
    counts = defaultdict(int)
    for d in plan['days']:
        for s in SLOTS:
            if s == 'dinner' and d.get('dinner_note') == 'Same as lunch':
                if fam.get('dinner_style') != 'same' or d.get('lunch_is_leftover'):
                    continue    # cooked once with lunch (the 1.5x pot covers it)
                # lunch-again-for-dinner families: cook a double pot, so count dinner too
            if s == 'lunch' and d.get('lunch_is_leftover'):
                continue
            for i in d['meals'].get(s, []):
                counts[i] += 1
    items = defaultdict(lambda: {'qty': defaultdict(float), 'uses': set(), 'section': None})
    for i, n in counts.items():
        r = R.get(i)
        if not r: continue
        serves = r.get('serves') or 4
        factor = n * people / serves
        if lunch_role(r) == 'main' or r.get('dinner_ok') == 'same':
            factor *= 1.5 if keeps_days(r) else 1   # cooked for lunch, dinner and a leftover lunch
        txt = re.sub(r'\([^)]*\)', '', r.get('ingredients') or '')
        for part in re.split(r'[,;]|\band\b(?=\s+\d)', txt):
            part = part.strip(' .')
            if not part: continue
            name, sec = canon(part)
            if not name and r.get('own') and not re.search(r'\bwater\b', part.lower()):   # a food the lists don't know: still buy it
                name, sec = QTY.sub('', part).strip(' .').lower()[:60], 'Other'
            if not name: continue
            e = items[name]; e['section'] = sec; e['uses'].add(r['name'])
            m = QTY.match(part)
            if m and sec != 'Pantry staples':
                try:
                    e['qty'][(m.group(2) or 'pcs').rstrip('s').lower()] += qnum(m.group(1)) * factor
                except ValueError:
                    pass
    have = [x.lower() for x in fam.get('pantry', [])]
    out = OrderedDict((s, []) for s in list(SECTIONS) + ['Other', 'Pantry staples'])
    for name, e in sorted(items.items()):
        q = ', '.join((f"about {fmt(v)} {u}" if u != 'pc' else f"about {fmt(v)}").strip() for u, v in e['qty'].items() if v >= (1 if u == 'pc' else 0.2))
        out[e['section']].append({'name': name, 'qty': q, 'uses': sorted(e['uses']),
                                  'use_first': any(re.search(r'\b' + re.escape(w) + r'\b', name) for w in PERISHABLE),
                                  'have': any(h in name or name in h for h in have)})
    return out, people

def fmt(v):
    if v >= 10: return str(int(round(v)))
    r = round(v * 4) / 4
    w = int(r); f = r - w
    s = {0: '', .25: '¼', .5: '½', .75: '¾'}[f]
    return (str(w) if w else '') + s if (w or s) else '¼'

# ---------- batch plan ----------
def batch_plan(plan, R):
    out = []
    days = plan['days']
    cook_idx = [i for i, d in enumerate(days) if d['cook_day']] or [0]
    for n, ci in enumerate(cook_idx):
        if n + 1 < len(cook_idx):
            span = days[ci:cook_idx[n + 1]]
        else:   # the last cooking day also preps the start of the next week
            span = days[ci:] + days[:cook_idx[0]]
        prep = OrderedDict()
        for d in span:
            for s in SLOTS:
                for i in d['meals'].get(s, []):
                    r = R.get(i)
                    if not r: continue
                    if 'Batter weeks' in r['section'] or 'batter' in (r.get('ingredients') or '').lower():
                        prep.setdefault('Grind or make batter for', set()).add(r['name'])
                    if r['meal'] == 'snack' and r['section'] in ('Weekend batch snacks', 'Twice-a-week prep'):
                        prep.setdefault('Make the batch snack', set()).add(r['name'])
                    if lunch_role(r) == 'main' and keeps_days(r):
                        prep.setdefault('Cook a big pot of', set()).add(r['name'])
                    if r['meal'] == 'drink' and re.search(r'chia|sabja', r['name'].lower()):
                        prep.setdefault('Soak seeds in the fridge (keeps 2 to 3 days) for', set()).add(r['name'])
        prep.setdefault('Wash and chop', set()).add('vegetables for the next 2 to 3 days; keep greens wrapped in a towel')
        out.append({'day': days[ci]['day'], 'covers': f"{span[0]['day']} to {span[-1]['day']}", 'prep': {k: sorted(v) for k, v in prep.items()}})
    return out

# ---------- short titles and the week at a glance ----------
SLOT_NAME = {'drink': 'Morning drink', 'breakfast': 'Breakfast', 'lunch': 'Lunch', 'snack': 'Snack', 'dinner': 'Dinner'}
SLOT_SHORT = {**SLOT_NAME, 'drink': 'Drink'}
# last words that say what a dish is, kept when a name lists its ingredients: "Hemp, banana and ragi smoothie" -> "Hemp smoothie"
DISH_WORDS = set(_w('smoothie, juice, shot, box, laddu, ladoo, bars, sticks, omelette, paniyaram, batter, chilla, salad, raita, sandwich, chaat, rice, khichdi, pulao, curry, dosa, idli, cookies, crackers, bowl, kootu, cup, powder, water, chapati, upma, poha, sambar, rasam, dal, soup, roll, paratha'))
FILLER = r'\b(plain|mixed|classic|baked|instant|whole wheat|home-style|homestyle|simple|easy|vegetable|veggie|veg|[a-z]+-style|[a-z]+-stuffed|stovetop|warm|roasted|steamed|eggless|half)\b\s*'

def short(name):
    """A dish name in a word or two, for the week table."""
    full = ' '.join(re.sub(r'\([^)]*\)', ' ', name).split()) or name
    s = re.split(r'\s+(?:with|from|without|for|topped|in)\s+', full, flags=re.I)[0]
    parts = re.split(r'\s*,\s*|\s+and\s+|\s+or\s+', s)
    if len(parts) > 1:
        last = s.split()[-1]
        s = parts[0] if parts[0].split()[-1].lower() == last.lower() or last.lower() not in DISH_WORDS else f'{parts[0]} {last}'
    lean = ' '.join(re.sub(FILLER, '', s, flags=re.I).split())
    if len(lean.split()) > 1: s = lean
    words = s.split()
    if len(words) > 3: words = words[-2:]
    s = ' '.join(words)
    return s[:1].upper() + s[1:]

def glance(plan, R):
    """[(day, {meal: short title})]: the main dish of every meal, nothing else."""
    out = []
    for d in plan['days']:
        row = {}
        for s in SLOTS:
            ids = [i for i in d['meals'].get(s, []) if i in R]
            row[s] = 'Lunch again' if ids and s == 'dinner' and d.get('dinner_note') == 'Same as lunch' else short(R[ids[0]]['name']) if ids else '–'
        out.append((d, row))
    return out

def summary_table(plan, R):
    """The week at a glance as a Markdown table, to show in the chat."""
    lines = ['| Day | ' + ' | '.join(SLOT_SHORT[s] for s in SLOTS) + ' |', '|' + ' --- |' * (len(SLOTS) + 1)]
    for d, row in glance(plan, R):
        lines.append(f"| **{d['day'][:3]}** | " + ' | '.join(row[s].replace('|', '/') for s in SLOTS) + ' |')
    return '\n'.join(lines)

# ---------- page ----------
def e(s): return html.escape(str(s or ''))

# Small drawings, used for the meals and for dishes that have no picture. 24 x 24, in the color of the text around them.
ICONS = {
    'drink': '<path opacity=".35" d="M5.5 5h13l-1.6 14.2a2 2 0 0 1-2 1.8H9.1a2 2 0 0 1-2-1.8z"/><path d="M6.2 11h11.6l-.9 8.2a2 2 0 0 1-2 1.8H9.1a2 2 0 0 1-2-1.8z"/><path class="l" d="M12.5 10l1.8-7.5H18"/>',
    'breakfast': '<path d="M6 14a6 6 0 0 1 12 0z"/><path class="l" d="M12 5V2.5M5.3 7.8 3.5 6M18.7 7.8 20.5 6M2.5 14h1M20.5 14h1M4 17.5h16M8 21h8"/>',
    'lunch': '<path d="M2.5 11h19a9.5 9.5 0 0 1-6 8.6V21h-7v-1.4A9.5 9.5 0 0 1 2.5 11z"/><path class="l" d="M8.5 8c-1.2-1.7 1.2-2.7 0-4.5M12.5 8c-1.2-1.7 1.2-2.7 0-4.5M16.5 8c-1.2-1.7 1.2-2.7 0-4.5"/>',
    'snack': '<path opacity=".4" d="M12 2.5a9.5 9.5 0 1 0 9.5 9.5 4 4 0 0 1-4.5-4.2A4.3 4.3 0 0 1 12 2.5z"/><circle cx="8.5" cy="9" r="1.6"/><circle cx="8" cy="15" r="1.5"/><circle cx="13" cy="12.5" r="1.6"/><circle cx="14.5" cy="17.5" r="1.4"/><circle cx="19.5" cy="4" r="1.2"/>',
    'dinner': '<path d="M20.5 14.8A9 9 0 1 1 9.7 3.2a7.5 7.5 0 0 0 10.8 11.6z"/><path opacity=".6" d="m17 3 .9 2.1L20 6l-2.1.9L17 9l-.9-2.1L14 6l2.1-.9z"/>',
    'rice': '<path opacity=".45" d="M4.5 11.5C5 7 8.5 4.5 12 4.5s7 2.5 7.5 7z"/><path d="M2.5 12h19a9.5 9.5 0 0 1-6 7.6V21h-7v-1.4a9.5 9.5 0 0 1-6-7.6z"/>',
    'roti': '<circle opacity=".35" cx="12" cy="12" r="9.5"/><circle class="l" cx="12" cy="12" r="6.8"/><circle cx="9.5" cy="10" r="1.3"/><circle cx="14.5" cy="11" r="1"/><circle cx="11.5" cy="14.8" r="1.2"/>',
    'leaf': '<path opacity=".45" d="M20.5 3.5C10 3 4 8 4 14.5c0 2 .8 3.7 2 5C16 20.5 21 14 20.5 3.5z"/><path class="l" d="M3.5 21.5C7 15 11 11.5 16 8.5"/>',
    'egg': '<path opacity=".35" d="M12 2.5c4 0 9 3.5 9 9s-3 5-4.5 7.5S11 22 7.5 20 2.5 15.5 3 11.5 7.5 2.5 12 2.5z"/><circle cx="12" cy="11.5" r="4.2"/>',
    'sandwich': '<path opacity=".45" d="M3 9.5C3 6 7 4 12 4s9 2 9 5.5z"/><path class="l" d="M3 12.5c1.5 1.5 3 1.5 4.5 0s3-1.5 4.5 0 3 1.5 4.5 0 3-1.5 4.5 0"/><path d="M3 15.5h18V18a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 18z"/>',
    'idli': '<ellipse opacity=".45" cx="12" cy="7.5" rx="6" ry="3.8"/><ellipse cx="7.5" cy="13.5" rx="5.2" ry="3.5"/><ellipse cx="17" cy="13.5" rx="4.8" ry="3.5"/><path class="l" d="M2.5 19.5h19"/>',
    'dosa': '<path opacity=".45" d="M4 18.5 15.5 4a3 3 0 0 1 4.7 3.7L8.7 22z"/><ellipse cx="6.3" cy="20" rx="2.9" ry="2.3" transform="rotate(38 6.3 20)"/><path class="l" d="m10 14.5 2.5 2M13.5 10l2.5 2"/>',
    'ball': '<circle opacity=".45" cx="12" cy="8" r="4.8"/><circle cx="7" cy="16" r="4.8"/><circle cx="17" cy="16" r="4.8"/>',
    'fruit': '<path d="M12 7.5c3-2 8.5-.8 8.5 5S16 22 12 20.5C8 22 3.5 18.3 3.5 12.5s5.5-7 8.5-5z"/><path opacity=".5" d="M12.5 6c0-2.5 1.5-4 4.5-4 0 2.5-1.5 4-4.5 4z"/>',
    'pot': '<path d="M4 10h16v7.5a3.5 3.5 0 0 1-3.5 3.5h-9A3.5 3.5 0 0 1 4 17.5z"/><path class="l" d="M2 12.5h2M20 12.5h2M4 7h16M12 7V4.5"/>',
}
DISH_ICONS = [   # first match in the dish name wins
    ('sandwich', r'sandwich|toast|burger|pav\b'), ('egg', r'\begg|omelette|anda\b'), ('idli', r'idli|paniyaram|paddu|dhokla|vada\b|kozhukattai|muthia'),
    ('dosa', r'dosa|chilla|adai|pesarattu|uttapam|pancake|omelet|roll\b|appam'), ('ball', r'laddu|ladoo|laddoo|\bball|bites|urundai|kabab|cutlet|pakora|manchurian|bonda'),
    ('fruit', r'fruit|apple|banana|mango|papaya|guava'), ('roti', r'roti|rotti|chapati|paratha|thepla|phulka|poori|puri\b|naan|kulcha|bhakri|thalipeeth|khakhra|luchi'),
    ('leaf', r'salad|raita|kosambari|koshimbir|poriyal|sticks|greens|sprouts|kachumber|thoran|fry\b'),
    ('rice', r'rice|pulao|khichdi|biryani|poha|upma|pongal|sadam|bath\b|quinoa|dalia|bowl')]
TILES = {'red': ('#fbd9d2', '#a12c1b'), 'orange': ('#ffdfbf', '#a34a00'), 'yellow': ('#ffecad', '#7d5700'), 'green': ('#d8efc8', '#2f6418'),
         'purple': ('#e9dbf5', '#65358c'), 'white': ('#efe9dc', '#6b5a38'), 'brown': ('#ecd9c6', '#74451d')}

def icon(name): return f'<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-{name}"/></svg>'

def tile(r, slot):
    """The dish's picture with its meal's icon on the corner, or a drawing of that kind of dish in the dish's own color."""
    pic = picture(r)
    if pic: return f'<div class="shot"><img class="tile pic" src="{pic}" alt="{e(r["name"])}"><span class="mark">{icon(slot)}</span></div>'
    colors = r['tags']['colors_list']
    bg, ink = TILES[next((c for c in colors if c not in ('white', 'brown')), colors[0] if colors else 'white')]
    kind = 'drink' if r['meal'] == 'drink' else next((k for k, words in DISH_ICONS if re.search(words, r['name'].lower())), 'snack' if r['meal'] == 'snack' else 'lunch')
    return f'<div class="tile" style="background:{bg};color:{ink}">{icon(kind)}</div>'

def key_tags(r, p):
    t = r['tags']; out = [t.get('diet', '').split(' (')[0]]
    if (t.get('no_added_sugar') or '').startswith('yes'): out.append('No added sugar')
    if (t.get('nut_free') or '').startswith('yes'): out.append('Nut-free')
    if (t.get('dairy') or '') == 'no': out.append('Dairy-free')
    return out

def as_list(text, tag, parts):
    parts = [x.strip() for x in parts if x.strip(' .')]
    return f'<{tag}>' + ''.join(f'<li>{e(x[:1].upper() + x[1:])}</li>' for x in parts) + f'</{tag}>' if len(parts) > 1 else f'<p>{e(text)}</p>'

def recipe(r, p):
    ing = (r.get('ingredients') or '').strip(); steps = (r.get('steps') or '').strip()
    # one ingredient a line, unless the text has parts of its own ("Luchi: ... Aloo dum: ...")
    split = [] if re.search(r':|\.\s', ing) else re.split(r'[,;]\s*(?![^(]*\))', ing.rstrip('.'))
    each_step = re.split(r'(?<=[.!?])\s+(?=[A-Z])', steps)
    facts = ''.join(f'<div><dt>{k}</dt><dd>{e(v[:1].upper() + v[1:])}</dd></div>' for k, v in (
        ('Time', r.get('time')), ('Keeps', r.get('keeps')), ('Ages', r.get('ages')), ('Lighter swap', r.get('clean_swap')), ('Good to know', ', '.join(x for x in key_tags(r, p) if x))) if v)
    return (f'<details class="how"><summary>How to make it</summary><div class="recipe"><div><h5>Ingredients</h5>{as_list(ing, "ul", split)}</div>'
            f'<div><h5>Steps</h5>{as_list(steps, "ol", each_step)}</div><dl>{facts}</dl></div></details>')

def dish(r, p, slot, leftover=False):
    notes = ''.join(f'<li>{e(x)}</li>' for x in fits(r, p)[1])
    good = ' '.join((r.get('good_for') or '').split()); good = good[:1].upper() + good[1:]
    nuts = ''.join(f'<li>{n.capitalize()}</li>' for n in NUTS if n in r['tags']['nutrients'])
    return (f'<div class="dish">{tile(r, slot)}<div class="what"><h4>{e(r["name"])}{" <span class=tag>Leftover</span>" if leftover else ""}</h4>'
            f'<p>{e(good)}</p>{f"<ul class=notes>{notes}</ul>" if notes else ""}</div>'
            f'<div class="facts"><b>{e(r["tags"].get("kcal"))} kcal</b><ul class="nuts">{nuts}</ul></div>{recipe(r, p)}</div>')

LIGHT = '--bg:#fff;--soft:#f6f4ef;--ink:#231a14;--mute:#665a50;--line:#e5dfd5;--top:#ffc93c;--topink:#2b1a08;--link:#8a3a00;--good:#23691f;--goodbg:#e2f3d9;--warn:#7a4a00;--warnbg:#fff1cf;--drink:#0b7568;--breakfast:#a85a00;--lunch:#b3331f;--snack:#7a3f9d;--dinner:#2d4f99'
DARK = '--bg:#1b1613;--soft:#28211d;--ink:#f6efe6;--mute:#c0b2a4;--line:#42382f;--top:#e0a816;--topink:#241503;--link:#ffc06b;--good:#a9de97;--goodbg:#24391f;--warn:#ffd68a;--warnbg:#3f3014;--drink:#63d1c1;--breakfast:#ffb454;--lunch:#ff9480;--snack:#d3a2f0;--dinner:#9cb8ff'
CSS = ':root{color-scheme:light;' + LIGHT + '}@media(prefers-color-scheme:dark){:root{color-scheme:dark;' + DARK + '}}:root[data-theme=light]{color-scheme:light;' + LIGHT + '}:root[data-theme=dark]{color-scheme:dark;' + DARK + '}' + '''
*{box-sizing:border-box;min-width:0}html{scroll-padding-top:12px}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 ui-rounded,"SF Pro Rounded","Nunito",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:1140px;margin:0 auto;padding:0 20px}h1,h2,h3,h4,h5,p,ul,ol,dl,dd{margin:0;padding:0}ul{list-style:none}
.i{width:24px;height:24px;fill:currentColor;flex:none}.l{fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
header{background:var(--top);color:var(--topink);padding:26px 0 22px}h1{font-size:clamp(28px,5vw,42px);line-height:1.08;letter-spacing:-.02em;text-wrap:balance}
header p{margin-top:8px;font-size:17px}nav{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
nav a{color:inherit;border:1.5px solid currentColor;border-radius:99px;padding:8px 16px;text-decoration:none;font-weight:600;font-size:15px}nav a:hover{background:var(--topink);color:var(--top)}
h2{font-size:26px;line-height:1.2;letter-spacing:-.01em}section{padding:30px 0 6px}.lead{color:var(--mute);margin:4px 0 16px;max-width:70ch}
.bar{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 16px;margin-bottom:14px}
button{font:600 15px/1 inherit;font-family:inherit;color:var(--link);background:none;border:1.5px solid var(--line);border-radius:99px;padding:12px 18px;cursor:pointer}
a:focus-visible,summary:focus-visible,button:focus-visible{outline:3px solid var(--dinner);outline-offset:2px;border-radius:8px}
.drink{--c:var(--drink)}.breakfast{--c:var(--breakfast)}.lunch{--c:var(--lunch)}.snack{--c:var(--snack)}.dinner{--c:var(--dinner)}
.week{width:100%;border-collapse:collapse;table-layout:fixed;margin-top:14px}.week th,.week td{text-align:left;padding:12px 10px;border-bottom:1px solid var(--line);vertical-align:middle;overflow-wrap:break-word}
.week thead th{color:var(--c);font-size:15px;border-bottom:2px solid var(--line)}.week thead .i{display:block;width:30px;height:30px;margin-bottom:3px}.week thead td{border-bottom:2px solid var(--line)}
.week tbody th{font-size:17px}.week tbody a{color:var(--ink);text-decoration:none;display:flex;align-items:center;gap:6px}.week tbody a:hover{color:var(--link);text-decoration:underline}.week tbody a .i{width:20px;height:20px;color:var(--link)}
.week td{font-size:16px}.week td .i{display:none}.week .again{color:var(--mute)}.key{display:flex;align-items:center;gap:6px;color:var(--mute);font-size:14px;margin-top:10px}.key .i{width:18px;height:18px;color:var(--link)}
.day{border:1px solid var(--line);border-radius:16px;margin-bottom:12px;overflow:clip}.day>summary{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;padding:14px 18px;cursor:pointer;list-style:none;background:var(--soft)}
summary::-webkit-details-marker{display:none}.day>summary h3{font-size:20px;min-width:7.2em}.day>summary::after{content:"";width:9px;height:9px;border:solid var(--mute);border-width:0 2.5px 2.5px 0;transform:rotate(45deg);margin:-5px 4px 0 6px;transition:transform .15s}.day[open]>summary::after{transform:rotate(225deg);margin-top:5px}
.day .kc{margin-left:auto;color:var(--mute);font-size:15px}.tag{display:inline-block;font-size:13px;font-weight:600;line-height:1.3;border-radius:99px;padding:3px 10px;background:var(--warnbg);color:var(--warn);vertical-align:middle}.tag.good{background:var(--goodbg);color:var(--good)}
.meal{display:grid;grid-template-columns:132px 1fr;gap:4px 18px;padding:16px 18px;border-top:1px solid var(--line)}.meal>h4{color:var(--c);display:flex;flex-direction:column;gap:4px;font-size:16px}.meal>h4 .i{width:36px;height:36px}
.dish{display:grid;grid-template-columns:64px 1fr 210px;gap:2px 14px;align-items:start}.dish+.dish{margin-top:14px;padding-top:14px;border-top:1px dashed var(--line)}
.tile{width:64px;height:64px;border-radius:14px;display:grid;place-items:center}.tile .i{width:40px;height:40px}.shot{position:relative;width:64px}.pic{object-fit:cover;display:block}
.mark{position:absolute;right:-7px;bottom:-7px;width:28px;height:28px;border-radius:50%;display:grid;place-items:center;background:var(--bg);color:var(--c);box-shadow:0 1px 3px #0005}.mark .i{width:18px;height:18px}
.dish h4{font-size:18px;line-height:1.3}.dish p{color:var(--mute);font-size:15px}.notes{margin-top:6px}.notes li{background:var(--warnbg);color:var(--warn);border-radius:8px;padding:5px 10px;font-size:14px;margin-top:4px;width:fit-content}
.facts{text-align:right;font-size:15px}.nuts{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:4px;margin-top:4px}.nuts li{font-size:13px;color:var(--good);background:var(--goodbg);border-radius:99px;padding:1px 9px}
.how{grid-column:2/-1}.how>summary{display:inline-flex;align-items:center;min-height:40px;color:var(--link);font-weight:600;font-size:15px;cursor:pointer;list-style:none}.how>summary::before{content:"+";font-size:20px;width:18px}.how[open]>summary::before{content:"–"}
.recipe{display:grid;grid-template-columns:2fr 3fr;gap:16px 28px;background:var(--soft);border-radius:12px;padding:16px 18px;margin:2px 0 6px}.recipe h5{font-size:15px;margin-bottom:4px}.recipe p,.recipe li{font-size:15px;color:var(--ink)}.recipe li{margin-bottom:3px}.recipe ul{list-style:disc;padding-left:18px}.recipe ol{padding-left:20px}
.recipe dl{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:8px 28px;font-size:14px;border-top:1px solid var(--line);padding-top:12px}.recipe dl div{flex:1 1 150px}.recipe dt{font-weight:700}.recipe dd{color:var(--mute)}
.foot{padding:12px 18px;border-top:1px solid var(--line);font-size:15px;color:var(--mute)}
.groc{columns:3 260px;column-gap:32px}.groc>div{break-inside:avoid;padding-bottom:20px}.groc h3,.cook h3{font-size:18px;margin-bottom:4px}
.groc label{display:flex;align-items:center;flex-wrap:wrap;gap:2px 8px;min-height:40px;border-bottom:1px solid var(--line);cursor:pointer}.groc input{width:20px;height:20px;margin:0;accent-color:var(--good)}.groc input:checked+span{text-decoration:line-through;color:var(--mute)}.groc small{color:var(--mute);font-size:14px;margin-left:auto}
.cook{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:14px}.cook>div{background:var(--soft);border-radius:16px;padding:18px}.cook h3{display:flex;align-items:center;gap:8px}.cook h3 .i{color:var(--link)}.cook li{margin-top:10px}.cook li b{display:block;font-size:15px}.cook li span{color:var(--mute);font-size:15px}
.answers>summary{cursor:pointer;font-weight:600;color:var(--link);min-height:44px;display:flex;align-items:center}.answers dl{display:grid;grid-template-columns:auto 1fr;gap:6px 18px;font-size:15px}.answers dt{color:var(--mute)}.end{color:var(--mute);font-size:14px;padding:10px 0 40px;max-width:80ch}
@media(max-width:820px){.dish{grid-template-columns:64px 1fr}.facts{grid-column:2;text-align:left;display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center}.nuts{justify-content:flex-start;margin:0}.recipe{grid-template-columns:1fr}.meal{grid-template-columns:1fr;gap:12px}.meal>h4{flex-direction:row;align-items:center;font-size:17px}.meal>h4 .i{width:26px;height:26px}}
@media(max-width:680px){.wrap{padding:0 16px}nav{gap:6px}nav a{padding:8px 11px;font-size:14px}.week thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}.week,.week tbody{display:block}.week tr{display:grid;grid-template-columns:1fr 1fr;gap:0 10px;padding:12px 0;border-bottom:1px solid var(--line)}.week th,.week td{border:0;padding:3px 0}.week tbody th{grid-column:1/-1}.week td{display:flex;gap:7px;align-items:center;font-size:15px;line-height:1.3}.week td .i{display:block;width:21px;height:21px;color:var(--c)}
.day>summary h3{min-width:0}.meal{padding:14px}.how{grid-column:1/-1}.answers dl{grid-template-columns:1fr}.answers dd{margin-bottom:8px}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
@media print{nav,button,.how>summary{display:none}header{padding:0;background:none;color:#000}.day,.dish{break-inside:avoid}}'''

SCRIPT = '''{const days=[...document.querySelectorAll('.day')],all=document.getElementById('all');
const label=()=>{all.textContent=days.every(d=>d.open)?'Close all days':'Open all days'};
const show=()=>{const d=location.hash.length>1&&document.getElementById(location.hash.slice(1));if(d&&d.matches('.day')){d.open=true;d.scrollIntoView()}};
all.hidden=false;all.onclick=()=>{const o=!days.every(d=>d.open);days.forEach(d=>{d.open=o});label()};
days.forEach(d=>d.addEventListener('toggle',label));addEventListener('hashchange',show);
document.querySelectorAll('.week a').forEach(a=>a.addEventListener('click',()=>{const d=document.getElementById(a.hash.slice(1));if(d)d.open=true}));
addEventListener('beforeprint',()=>days.forEach(d=>{d.open=true}));show();label()}'''

DINNER_TEXT = {'same': 'Lunch again: cook once, eat twice', 'light': 'Something fresh and light', 'breakfast': 'A breakfast-style dish, like dosa or upma', 'mix': 'A mix: lunch again on cooking days, light or breakfast-style on other days'}

def join_and(xs):
    xs = [str(x) for x in xs]
    return ' and '.join([', '.join(xs[:-1]), xs[-1]] if len(xs) > 1 else xs)

END_NOTE = 'Want a change? Ask to swap any meal, for example "swap Tuesday lunch".'
ANSWERS_END = 'Saved, so you won\'t be asked again. To change one, just say so, for example "we\'re vegan now".'

def answers_box(p, who, end=None):
    """The family's answers to the first questions, folded away at the end of the page."""
    lim = [x for x, k in (('no dairy', 'no_dairy'), ('no added sugar for kids', 'kids_no_added_sugar'), ('no added sugar', 'no_added_sugar')) if p.get(k)]
    avoid = list(p.get('allergies', [])) + list(p.get('avoid_foods', [])); tgt = p.get('daily_kcal_target')
    rows = [("Who's eating", who), ('Diet', ', '.join([p.get('diet', 'veg').capitalize()] + lim)), ('Allergies and foods to avoid', ', '.join(avoid) or 'None'),
            ('Dishes to skip', ', '.join(p.get('skip_dishes', [])) or 'None'), ('What you enjoy', ', '.join(p.get('likes', [])) or 'A mix'),
            ('Cooking days', join_and(p.get('cooking_days', ['Sunday', 'Wednesday']))), ('Usual dinner', DINNER_TEXT.get(p.get('dinner_style', 'mix'), DINNER_TEXT['mix']))]
    if tgt: rows.append(('Calorie target', f'About {tgt:,} kcal per adult a day'))
    return ('<details class="answers"><summary>Your family\'s answers</summary><dl>' + ''.join(f'<dt>{e(q)}</dt><dd>{e(a)}</dd>' for q, a in rows)
            + f'</dl><p class="end">{e(end) if end else ANSWERS_END}</p></details>')

def render(plan, R, page=None):
    """The week page. page lets a host such as the web app change its edges: top (HTML put before the week),
    answers_end and end (plain text for the two closing notes that speak of chatting with Claude)."""
    page = page or {}
    p = plan['profile']; tgt = p.get('daily_kcal_target'); kids = p.get('kids', []); n = p.get('adults', 2)
    who = f"{n} adult{'s' if n != 1 else ''}" + (f" and {len(kids)} kid{'s' if len(kids) != 1 else ''} (age{'s' if len(kids) != 1 else ''} {join_and(k.get('age') for k in kids)})" if kids else '')
    family = p.get('family_name') or 'Your family'
    parts = [f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(family)} week plan</title><style>{CSS}</style></head><body>',
             '<svg width="0" height="0" style="position:absolute" aria-hidden="true">' + ''.join(f'<symbol id="i-{k}" viewBox="0 0 24 24">{v}</symbol>' for k, v in ICONS.items()) + '</svg>',
             f'<header><div class="wrap"><h1>{e(family)}: this week\'s meals</h1><p>{e(who)}. {e(p.get("diet", "veg").capitalize())}. Cook on {e(join_and(p.get("cooking_days", ["Sunday", "Wednesday"])))}.</p>',
             '<nav><a href="#week">Week</a><a href="#days">Recipes</a><a href="#groceries">Groceries</a><a href="#cooking">Cooking</a></nav></div></header><main class="wrap">' + page.get('top', ''),
             '<section id="week"><h2>The week at a glance</h2><table class="week"><thead><tr><td></td>' + ''.join(f'<th scope="col" class="{s}">{icon(s)}{SLOT_SHORT[s]}</th>' for s in SLOTS) + '</tr></thead><tbody>']
    for d, row in glance(plan, R):
        parts.append(f'<tr><th scope="row"><a href="#{e(d["day"].lower())}">{e(d["day"])}{icon("pot") if d["cook_day"] else ""}</a></th>'
                     + ''.join(f'<td class="{s}{" again" if row[s] == "Lunch again" else ""}">{icon(s)}<span>{e(row[s])}</span></td>' for s in SLOTS) + '</tr>')
    parts.append(f'</tbody></table><p class="key">{icon("pot")} Cooking day. Tap a day to see its recipes.</p></section>'
                 '<section id="days"><div class="bar"><h2>Day by day</h2><button id="all" type="button" hidden>Open all days</button></div>')
    for k, d in enumerate(plan['days']):
        have, miss, kcal = day_summary(plan, R, d)
        state = f'<span class="tag">Missing {e(join_and(miss))}</span>' if miss else '<span class="tag good">All 5 nutrients</span>'
        parts.append(f'<details class="day" id="{e(d["day"].lower())}"{" open" if k == 0 else ""}><summary><h3>{e(d["day"])}</h3>{state}{"<span class=tag>Cooking day</span>" if d["cook_day"] else ""}<span class="kc">about {kcal:,} kcal per adult</span></summary>')
        for s in SLOTS:
            ids = [i for i in d['meals'].get(s, []) if i in R]
            if s == 'dinner' and ids and d.get('dinner_note') == 'Same as lunch':
                body = f'<div class="what dish" style="display:block"><h4>Lunch again</h4><p>Cook once, eat twice: {e(join_and(short(R[i]["name"]) for i in ids))}.</p></div>'
            else:
                body = ''.join(dish(R[i], p, s, s == 'lunch' and d.get('lunch_is_leftover') and i == ids[0]) for i in ids) or '<p class="lead">Nothing planned</p>'
            parts.append(f'<div class="meal {s}"><h4>{icon(s)}{SLOT_NAME[s]}</h4><div>{body}</div></div>')
        foot = [e(a) + '.' for a in d.get('add_ons', [])]
        if tgt and kcal < 0.85 * tgt: foot.append(f'About {tgt - kcal:,} kcal under your {tgt:,} target. Add a roti, rice, millet or fruit.')
        parts.append((f'<p class="foot">{"<br>".join(foot)}</p>' if foot else '') + '</details>')
    groc, people = grocery(plan, R)
    parts.append(f'</section><section id="groceries"><h2>Groceries</h2><p class="lead">For about {fmt(people)} adult-size portions. Amounts are rough, so round up. Oil, salt, spices and other pantry staples are left off. <span class="tag">Use first</span> means it spoils fast. <span class="tag good">Have it</span> means you said it\'s at home.</p><div class="groc">')
    for sec, items in groc.items():
        if not items or sec == 'Pantry staples': continue   # oil, salt, spices: assumed already at home
        parts.append(f'<div><h3>{e(sec)}</h3>')
        for it in items:
            tags = ('<span class="tag">Use first</span>' if it['use_first'] else '') + ('<span class="tag good">Have it</span>' if it['have'] else '')
            qty = f'<small>{e(it["qty"])}</small>' if it['qty'] else ''
            parts.append(f'<label title="For: {e(", ".join(it["uses"]))}"><input type="checkbox"><span>{e(it["name"].capitalize())}</span>{tags}{qty}</label>')
        parts.append('</div>')
    parts.append('</div></section><section id="cooking"><h2>Cooking plan</h2><p class="lead">What to get done on each cooking day.</p><div class="cook">')
    for b in batch_plan(plan, R):
        parts.append(f'<div><h3>{icon("pot")}{e(b["day"])}</h3><p class="lead" style="margin:0">Covers {e(b["covers"])}</p><ul>' + ''.join(f'<li><b>{e(k)}</b><span>{e(", ".join(v))}</span></li>' for k, v in b['prep'].items()) + '</ul></div>')
    parts.append(f'</div></section><section>{answers_box(p, who, page.get("answers_end"))}<p class="end">{e(page["end"]) if page.get("end") else END_NOTE} Calories are for one adult serving: children under 5 need about a third to half, ages 5 to 12 about half to three quarters. '
                 f'Calories and nutrients are rough guides from the ingredients, not lab values.</p></section></main><script>{SCRIPT}</script></body></html>')
    return '\n'.join(parts)

# ---------- safety reminders ----------
def reminders(p):
    """The parts of references/safety.md this family needs to hear."""
    out = []
    allergies = allergy_set(p)
    ages = [k['age'] for k in p.get('kids', [])]
    if allergies:
        out.append('Allergies: recipes are filtered on their listed ingredients. Check labels on anything packaged and watch for cross-contact.')
    if 'gluten' in allergies:
        out.append('Gluten: most hing (asafoetida) sold in shops is mixed with wheat flour. Use a gluten-free one or leave it out.')
    untagged = sorted(allergies - set(ALLERGY_NAMES.values()))
    if untagged:
        out.append(f"Recipes are not tagged for {', '.join(untagged)}. Dishes that name it were left out, but check every recipe yourself.")
    if any(a < 4 for a in ages):
        out.append('Under 4: whole nuts and seeds, whole grapes, raw carrot and raw apple chunks are choking hazards. Grind nuts, cut food small and steam hard vegetables.')
        out.append('Seed drinks: from age 2 only, with chia or sabja soaked 15 to 20 minutes until fully gelled.')
    if any(a < 2 for a in ages):
        out.append('Under 2: no added sugar, and jaggery counts, so the plan leaves it out.')
    if any(a < 1 for a in ages):
        out.append('Under 1: this week is planned for the rest of the family. Check the ages line of a recipe before giving the baby any of it.')
        out.append('Under 1: no honey and no juice. Ask the pediatrician before first tastes of peanut, tree nuts, sesame or egg.')
    return out

# ---------- candidates ----------
def candidates(R, p, slot, need, query, limit, tag=''):
    """Recipes that fit the family for one part of a meal, best nutrient match first."""
    pk = Picker(R, p, 0)
    preds = {'breakfast': lambda r: r['meal'] == 'breakfast', 'snack': lambda r: r['meal'] == 'snack', 'drink': lambda r: r['meal'] == 'drink',
             'lunch': lambda r: lunch_role(r) in ('main', 'one_dish'), 'side': lambda r: lunch_role(r) in ('side', 'veg'),
             'base': lambda r: lunch_role(r) == 'base',
             'dinner': lambda r: r.get('dinner_ok') in ('light', 'same', 'breakfast_for_dinner')}
    c = pk.pool(preds[slot])
    if query: c = [r for r in c if query.lower() in low(r)]
    if tag: c = [r for r in c if clean_tag(tag) in r.get('own_tags', [])]
    need = set(need)
    c.sort(key=lambda r: (-len(need & set(r['tags']['nutrients'])), -len(r['tags']['nutrients']), r['name']))
    return c[:limit]

def print_candidates(rows):
    for r in rows:
        print(f"{r['id']}\t{r['name']}\t{', '.join(r['tags']['nutrients']) or 'none of the five'}\tabout {r['tags'].get('kcal')} kcal\t{r['section']}")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    a = sp.add_parser('suggest'); a.add_argument('profile'); a.add_argument('--out', required=True); a.add_argument('--seed', type=int, default=1)
    a = sp.add_parser('check'); a.add_argument('plan')
    a = sp.add_parser('summary'); a.add_argument('plan')
    a = sp.add_parser('render'); a.add_argument('plan'); a.add_argument('--out', required=True)
    a = sp.add_parser('candidates'); a.add_argument('profile'); a.add_argument('--slot', required=True); a.add_argument('--need', default='')
    a.add_argument('--query', default=''); a.add_argument('--limit', type=int, default=15)
    a.add_argument('--tag', default='', help='only recipes with this tag of the family\'s own')
    a = sp.add_parser('add-recipe'); a.add_argument('recipe'); a.add_argument('--replace', action='store_true')
    a = sp.add_parser('tag'); a.add_argument('id'); a.add_argument('tag'); a.add_argument('--remove', action='store_true')
    a = sp.add_parser('remove-recipe'); a.add_argument('id')
    a = sp.add_parser('add-image'); a.add_argument('id'); a.add_argument('picture')
    a = sp.add_parser('remove-image'); a.add_argument('id')
    sp.add_parser('my-recipes')
    for a in sp.choices.values(): a.add_argument('--recipes', type=Path, default=OWN_FILE, help='the family\'s own recipes file')
    args = ap.parse_args()
    try:
        run(args)
    except ValueError as err:
        sys.exit(f'error: {err}')

def run(args):
    own = args.recipes
    if args.cmd == 'add-recipe':
        r, notes = add_own(own, json.load(open(args.recipe, encoding='utf-8')), args.replace)
        print(f"added {r['name']} as {r['id']} in {own}")
        for n in notes: print('  note: ' + n)
        return
    if args.cmd == 'tag':
        print(f"{args.id} tags: {', '.join(tag_own(own, args.id, args.tag, args.remove)) or 'none'}"); return
    if args.cmd == 'remove-recipe':
        remove_own(own, args.id); print('removed', args.id); return
    if args.cmd == 'add-image':
        print('saved', set_own_image(own, args.id, args.picture)); return
    if args.cmd == 'remove-image':
        print('removed' if drop_own_image(own, args.id) else 'no picture of yours to remove'); return
    R = load(own)
    if args.cmd == 'my-recipes':
        rows = [r for r in R.values() if r.get('own') or r.get('own_tags')]
        for r in rows: print(f"{r['id']}\t{r['name']}\t{'own recipe' if r.get('own') else 'bundled'}\ttags: {', '.join(r.get('own_tags', [])) or 'none'}")
        if not rows: print('no own recipes or tags yet')
    elif args.cmd == 'suggest':
        plan = suggest(R, json.load(open(args.profile, encoding='utf-8')), args.seed)
        json.dump(plan, open(args.out, 'w', encoding='utf-8'), indent=1, ensure_ascii=False); print(check(plan, R))
    elif args.cmd == 'check':
        print(check(json.load(open(args.plan, encoding='utf-8')), R))
    elif args.cmd == 'summary':
        print(summary_table(json.load(open(args.plan, encoding='utf-8')), R))
    elif args.cmd == 'render':
        page = render(json.load(open(args.plan, encoding='utf-8')), R)
        open(args.out, 'w', encoding='utf-8').write(page); print('wrote', args.out)
    else:
        print_candidates(candidates(R, json.load(open(args.profile, encoding='utf-8')), args.slot, [x for x in args.need.split(',') if x], args.query, args.limit, args.tag))

if __name__ == '__main__':
    main()
