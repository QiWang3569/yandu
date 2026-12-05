"""Database-backed product-concept catalog.

Concept families, aliases and item links are written by the concept-learning
worker from model judgments. This module only reads a snapshot of those tables
for runtime lookup; catalog content never lives in code and no model call
happens per query.
"""
import re
import threading
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Concept, ConceptAlias, ConceptProposal, Item, ItemConcept


def _key(value):
    return (value or '').strip().lower()


@dataclass(frozen=True)
class Catalog:
    concepts: dict
    aliases: dict
    children: dict
    parent: dict
    pattern: re.Pattern | None

    @classmethod
    def load(cls, db: Session):
        concepts = {row.id: {'name': row.name, 'definition': row.definition or '',
                             'parent': row.parent_id, 'category': row.category}
                    for row in db.scalars(select(Concept))}
        aliases = {row.alias: row.concept_id for row in db.scalars(select(ConceptAlias))}
        return cls.build(concepts, aliases)

    @classmethod
    def build(cls, concepts, aliases):
        concepts = {cid: {'name': row['name'], 'definition': row.get('definition', ''),
                          'parent': row.get('parent'), 'category': row.get('category')}
                    for cid, row in concepts.items() if row.get('parent') in (None, *concepts)}
        aliases = {_key(alias): cid for alias, cid in aliases.items() if cid in concepts and _key(alias)}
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
        return cls(concepts=concepts, aliases=aliases, children=children, parent=parent, pattern=pattern)

    @classmethod
    def empty(cls):
        return cls(concepts={}, aliases={}, children={}, parent={}, pattern=None)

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


_STATE = threading.Lock()
_CATALOG = Catalog.empty()
_LEGACY = True


def configure(catalog, legacy):
    global _CATALOG, _LEGACY
    with _STATE:
        _CATALOG, _LEGACY = catalog, bool(legacy)


def refresh(db: Session):
    configure(Catalog.load(db), legacy_enabled())


def reset():
    configure(Catalog.empty(), legacy=True)


def current():
    with _STATE:
        return _CATALOG


def legacy_enabled():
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
    concept_ids = expand_concept_ids(catalog.matches(term))
    aliases = []
    for concept_id in concept_ids:
        for alias, mapped in catalog.aliases.items():
            if mapped == concept_id and alias not in aliases:
                aliases.append(alias)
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
    return catalog.pattern.sub(replace, (text or '').lower())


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
    desired = {cid: 'catalog' for source in _sources(item) for cid in catalog.matches(source)}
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
