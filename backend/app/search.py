"""Unified search, hard-constraint filtering, and candidate recall shared by items, wanted posts, smart search, and buyer intents."""
import re

from sqlalchemy import and_, func, or_, select

from . import concepts
from .exclusions import EVIDENCE_FORMS, exclusion_status, required_conflict
from .models import Item, ItemConcept
from .schemas import CONDITIONS, ParsedIntent
from .services import (
    ACCESSORY_NOUN,
    ATTRIBUTE_ALIASES,
    LEGACY_FEATURES,
    condition_matches,
    is_around_price,
    normalize,
    parse_intent,
    similarity,
    understand_intent,
)


def attribute_aliases(word):
    for canonical, synonyms in ATTRIBUTE_ALIASES.items():
        if word == canonical or word in synonyms:
            return synonyms
    return []


def concept_links(db, items):
    """Item-to-concept links for a batch, empty when no catalog is loaded."""
    if concepts.current().pattern is None or not items:
        return {}
    links = {}
    for start in range(0, len(items), 500):
        ids = [item.id for item in items[start:start + 500]]
        rows = db.execute(select(ItemConcept.item_id, ItemConcept.concept_id).where(ItemConcept.item_id.in_(ids)))
        for item_id, concept_id in rows:
            links.setdefault(item_id, set()).add(concept_id)
    return links


def _lexicon():
    catalog = concepts.current()
    lexicon = set(catalog.aliases) | set(catalog.specific) | set(concepts.LEGACY_SERIES) | set(ACCESSORY_NOUN)
    dictionaries = [ATTRIBUTE_ALIASES, EVIDENCE_FORMS]
    if concepts.legacy_enabled():
        dictionaries.append(LEGACY_FEATURES)
    for dictionary in dictionaries:
        for name, aliases in dictionary.items():
            lexicon.update((name, *aliases))
    return lexicon


def _normalized_field(text):
    normalized = normalize(text)
    if not concepts.legacy_enabled():
        for model in concepts.specific_terms(text):
            for family in concepts.related_families(model):
                if family not in normalized:
                    normalized += ' ' + family
    return normalized


def retrieval_terms(keywords):
    """Keep model names whole. Split fully recognizable phrases into the same
    search terms as an explicitly spaced query, without discarding unknown words.
    """
    text = ' '.join(keywords).lower()
    models = concepts.specific_terms(text)
    for model in sorted(models, key=len, reverse=True):
        # Avoid swallowing the same letters in an unrelated word.
        text = re.sub(r'(?<![a-z0-9])' + re.escape(model) + r'(?![a-z0-9])', ' ', text)
    pattern = re.compile('|'.join(re.escape(w) for w in sorted(_lexicon(), key=len, reverse=True) if w))
    terms = list(models)
    for word in text.split():
        parts = pattern.findall(word)
        terms.extend(parts if ''.join(parts) == word else [word])
    return list(dict.fromkeys(terms))


def search_tier(score: float) -> str:
    """Tiers describe lexical evidence, not a probability or a review verdict."""
    return 'exact' if score == 1 else 'possible' if score > 0 else 'related'


# Title structure matters: "设备 + 保护壳" usually names a different
# product, while "设备带保护壳" usually names the requested device.
_ACCESSORY_HEAD = re.compile(
    r'^(?:的|专用)?(?:配件|配套|替换|备用|保护[套壳膜]|清洁|收纳[袋盒]|包装盒'
    r'|[\u4e00-\u9fff]{0,2}(?:垫|架|线|膜|套|壳|托|夹|锁|罩|贴|袋|卡片|答案册)'
    r'|充电器|接收器|前灯|后灯)'
)
_INCLUDED = re.compile(r'^(?:和|带|附|送|含|有|无|赠|加|配有|配了)')


def _compact(text):
    return ''.join(text.lower().split())


def _accessory_title(title, terms):
    title, terms = _compact(title), [_compact(t) for t in terms]
    for term in terms:
        _, match, tail = title.partition(term)
        if not match or _INCLUDED.match(tail):
            continue
        head = _ACCESSORY_HEAD.match(tail)
        if head and not any(t in head[0] or tail.startswith(t) for t in terms):
            return True
    return False


class LexicalQuery:
    """Compile concept and model expansions once per query."""

    def __init__(self, keywords, exclusions=()):
        self.words = retrieval_terms(keywords)
        self.exclusions = exclusions
        self.accessories = {w for w in self.words if w in ACCESSORY_NOUN}
        self.models = {w for w in self.words if w in concepts.specific_terms(w)}
        self.families = {name for w in self.models for name in concepts.related_families(w)}
        terms = set(self.words) | self.families
        catalog = concepts.current()
        self.ids = {w: set(concepts.expand_term(w)[0]) for w in terms if w in catalog.aliases}
        self.normalized = {w: normalize(w).strip() for w in terms}

    def prefilter(self, query, dialect):
        """A broad SQL shortlist; reranking checks the individual fields.
        Include learned assignments with no literal mentions and both unicode
        and escaped JSON tag representations used by existing databases.
        """
        terms = set(self.normalized)
        if not terms:
            return query
        surfaces = set(terms)
        for word in terms:
            surfaces.update(EVIDENCE_FORMS.get(word, ()))
        targets = {_compact(t) for t in self.normalized.values()}
        for alias in _lexicon():
            canonical = _compact(_normalized_field(alias))
            if canonical and any(t in canonical or canonical in t for t in targets):
                surfaces.add(alias)
        surfaces = {_compact(s) for s in surfaces if s.strip()}
        # Check tags via JSON iteration, so escaped/Unicode JSON implementations
        # and punctuation behave the same on both supported databases.
        values = (func.json_array_elements_text(Item.tags) if dialect == 'postgresql'
                  else func.json_each(Item.tags)).table_valued('value')
        if dialect == 'postgresql':
            values = values.render_derived()

        def contains(column):
            column = func.lower(column)
            for space in (' ', '\t', '\n', '\r', '\u3000'):
                column = func.replace(column, space, '')
            if len(surfaces) > 12:
                # Bound the SQL expression and parameters without dropping aliases.
                return column.regexp_match('|'.join(re.escape(s) for s in sorted(surfaces)))
            return or_(*(column.contains(s, autoescape=True) for s in sorted(surfaces)))

        text = Item.title + ' ' + Item.description
        by_tag = select(values.c.value).where(contains(values.c.value)).exists()
        ids = set().union(*self.ids.values())
        by_link = Item.id.in_(select(ItemConcept.item_id).where(ItemConcept.concept_id.in_(ids)))
        return query.where(or_(contains(text), by_tag, by_link))

    def model_alternative(self, item):
        # A model left unspecified can be the requested one. Only a title
        # that identifies a distinct model in that family is merely related.
        for other in concepts.specific_terms(item.title):
            if self.families.intersection(concepts.related_families(other)):
                if not any(concepts.specific_matches(other, w) or concepts.specific_matches(w, other)
                           for w in self.models):
                    return 0.
        return 0.25

    def has_primary_evidence(self, fields):
        # Tags and the broad legacy family dictionary help retrieve candidates.
        # An "exact" badge also needs evidence in the seller's own main text.
        if not self.words:
            return True
        canonical = [concepts.canonicalize(field) for field in fields]
        for w in self.words:
            if (exclusion_status(w, fields) == 'present'
                    or exclusion_status(concepts.canonicalize(w), canonical) == 'present'):
                return True
        for field in fields:
            for model in concepts.specific_terms(field):
                if set(self.words).intersection(concepts.related_families(model)):
                    return True
        return False

    def score(self, item, links):
        fields = [item.title, item.description, *(item.tags or [])]
        excluded = [exclusion_status(w, fields) for w in self.exclusions]
        if 'present' in excluded:
            return None
        normalized = [_normalized_field(s) for s in fields]
        linked = links.get(item.id)
        found, confirmed = set(), set()
        title = _compact(fields[0])
        for w in self.words:
            if w not in self.accessories and any(_compact(w) + noun in title for noun in self.accessories):
                # A keyboard receiver can legitimately say "keyboard not included".
                # Here the device identifies an accessory's intended host.
                found.add(w)
                confirmed.add(w)
                continue
            state = exclusion_status(w, fields)
            if required_conflict(w, fields):
                return None
            if w in self.models:
                hit = any(concepts.specific_matches(w, field) for field in fields)
            else:
                needle = self.normalized[w]
                by_text = any(needle in field for field in normalized)
                if state == 'unknown' and by_text:
                    state = exclusion_status(needle, normalized)
                if self.ids.get(w) and linked is not None:
                    hit = bool(self.ids[w] & linked)
                    # An assigned concept can establish a family without literal evidence.
                    if hit and not by_text:
                        state = 'present'
                else:
                    hit = by_text or state == 'present'
            if hit:
                found.add(w)
                if state == 'present':
                    confirmed.add(w)

        if self.accessories and not self.accessories.intersection(found):
            # Asking for a charger for a model does not imply interest in
            # listings of the device with no indication of a charger.
            return None
        accessory = (_accessory_title(item.title, self.words)
                     or _accessory_title(normalized[0], self.normalized.values()))
        if accessory:
            return 0.
        if self.words and not found:
            for family in self.families:
                if ((self.ids.get(family, set()) & (linked or set()))
                        or any(self.normalized[family] in field for field in normalized)):
                    return self.model_alternative(item)
            return None
        if self.models - found:
            return self.model_alternative(item)
        if self.accessories and not any(noun in title for noun in self.accessories):
            return 0.25
        if len(confirmed) == len(self.words) and 'unknown' not in excluded:
            return 1. if self.has_primary_evidence(fields[:2]) else 0.5
        # Smooth over an unconfirmed condition so even a query with only
        # exclusions can return a possible result. Reserve zero for related items.
        return (1 + len(confirmed) + excluded.count('absent')) / (1 + len(self.words) + len(excluded))


def score_items(db, items, keywords, exclusions=(), *, plan=None):
    links = concept_links(db, items)
    plan = plan or LexicalQuery(keywords, exclusions)
    return [(item, score) for item in items if (score := plan.score(item, links)) is not None]


def search_listing_page(db, query, keywords, *, sort, page, size):
    """Re-rank the filtered, ordered inventory before pagination. Fetch only
    text fields for scoring; load the actual rows for the requested page.
    """
    plan = LexicalQuery([keywords])
    shortlist = plan.prefilter(query, db.bind.dialect.name)
    rows = db.execute(shortlist.with_only_columns(Item.id, Item.title, Item.description, Item.tags, Item.status)).all()
    scored = score_items(db, rows, [keywords], plan=plan)
    if sort == 'recommended':
        status = {'ACTIVE': 0, 'RESERVED': 1, 'SOLD': 3}
        scored.sort(key=lambda pair: (status.get(pair[0].status, 2), -pair[1]))
    window = scored[(page - 1) * size: page * size]
    by_id = {i.id: i for i in db.scalars(query.where(Item.id.in_([r.id for r, _ in window])))}
    return [(by_id[r.id], score) for r, score in window if r.id in by_id], len(scored)


def keyword_filters(query, *columns, item_model=None):
    # Every whitespace-separated term must match; aliases of one term are alternatives.
    for word in dict.fromkeys(query.lower().split()):
        concept_ids, aliases = concepts.expand_term(word)
        surfaces = {word, *aliases, *attribute_aliases(word)} - {''}
        text = or_(*(func.lower(column).contains(alias.lower(), autoescape=True)
                     for column in columns for alias in surfaces))
        if concept_ids and item_model is not None:
            # Items with concept links use the table; legacy unlinked rows fall back to text.
            linked = select(ItemConcept.item_id)
            yield or_(
                item_model.id.in_(select(ItemConcept.item_id).where(
                    ItemConcept.concept_id.in_(concept_ids))),
                and_(item_model.id.not_in(linked), text),
            )
        else:
            yield text


def _spec_field(spec, name: str, default=None):
    if isinstance(spec, dict):
        return spec.get(name, default)
    return getattr(spec, name, default)


def _spec_max_price_cents(spec) -> int | None:
    cents = _spec_field(spec, 'max_price_cents')
    if cents is not None:
        return int(cents)
    max_price = _spec_field(spec, 'max_price')
    if max_price is not None:
        return int(max_price * 100)
    return None


def price_cap_cents(max_price_cents: int | None, *, around: bool = False) -> int | None:
    if max_price_cents is None:
        return None
    return int(max_price_cents * 1.15) if around else max_price_cents


def matches_hard_constraints(item, spec, *, around: bool = False, buyer_id: str | None = None) -> bool:
    """In-memory hard-attribute check shared by intent eligibility and revalidation."""
    spec_status = _spec_field(spec, 'status', 'ACTIVE')
    effective_buyer_id = buyer_id if buyer_id is not None else _spec_field(spec, 'buyer_id')
    category = _spec_field(spec, 'category')
    campus = _spec_field(spec, 'campus', '不限校区')
    condition_grade = _spec_field(spec, 'condition_grade')
    cap = price_cap_cents(_spec_max_price_cents(spec), around=around)

    return (
        spec_status == 'ACTIVE'
        and item.status == 'ACTIVE'
        and (not effective_buyer_id or item.seller_id != effective_buyer_id)
        and (not category or item.category == category)
        and (cap is None or item.price_cents <= cap)
        and (not campus or campus == '不限校区' or item.campus in {campus, '不限校区'})
        and condition_matches(item.condition_grade, condition_grade)
    )


def apply_intent_filters(
    query,
    spec,
    *,
    around: bool = False,
    demo_mode: bool = True,
    buyer_id: str | None = None,
    item_id: str | None = None,
):
    """Unified SQLAlchemy hard-attribute filter for smart search and buyer-agent recall."""
    effective_buyer_id = buyer_id if buyer_id is not None else _spec_field(spec, 'buyer_id')
    category = _spec_field(spec, 'category')
    campus = _spec_field(spec, 'campus', '不限校区')
    condition_grade = _spec_field(spec, 'condition_grade')
    cap = price_cap_cents(_spec_max_price_cents(spec), around=around)

    if not demo_mode:
        query = query.where(Item.seller_id.not_like('demo-%'))
    query = query.where(Item.status == 'ACTIVE')
    if effective_buyer_id:
        query = query.where(Item.seller_id != effective_buyer_id)
    if item_id:
        query = query.where(Item.id == item_id)
    if category:
        query = query.where(Item.category == category)
    if campus and campus != '不限校区':
        query = query.where(Item.campus.in_([campus, '不限校区']))
    if cap is not None:
        query = query.where(Item.price_cents <= cap)
    if condition_grade:
        allowed = CONDITIONS[:CONDITIONS.index(condition_grade) + 1]
        query = query.where(Item.condition_grade.in_(allowed))
    return query


def search_items_by_intent(
    db,
    parsed: ParsedIntent,
    settings,
    *,
    around: bool = False,
    sort: str = 'recommended',
    page: int = 1,
    size: int = 12,
):
    """Stage 1 (hard filter) + Stage 2 (negation-aware lexical recall & ranking) for smart search."""
    target_cents = _spec_max_price_cents(parsed)
    query = apply_intent_filters(select(Item), parsed, around=around, demo_mode=settings.demo_mode)

    items = list(db.scalars(query))
    scored = score_items(db, items, parsed.keywords, parsed.excluded_keywords)

    def sort_key(entry):
        item, coverage = entry
        if sort == 'price_asc':
            return (0, item.price_cents, -coverage, -item.created_at.timestamp())
        if sort == 'price_desc':
            return (0, -item.price_cents, -coverage, -item.created_at.timestamp())
        if sort == 'newest':
            return (0, -item.created_at.timestamp(), -coverage, 0)
        closeness = abs(item.price_cents - target_cents) if (around and target_cents is not None) else 0
        return (-coverage, closeness, -item.created_at.timestamp(), 0)

    scored.sort(key=lambda pair: (*sort_key(pair), pair[0].id))
    total = len(scored)
    page_items = scored[(page - 1) * size: page * size]
    return page_items, total


def execute_smart_search(
    db,
    raw_query: str,
    settings,
    *,
    sort: str = 'recommended',
    page: int = 1,
    size: int = 12,
    parser=parse_intent,
):
    """Unified end-to-end pipeline: natural-language QU + candidate recall & ranking."""
    parsed = understand_intent(raw_query, settings, fallback=True, parser=parser)
    around = is_around_price(raw_query)
    page_items, total = search_items_by_intent(
        db, parsed, settings, around=around, sort=sort, page=page, size=size
    )
    parsed_out = {
        'category': parsed.category,
        'max_price': float(parsed.max_price) if parsed.max_price is not None else None,
        'campus': parsed.campus,
        'keywords': parsed.keywords,
        'excluded_keywords': parsed.excluded_keywords,
        'preferences': parsed.preferences,
        'condition_grade': parsed.condition_grade,
        'clarification': parsed.clarification,
        'around_price': around,
    }
    return parsed_out, page_items, total


def item_snapshot(item: Item) -> dict:
    return {
        'id': item.id,
        'title': item.title,
        'description': item.description,
        'tags': item.tags,
        'price_cents': item.price_cents,
        'campus': item.campus,
        'condition_grade': item.condition_grade,
    }


def buyer_keyword_candidates(db, items, intent, settings):
    """Shared by serving and the keyword arm of paired shadow comparisons."""
    if not intent.keywords and settings.ai_mode == 'local':
        return []
    scored = score_items(db, items, intent.keywords, getattr(intent, 'excluded_keywords', ()))
    return [(item_snapshot(i), score) for i, score in scored if score > 0]


def recall_candidates_for_intent(
    db,
    intent,
    settings,
    *,
    item_id: str | None = None,
    exclude_item_ids: set[str] | None = None,
    limit: int = 10,
) -> list[tuple[dict, float]]:
    """Unified Stage 1 + Stage 2 recall for background buyer-agent & wanted matching."""
    query = apply_intent_filters(select(Item), intent, demo_mode=settings.demo_mode, item_id=item_id)
    limit = max(0, min(limit, 10))
    if exclude_item_ids:
        query = query.where(Item.id.not_in(exclude_item_ids))
    if settings.embedding_mode == 'remote':
        query = query.where(Item.embedding_model == intent.embedding_model, Item.embedding.is_not(None))
        if db.bind.dialect.name == 'postgresql' and intent.embedding is not None:
            query = query.order_by(Item.embedding.op('<=>')(intent.embedding)).limit(limit)
    items = list(db.scalars(query))
    if settings.embedding_mode == 'remote':
        candidates = [(item_snapshot(i), similarity(i, intent, settings)) for i in items]
        candidates = [(i, s) for i, s in candidates if s >= settings.threshold]
    else:
        # Lexical scores describe evidence and rank within the review budget.
        # The cosine threshold belongs to vector recall only.
        candidates = buyer_keyword_candidates(db, items, intent, settings)
    candidates.sort(key=lambda pair: (-pair[1], pair[0]['price_cents'], pair[0]['id']))
    return candidates[:limit]
