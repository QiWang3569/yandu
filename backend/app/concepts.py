"""Database-backed product-concept catalog.

Concept families, aliases and item links are written by the concept-learning
worker from model judgments. This module only reads a snapshot of those tables
for runtime lookup. No model call happens per query.
"""
import re
import threading
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Concept, ConceptAlias, ConceptProposal, Item, ItemConcept


def _key(value):
    return (value or '').strip().lower()


# Series from the pre-learning local dictionary. Their family relation was
# directional even though the legacy dictionary called them synonyms.
LEGACY_SERIES = {'airpods': '耳机', 'ipad': '平板', 'macbook': '电脑', 'mx master': '鼠标'}
SPECIFIC_SOURCE = 'model_specific'
_QUALIFIER = r'(?:pro|max|ultra|mini|plus|air|se)'
_NUMBER = r'[a-z]?\d{1,3}[a-z]?(?!\s*(?:元|块|以内|以下|左右|成新))'
_TAIL = rf'(?:\s*{_QUALIFIER}){{0,2}}(?:(?<!\d)\s*{_NUMBER})?(?:\s*{_QUALIFIER})?'
_CODE = r'[a-z]+[-_]?\d+[a-z0-9]*'


def _compact(term):
    return ''.join(term.lower().split())


def _surface(term):
    return r'\s*'.join(re.escape(c) for c in _compact(term))


@lru_cache(maxsize=16)
def _specific_pattern(learned=()):
    terms = sorted(set(learned) | LEGACY_SERIES.keys(), key=len, reverse=True)
    base = '|'.join([*(_surface(t) for t in terms), _CODE])
    return re.compile(r'(?<![a-z0-9])(?:' + base + ')' + _TAIL + r'(?![a-z0-9])', re.I)


def is_specific_surface(term):
    """Conservative recognition for legacy series and letter/number model codes."""
    return bool(_specific_pattern().fullmatch(term.strip()))


def specific_terms(text):
    """Find declared model names and recognizable codes, keeping model suffixes."""
    pattern = current().query_pattern
    return list(dict.fromkeys(m.group() for m in pattern.finditer(text or '')))


@lru_cache(maxsize=256)
def _literal_specific(term):
    end = r'(?![a-z0-9])' if term[-1].isdigit() else rf'(?={_TAIL}(?![a-z0-9]))'
    return re.compile(r'(?<![a-z0-9])' + _surface(term) + end, re.I)


def specific_matches(term, text, *, negation_prefix=None):
    """Literal model evidence. Whitespace/case may vary, but 2 and 20 differ."""
    if not (term or '').strip():
        return False
    for m in _literal_specific(term.strip()).finditer(text or ''):
        if not negation_prefix or not re.search(r'(?:' + negation_prefix + r')\s*$', text[:m.start()]):
            return True
    return False


def related_families(term):
    """Families useful for showing alternatives to a model query."""
    catalog = current()

    # Full model mentions are by far the common case while scoring listings.
    # Only scan longer names for queries that shorten the recorded model.
    key = _compact(term)
    owners = catalog.specific_index.get(key) or catalog.specific_families(term)
    if not owners:
        owners = [cid for s, cid in catalog.specific.items()
                  if key in _compact(s) and specific_matches(term, s)]
    families = [catalog.concepts[cid]['name'] for cid in owners]
    if not families:
        families = [name for s, name in LEGACY_SERIES.items()
                    if specific_matches(s, term) or specific_matches(term, s)]
    return list(dict.fromkeys(families))


@dataclass(frozen=True)
class Catalog:
    concepts: dict
    aliases: dict
    children: dict
    parent: dict
    pattern: re.Pattern | None
    specific: dict
    specific_index: dict
    query_pattern: re.Pattern
    item_pattern: re.Pattern | None

    @classmethod
    def load(cls, db: Session):
        concepts = {row.id: {'name': row.name, 'definition': row.definition or '',
                             'parent': row.parent_id, 'category': row.category}
                    for row in db.scalars(select(Concept))}
        aliases, specific = {}, {}
        for row in db.scalars(select(ConceptAlias)):
            (specific if row.source == SPECIFIC_SOURCE else aliases)[row.alias] = row.concept_id
        return cls.build(concepts, aliases, specific)

    @classmethod
    def build(cls, concepts, aliases, specific=None):
        concepts = {cid: {'name': row['name'], 'definition': row.get('definition', ''),
                          'parent': row.get('parent'), 'category': row.get('category')}
                    for cid, row in concepts.items() if row.get('parent') in (None, *concepts)}
        aliases = {_key(alias): cid for alias, cid in aliases.items() if cid in concepts and _key(alias)}
        specific = {_key(s): cid for s, cid in (specific or {}).items() if cid in concepts and _key(s)}
        for alias in list(aliases):
            if is_specific_surface(alias):
                specific[alias] = aliases.pop(alias)
        children, parent = {}, {}
        for cid, row in concepts.items():
            parent[cid] = row['parent']
            if row['parent']:
                children.setdefault(row['parent'], []).append(cid)
        for cid, row in concepts.items():
            alias = _key(row['name'])
            if alias and alias not in aliases:
                aliases[alias] = cid
        pattern = re.compile('|'.join(re.escape(alias) for alias in
                                      sorted(aliases, key=len, reverse=True)), re.IGNORECASE) if aliases else None
        # Prepare one matcher per catalog snapshot, avoiding a scan through
        # every model term for each item field during retrieval and relinking.
        specific_index = defaultdict(set)
        for surface, cid in specific.items():
            specific_index[_compact(surface)].add(cid)
        forms = sorted(specific_index, key=len, reverse=True)
        item_pattern = re.compile('|'.join(_literal_specific(t).pattern for t in forms), re.I) if forms else None
        return cls(concepts=concepts, aliases=aliases, children=children, parent=parent,
                   pattern=pattern, specific=specific, specific_index=dict(specific_index),
                   query_pattern=_specific_pattern(tuple(forms)), item_pattern=item_pattern)

    @classmethod
    def empty(cls):
        return cls.build({}, {})

    def ancestors(self, concept_id):
        chain, cursor, seen = [], self.parent.get(concept_id), set()
        while cursor and cursor not in seen:
            seen.add(cursor)
            chain.append(cursor)
            cursor = self.parent.get(cursor)
        return chain

    def descendants(self, concept_id):
        result, stack = [], list(self.children.get(concept_id, []))
        while stack:
            child = stack.pop()
            if child in result:
                continue
            result.append(child)
            stack.extend(self.children.get(child, []))
        return result

    def matches(self, text):
        if self.pattern is None:
            return []
        return [self.aliases[match.group(0).lower()] for match in self.pattern.finditer(text or '')]

    def specific_families(self, text):
        if not self.item_pattern:
            return []
        return list(dict.fromkeys(cid for m in self.item_pattern.finditer(text or '')
                                  for cid in self.specific_index.get(_compact(m.group()), ())))

    def item_families(self, text):
        return [*self.matches(text), *self.specific_families(text)]


_STATE = threading.Lock()
_CATALOG = Catalog.empty()
_LEGACY = True
_SCOPED_CATALOG = ContextVar('scoped_catalog', default=None)


@contextmanager
def scoped_catalog(catalog, *, legacy):
    """Use a private lookup snapshot during offline replay, leaving live workers alone."""
    token = _SCOPED_CATALOG.set((catalog, bool(legacy)))
    try:
        yield
    finally:
        _SCOPED_CATALOG.reset(token)


def configure(catalog, legacy):
    global _CATALOG, _LEGACY
    with _STATE:
        _CATALOG, _LEGACY = catalog, bool(legacy)


def refresh(db: Session):
    configure(Catalog.load(db), legacy_enabled())


def reset():
    configure(Catalog.empty(), legacy=True)


def current():
    scoped = _SCOPED_CATALOG.get()
    if scoped is not None:
        return scoped[0]
    with _STATE:
        return _CATALOG


def legacy_enabled():
    scoped = _SCOPED_CATALOG.get()
    if scoped is not None:
        return scoped[1]
    with _STATE:
        return _LEGACY


def concepts_in_text(text):
    """Concept ids in order of appearance, using longest-alias matching."""
    return current().matches(text)


def concept_names(text):
    catalog = current()
    return list(dict.fromkeys(catalog.concepts[cid]['name'] for cid in catalog.matches(text)))


def concept_category(concept_id):
    return current().concepts.get(concept_id, {}).get('category')


def ancestors(concept_id):
    return current().ancestors(concept_id)


def expand_concept_ids(concept_ids):
    catalog = current()
    result = []
    for concept_id in concept_ids:
        for item in [concept_id, *catalog.descendants(concept_id)]:
            if item in catalog.concepts and item not in result:
                result.append(item)
    return result


def expand_term(term):
    """Concept ids and every alias surface for a query term."""
    catalog = current()
    if any(_compact(t) == _compact(term) for t in specific_terms(term)):
        # Do not expand a narrower name to a generic family via a nested word.
        named = [cid for cid, row in catalog.concepts.items() if _key(row['name']) == _key(term)]
        return named, [term]
    concept_ids = expand_concept_ids(catalog.matches(term))
    aliases = []
    for concept_id in concept_ids:
        for alias, mapped in catalog.aliases.items():
            if mapped == concept_id and alias not in aliases:
                aliases.append(alias)
        aliases.extend(s for s, cid in catalog.specific.items() if cid == concept_id)
        name = catalog.concepts[concept_id]['name']
        if name not in aliases:
            aliases.append(name)
    return concept_ids, aliases


def canonicalize(text):
    """Replace a learned alias with its canonical name plus ancestors.

    Spaces keep whole-token checks from treating '鼠标' as present in '鼠标垫'.
    """
    catalog = current()
    if catalog.pattern is None:
        return (text or '').lower()

    def replace(match):
        concept_id = catalog.aliases[match.group(0).lower()]
        names = [catalog.concepts[concept_id]['name'],
                 *(catalog.concepts[a]['name'] for a in catalog.ancestors(concept_id))]
        return ' ' + ' '.join(dict.fromkeys(names)) + ' '
    normalized = catalog.pattern.sub(replace, (text or '').lower())
    for cid in catalog.specific_families(text):
        names = [catalog.concepts[c]['name'] for c in [cid, *catalog.ancestors(cid)]]
        normalized += ' ' + ' '.join(names)
    return normalized


def _sources(item):
    return [item.title or '', item.description or '', *(item.tags or [])]


def _legacy_assignments(db, item, catalog):
    """Old 'model' links mixed assignments and literal hits. Check the last accepted audit."""
    payload = db.scalar(select(ConceptProposal.payload).where(
        ConceptProposal.item_id == item.id, ConceptProposal.status == 'APPLIED'
    ).order_by(ConceptProposal.created_at.desc(), ConceptProposal.id.desc()).limit(1))
    entries = payload.get('assignments') if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return set()
    by_name = {_key(row['name']): cid for cid, row in catalog.concepts.items()}
    confirmed = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        evidence = entry.get('evidence')
        if not isinstance(evidence, str) or not evidence.strip():
            continue
        if any(evidence in source for source in _sources(item)):
            cid = entry.get('concept_id') or by_name.get(_key(str(entry.get('name') or '')))
            if isinstance(cid, str) and cid in catalog.concepts:
                confirmed.add(cid)
    return confirmed


def _sync_links(db, catalog, item, rows, assignments):
    desired = {cid: 'catalog' for source in _sources(item) for cid in catalog.item_families(source)}
    if assignments is None:
        # A catalog rebuild must preserve each item's own model judgment.
        legacy = _legacy_assignments(db, item, catalog) if any(row.source == 'model' for row in rows) else set()
        assignments = [row.concept_id for row in rows if row.source == 'assignment'
                       or (row.source == 'model' and row.concept_id in legacy)]
    desired.update({cid: 'assignment' for cid in assignments})
    for row in rows:
        source = desired.pop(row.concept_id, None)
        if row.source not in {'assignment', 'catalog', 'model'}:
            continue
        if source is None:
            db.delete(row)
        elif row.source != source:
            row.source = source
    for cid, source in desired.items():
        db.add(ItemConcept(item_id=item.id, concept_id=cid, source=source))


def link_item(db: Session, item, *, catalog=None, assignments=()):
    """Replace this item's automatic links after publication, edit or new judgment."""
    rows = db.scalars(select(ItemConcept).where(ItemConcept.item_id == item.id)).all()
    _sync_links(db, catalog or current(), item, rows, assignments)
    db.flush()


def relink_items(db: Session, *, catalog=None, replacements=None):
    """Rebuild literal matches, replacing direct assignments only for specified items."""
    catalog = catalog or current()
    if not catalog.concepts:
        return
    replacements = replacements or {}
    links = defaultdict(list)
    for row in db.scalars(select(ItemConcept)):
        links[row.item_id].append(row)
    for item in db.scalars(select(Item)):
        _sync_links(db, catalog, item, links[item.id], replacements.get(item.id))
    db.flush()
