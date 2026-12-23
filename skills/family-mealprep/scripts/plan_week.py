#!/usr/bin/env python3
"""Family meal prep: pick a balanced week from data/recipes.json and render it as an HTML page.

Commands
  suggest    PROFILE.json --out PLAN.json [--seed N]      pick a balanced week for the family
  check      PLAN.json                                    print each day's nutrients, calories and gaps
  candidates PROFILE.json --slot lunch|breakfast|snack|drink|dinner|side|base
             [--need iron,calcium] [--query text] [--limit 15]   list recipes that fit, for swaps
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

# ---------- page ----------
PAL = {'red': '#e05a4f', 'orange': '#f0954a', 'yellow': '#f2c94c', 'green': '#5aa65a', 'purple': '#8e6bbf', 'white': '#e9e4da', 'brown': '#a07850'}
NUT_ABBR = {'protein': 'P', 'fiber': 'F', 'iron': 'Fe', 'calcium': 'Ca', 'omega-3': 'Ω3'}
SLOT_NAME = {'drink': 'Morning drink', 'breakfast': 'Breakfast', 'lunch': 'Lunch', 'snack': 'Snack', 'dinner': 'Dinner'}

def e(s): return html.escape(str(s or ''))

def tile(r):
    pic = picture(r)
    if pic: return f'<img class="tile pic" src="{pic}" alt="{e(r["name"])}">'
    cols = [PAL[c] for c in r['tags']['colors_list']] or ['#cfc6b8']
    if len(cols) == 1: cols = cols * 2
    initials = ''.join(w[0] for w in re.findall(r'[A-Za-z]+', r['name'])[:2]).upper()
    return f'<div class="tile" style="background:linear-gradient(135deg,{",".join(cols)})">{e(initials)}</div>'

def key_tags(r, p):
    t = r['tags']; out = [t.get('diet', '').split(' (')[0]]
    if (t.get('no_added_sugar') or '').startswith('yes'): out.append('No added sugar')
    if (t.get('nut_free') or '').startswith('yes'): out.append('Nut-free')
    if (t.get('dairy') or '') == 'no': out.append('Dairy-free')
    return out[:3]

def card(r, p, extra=''):
    t = r['tags']
    dots = ''.join(f'<span class="dot {"on" if n in t["nutrients"] else ""}" title="{n}">{NUT_ABBR[n]}</span>' for n in NUTS)
    ok, notes = fits(r, p)
    swaps = ''.join(f'<li>{e(x)}</li>' for x in notes)
    if r.get('clean_swap'): swaps += f'<li>Clean swap: {e(r["clean_swap"])}</li>'
    det = f'''<details><summary>How to make it</summary>
<p><b>Ingredients:</b> {e(r.get("ingredients"))}</p><p><b>Steps:</b> {e(r.get("steps"))}</p>
<p><b>Time:</b> {e(r.get("time"))}</p><p><b>Keeps:</b> {e(r.get("keeps"))}</p>
{f"<p><b>Ages:</b> {e(r.get('ages'))}</p>" if r.get('ages') else ''}{f"<ul class='notes'>{swaps}</ul>" if swaps else ''}</details>'''
    return f'''<div class="card">{tile(r)}<div class="body"><div class="name">{e(r["name"])}{extra}</div>
<div class="line">{e(r.get("good_for"))}</div>
<div class="meta">about {e(t.get("kcal"))} kcal · {" · ".join(e(x) for x in key_tags(r, p))}</div><div class="dots">{dots}</div>{det}</div></div>'''

CSS = '''body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#faf8f4;color:#2a2a2a}
.wrap{max-width:1180px;margin:0 auto;padding:20px}h1{margin:0 0 4px;font-size:26px}h2{margin:28px 0 10px;font-size:20px}
.sub{color:#666;margin-bottom:14px}.answers{background:#fff;border:1px solid #e6e0d6;border-radius:10px;padding:10px 14px;font-size:14px;margin-bottom:10px}.answers summary{font-weight:600;cursor:pointer}.answers ol{margin:8px 0 0;padding-left:20px}.answers li{margin:2px 0}.answers .q{color:#666}
.prof{background:#fff;border:1px solid #e6e0d6;border-radius:10px;padding:10px 14px;font-size:14px}
.day{background:#fff;border:1px solid #e6e0d6;border-radius:12px;margin:16px 0;padding:12px}
.dayhead{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:8px}.dayhead h3{margin:0;font-size:18px}
.badge{font-size:12px;background:#eef6ee;color:#2f6b2f;border-radius:999px;padding:2px 9px;margin-left:6px}
.meals{display:grid;grid-template-columns:repeat(5,1fr);gap:10px;margin-top:10px}
.slot{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#8a7f70;margin-bottom:4px}
.card{display:flex;gap:8px;border:1px solid #eee7dc;border-radius:10px;padding:8px;margin-bottom:6px;background:#fffdf9}
.tile{flex:0 0 46px;height:46px;border-radius:8px;display:flex;align-items:center;justify-content:center;font-weight:700;color:#fff;text-shadow:0 1px 2px rgba(0,0,0,.35)}
/*pic*/.body{min-width:0;flex:1}.name{font-weight:600;font-size:14px}.line{font-size:12px;color:#555;margin:2px 0}
.meta{font-size:11px;color:#777}.dots{margin:4px 0}.dot{display:inline-block;font-size:10px;min-width:18px;text-align:center;border-radius:999px;padding:1px 4px;margin-right:2px;background:#eee;color:#aaa}
.dot.on{background:#2f7d5b;color:#fff}details{font-size:12px;margin-top:4px}summary{cursor:pointer;color:#2f6b8f}details p{margin:4px 0}
.notes{margin:4px 0;padding-left:16px;color:#7a5a1f}.balance{margin-top:8px;font-size:13px;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.ok{background:#e6f4ea;color:#1e6b35;border-radius:6px;padding:2px 8px}.no{background:#fdecea;color:#a1332a;border-radius:6px;padding:2px 8px}
.kc{color:#555;margin-left:auto}.groc{columns:2;column-gap:28px}.gsec{break-inside:avoid;margin-bottom:14px}
.gsec h4{margin:6px 0}.gsec label{display:block;font-size:14px;margin:3px 0}.uf{font-size:11px;background:#fff3d6;color:#8a5a00;border-radius:4px;padding:0 5px;margin-left:4px}
.hv{font-size:11px;background:#e8f0fb;color:#2b5a9a;border-radius:4px;padding:0 5px;margin-left:4px}.uses{color:#888;font-size:12px}
.batch{background:#fff;border:1px solid #e6e0d6;border-radius:10px;padding:10px 14px;margin-bottom:10px}.small{font-size:12px;color:#777}
@media(max-width:900px){.meals{grid-template-columns:1fr 1fr}.groc{columns:1}}@media(max-width:560px){.meals{grid-template-columns:1fr}}
@media print{details{display:none}.day{break-inside:avoid}}'''

DINNER_TEXT = {'same': 'Lunch again: cook once, eat twice', 'light': 'Something fresh and light', 'breakfast': 'A breakfast-style dish, like dosa or upma', 'mix': 'A mix: lunch again on cooking days, light or breakfast-style on other days'}

def answers_box(p, who):
    """The family's answers to the first questions, shown at the top of the page."""
    diet = p.get('diet', 'veg').capitalize()
    lim = [x for x, k in (('no dairy', 'no_dairy'), ('no added sugar for kids', 'kids_no_added_sugar'), ('no added sugar', 'no_added_sugar')) if p.get(k)]
    avoid = list(p.get('allergies', [])) + list(p.get('avoid_foods', []))
    rows = [
        ("Who's eating?", who),
        ('Diet?', diet + (', ' + ', '.join(lim) if lim else '')),
        ('Allergies or foods to avoid?', ', '.join(avoid) or 'none'),
        ('One or two dishes to skip?', ', '.join(p.get('skip_dishes', [])) or 'none'),
        ('What do you enjoy?', ', '.join(p.get('likes', [])) or 'a mix'),
        ('Which days do you cook?', ', '.join(p.get('cooking_days', ['Sunday', 'Wednesday']))),
        ('What do you usually have for dinner?', DINNER_TEXT.get(p.get('dinner_style', 'mix'), DINNER_TEXT['mix'])),
    ]
    li = ''.join(f'<li><span class="q">{e(q)}</span> {e(a)}</li>' for q, a in rows)
    return (f'<details class="answers" open><summary>Your family\'s answers</summary><ol>{li}</ol>'
            f'<div class="small">Saved, so you won\'t be asked again. To change any answer, just say so, for example "we\'re vegan now".</div></details>')

def render(plan, R):
    p = plan['profile']; tgt = p.get('daily_kcal_target')
    kids = p.get('kids', [])
    who = f"{p.get('adults', 2)} adults" + (f", {len(kids)} kids (ages {', '.join(str(k.get('age')) for k in kids)})" if kids else '')
    rules = [p.get('diet', 'veg').capitalize()]
    if p.get('no_dairy'): rules.append('no dairy')
    if p.get('kids_no_added_sugar'): rules.append('no added sugar for kids')
    if p.get('allergies'): rules.append('avoid ' + ', '.join(p['allergies']))
    if p.get('avoid_foods'): rules.append('no ' + ', '.join(p['avoid_foods']))
    if p.get('skip_dishes'): rules.append('skipping ' + ', '.join(p['skip_dishes']))
    css = CSS.replace('/*pic*/', '.pic{flex-basis:64px;width:64px;height:64px;object-fit:cover}\n' if any(picture(R[i]) for d in plan['days'] for m in d['meals'].values() for i in m if i in R) else '')
    parts = [f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(p.get("family_name","Family"))} week plan</title><style>{css}</style></head><body><div class="wrap">',
             f'<h1>{e(p.get("family_name","Your family"))}: week plan</h1><div class="sub">Balanced for protein, fiber, iron, calcium and omega-3 each day. Tap "How to make it" on any card for the recipe.</div>',
             answers_box(p, who),
             f'<div class="prof"><b>Family:</b> {e(who)} · <b>Food rules:</b> {e("; ".join(rules))} · <b>Cooking days:</b> {e(", ".join(p.get("cooking_days", ["Sunday","Wednesday"])))}'

             f'{" · <b>Calorie target:</b> about " + e(tgt) + " kcal per adult a day" if tgt else ""}<br><span class="small">Calories are per adult serving. Rough kid portions: under 5 about a third to half, 5 to 12 about half to three quarters, teens about the same as an adult.</span></div>']
    for d in plan['days']:
        have, miss, kcal = day_summary(plan, R, d)
        parts.append(f'<div class="day"><div class="dayhead"><h3>{e(d["day"])}{"<span class=badge>Cooking day</span>" if d["cook_day"] else ""}</h3></div><div class="meals">')
        for s in SLOTS:
            parts.append(f'<div><div class="slot">{SLOT_NAME[s]}</div>')
            ids = d['meals'].get(s, [])
            if s == 'dinner' and d.get('dinner_note') == 'Same as lunch':
                parts.append(f'<div class="card"><div class="body"><div class="name">Same as lunch</div><div class="line">Cook once, eat twice: {e(", ".join(R[i]["name"] for i in ids if i in R))}</div></div></div>')
            else:
                for i in ids:
                    if i in R:
                        extra = ' <span class="small">(leftover)</span>' if s == 'lunch' and d.get('lunch_is_leftover') and i == ids[0] else ''
                        parts.append(card(R[i], p, extra))
            parts.append('</div>')
        for a in d.get('add_ons', []):
            parts.append(f'<div class="small" style="margin-top:6px">➕ {e(a)}</div>')
        bal = ''.join(f'<span class="ok">✓ {n}</span>' for n in have) + ''.join(f'<span class="no">✗ {n}</span>' for n in miss)
        parts.append(f'</div><div class="balance">{bal}<span class="kc">about {kcal} kcal per adult{f" (target {e(tgt)})" if tgt else ""}{" · add an extra roti, rice or fruit to reach it" if tgt and kcal < 0.85*tgt else ""}</span></div></div>')
    groc, people = grocery(plan, R)
    parts.append(f'<h2>Grocery list</h2><div class="small">For about {fmt(people)} adult-size portions. Amounts are rough totals from the recipes; round up to what the store sells. <span class="uf">use first</span> spoils fast, so cook it early in the week. <span class="hv">you have it</span> came from your pantry list. Oil, salt, spices and other pantry staples are left off, since most homes have them.</div><div class="groc">')
    for sec, items in groc.items():
        if not items or sec == 'Pantry staples': continue   # oil, salt, spices: assumed already at home
        parts.append(f'<div class="gsec"><h4>{e(sec)}</h4>')
        for it in items:
            tags = ('<span class="uf">use first</span>' if it['use_first'] else '') + ('<span class="hv">you have it</span>' if it['have'] else '')
            q = f' · {e(it["qty"])}' if it['qty'] else ''
            parts.append(f'<label title="For: {e(", ".join(it["uses"]))}"><input type="checkbox"> {e(it["name"].capitalize())}{q}{tags}</label>')
        parts.append('</div>')
    parts.append('</div><h2>Batch cooking plan</h2>')
    for b in batch_plan(plan, R):
        parts.append(f'<div class="batch"><b>{e(b["day"])}</b> <span class="small">covers {e(b["covers"])}</span><ul>' +
                     ''.join(f'<li>{e(k)}: {e(", ".join(v))}</li>' for k, v in b['prep'].items()) + '</ul></div>')
    parts.append('<p class="small">Want a change? Ask to swap any meal, for example "swap Tuesday lunch", and the day stays balanced. Calories and nutrients are rough guides from the recipe ingredients, not lab values.</p></div></body></html>')
    return '\n'.join(parts)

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
    elif args.cmd == 'render':
        page = render(json.load(open(args.plan, encoding='utf-8')), R)
        open(args.out, 'w', encoding='utf-8').write(page); print('wrote', args.out)
    else:
        print_candidates(candidates(R, json.load(open(args.profile, encoding='utf-8')), args.slot, [x for x in args.need.split(',') if x], args.query, args.limit, args.tag))

if __name__ == '__main__':
    main()
