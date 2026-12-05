"""Validate and score concept-2 references. Archived unversioned rows use the original rules."""
from app import concept_learning as learning
from app.schemas import CAMPUSES, CATEGORIES, ItemCreate

VERSION = 'concept-2'


def _key(value):
    return value.strip().lower() if value is not None else ''


def _require(test, message):
    if not test:
        raise ValueError(message)


def _check(row):
    _require(row.get('rubric') == VERSION, 'unknown concept rubric')
    _require(row['rationale'].strip(), 'missing rationale')
    item = ItemCreate(price=0, campus=CAMPUSES[0], **row['input']['item'])
    catalog, gold = row['input']['catalog'], row['gold']
    families = gold['families']
    _require(isinstance(catalog, list), 'invalid catalog')
    _require(isinstance(families, list) and len(families) <= learning.MAX_ASSIGNMENTS, 'invalid families')
    _require(gold['decision'] == 'apply' and gold['reason'] == ('learned' if families else 'no_family'),
             'inconsistent decision or reason')
    existing = {_key(f['name']): f for f in catalog}
    direct = {_key(f['name']): f for f in families}
    _require(len(existing) == len(catalog) and len(direct) == len(families), 'duplicate family')
    terms = set(existing) | set(direct)
    for family in catalog + families:
        learning.validate_term(family['name'].strip(), 'name')
        parent = family['parent']
        _require(parent is None or (_key(parent) in terms and _key(parent) != _key(family['name'])),
                 'unknown or invalid parent')
        _require(isinstance(family['aliases'], list), 'invalid alias list')
    for name, family in existing.items():
        _require(family['category'] in CATEGORIES, 'invalid catalog category')
        _require(4 <= len(family['definition'].strip()) <= 160, 'invalid catalog definition')
        _require(not family['parent'] or family['parent'] in {f['name'] for f in catalog},
                 'unknown catalog parent')
        if name in direct:
            _require(_key(direct[name]['parent']) == _key(family['parent']), 'changed existing parent')
        for alias in family['aliases']:
            learning.validate_term(alias.strip(), 'alias')
            _require(_key(alias) not in terms, 'duplicate catalog term')
            terms.add(_key(alias))
    tree = {**existing, **direct}
    for name in tree:
        path = set()
        while name:
            _require(name not in path and len(path) <= learning.MAX_DEPTH, 'invalid hierarchy')
            path.add(name)
            name = _key(tree[name]['parent'])
    for family in families:
        variants = family.get('alias_variants', {})
        _require(len(family['aliases']) <= learning.MAX_ALIASES, 'too many aliases')
        _require(isinstance(variants, dict) and variants.keys() <= set(family['aliases']),
                 'variants must refer to expected aliases')
        for alias in family['aliases']:
            accepted = variants.get(alias, [])
            _require(isinstance(accepted, list), 'invalid variant list')
            for form in [alias, *accepted]:
                learning.validate_alias(item, form.strip())
                _require(_key(form) not in terms, 'expected alias is not new or has conflicting owners')
                terms.add(_key(form))


def validate_reference(row):
    if 'rubric' not in row:
        return []
    try:
        _check(row)
    except (KeyError, TypeError, AttributeError, ValueError, learning.Rejected) as error:
        return [f'1.4:{row.get("id")} invalid reference: {error}']
    return []


def facts(row, families):
    """Return direct (family, parent) links and newly learned (family, alias) pairs."""
    known = {(_key(f['name']), _key(alias)) for f in row['input']['catalog'] for alias in f['aliases']}
    variants = {(_key(f['name']), _key(form)): _key(alias) for f in row['gold']['families']
                for alias, forms in f.get('alias_variants', {}).items() for form in forms}
    links, aliases = set(), set()
    for family in families:
        name = _key(family['name'])
        links.add((name, _key(family.get('parent'))))
        for alias in map(_key, family.get('aliases', [])):
            if alias != name and (name, alias) not in known:
                aliases.add((name, variants.get((name, alias), alias)))
    return links, aliases
