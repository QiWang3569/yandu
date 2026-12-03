"""Seller/buyer confirmation metrics. Suggestion text is never written to analytics."""
import hashlib
import hmac
import json
import unicodedata
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from statistics import median
from uuid import UUID, uuid4, uuid5

from sqlalchemy import and_, select
from sqlalchemy.orm import aliased

from .models import TelemetryEvent
from .schemas import StrictModel
from .telemetry import metrics_actor_scope, record_event


ITEM = ('title', 'description', 'category', 'price', 'campus', 'condition_grade', 'tags')
INTENT = ('category', 'budget', 'campus', 'condition_grade', 'keywords', 'excluded_keywords', 'preferences')
WANTED = ('category', 'budget', 'campus')
VISION = ('title', 'category', 'description', 'tags')
LABEL = dict(title='标题', description='描述', category='类目', price='价格', campus='校区',
             condition_grade='成色', tags='标签', budget='预算', keywords='必需项',
             excluded_keywords='排除项', preferences='偏好')
ENTRY = {'intent': '代蹲', 'wanted': '求购'}


class Empty(StrictModel):
    pass


# One idempotent event per generation and field, including partial applications.
CLIENT_EVENTS = {('vision_draft', f'{phase}_{field}'): Empty
                 for phase in ('shown', 'applied') for field in VISION}


def lookup(db, actor, node, name, attempt):
    return db.scalar(select(TelemetryEvent).where(
        TelemetryEvent.actor_id == actor, TelemetryEvent.node == node,
        TelemetryEvent.event == name, TelemetryEvent.attempt_id == attempt))


def uuid_string(value):
    try:
        return str(UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def normalized(field, value):
    if value is None or value == '':
        return ''
    if field in ('price', 'budget'):
        return str(int(Decimal(str(value)) * 100))
    if isinstance(value, list):
        terms = sorted({unicodedata.normalize('NFKC', term).strip().casefold() for term in value if term.strip()})
        return json.dumps(terms, ensure_ascii=False) if terms else ''
    return unicodedata.normalize('NFKC', str(value)).strip()


def fingerprint(secret, field, value):
    value = normalized(field, value)
    if not value:
        return None
    return hmac.new(UUID(secret).bytes, (field + '\0' + value).encode(), hashlib.sha256).hexdigest()


def receipt_id(secret):
    # Analytics stores only the identifier. The private editing form/draft holds the comparison key.
    return str(UUID(bytes=hashlib.sha256(UUID(secret).bytes).digest()[:16]))


def begin_item(db, actor, headers, variant):
    attempt = uuid_string(headers.get('x-yandu-attempt'))
    if attempt:
        record_event(db, actor, 'item_parse', 'started', attempt, variant, {})
        variant = lookup(db, actor, 'item_parse', 'started', attempt).variant
    return attempt, variant


def issue(db, actor, node, variant, parsed, entry, attempt=None, *, mode=None):
    fields = ITEM if node == 'item_parse' else WANTED if entry == 'wanted' else INTENT
    secret = str(uuid4())
    values = parsed.model_dump()
    if entry == 'intent':
        values['budget'] = values.get('max_price')
    if entry != 'item' and values.get('campus') == '不限校区':
        values['campus'] = None
    baseline = {f: fingerprint(secret, f, values.get(f)) for f in fields}
    record_event(db, actor, node, 'generated', receipt_id(secret), variant,
                 {'entry': entry, 'attempt': attempt, 'baseline': baseline, 'mode': mode})
    return secret


def change(before, after):
    if before == after:
        return 'same'
    return 'added' if before is None else 'removed' if after is None else 'replaced'


def confirm(db, actor, headers, entry, values):
    secret = uuid_string(headers.get('x-yandu-generation'))
    if not secret:
        return
    row = lookup(db, actor, 'intent_parse', 'generated', receipt_id(secret))
    if not row or row.data['entry'] != entry:
        return
    statuses = {}
    # If the parser omitted a wanted value the UI keeps the existing form entry.
    # Those editable fields use the comparison to what was actually shown in the form.
    preserved = header_object(headers, 'x-yandu-preserved')
    for field, before in row.data['baseline'].items():
        value = values.get(field)
        after = fingerprint(secret, field, None if field == 'campus' and value == '不限校区' else value)
        status = change(before, after)
        if entry == 'wanted' and field in ('category', 'budget') and before is None:
            supplied = preserved.get(field)
            if supplied in ('same', 'replaced', 'removed'):
                status = supplied
        statuses[field] = status
    record_event(db, actor, 'intent_parse', 'confirmed', row.attempt_id, row.variant,
                 {'entry': entry, 'fields': statuses, 'mode': row.data.get('mode')})


def header_object(headers, name):
    raw = headers.get(name, '')
    if not raw or len(raw) > 1800:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (ValueError, RecursionError):
        return {}


def source_context(headers, fallback=None):
    attempt = uuid_string(headers.get('x-yandu-attempt'))
    if not attempt:
        return fallback
    def validated(name):
        supplied = header_object(headers, name)
        return {f: secret for f in ITEM if (secret := uuid_string(supplied.get(f)))}

    return {'attempt': attempt, 'sources': validated('x-yandu-sources'), 'blanks': validated('x-yandu-blanks')}


def batch_attempts(db, actor, headers, variant, count):
    batch = uuid_string(headers.get('x-yandu-attempt'))
    if not batch:
        return [(None, variant)] * count
    return [begin_item(db, actor, {'x-yandu-attempt': str(uuid5(UUID(batch), str(index)))}, variant)
            for index in range(count)]


def batch_context(db, actor, attempt, variant, parsed):
    if not attempt:
        return None
    secret = issue(db, actor, 'item_parse', variant, parsed, 'item', attempt)
    values = parsed.model_dump()
    return {'attempt': attempt,
            'sources': {f: secret for f in ITEM if normalized(f, values.get(f))},
            'blanks': {f: secret for f in ITEM if not normalized(f, values.get(f))}}


def published(db, actor, context, values):
    if not context:
        return
    attempt = context['attempt']
    start = lookup(db, actor, 'item_parse', 'started', attempt)
    if not start:
        return
    sources, blanks = context['sources'], context['blanks']
    rows = {}
    changes, supplemented = {}, []
    for field in ITEM:
        secret = uuid_string(sources.get(field) or blanks.get(field))
        if not secret:
            continue
        if secret not in rows:
            rows[secret] = lookup(db, actor, 'item_parse', 'generated', receipt_id(secret))
        row = rows[secret]
        if not row or row.data.get('attempt') != attempt:
            continue
        before = row.data['baseline'].get(field)
        after = fingerprint(secret, field, values.get(field))
        if before is not None and sources.get(field) == secret:
            changes[field] = change(before, after)
        elif before is None and blanks.get(field) == secret and after is not None:
            supplemented.append(field)
    record_event(db, actor, 'item_parse', 'published', attempt, start.variant,
                 {'fields': changes, 'supplemented': supplemented})


def summary(db, since, until, *, include_demo=False):
    nodes = ('intent_parse', 'item_parse')
    rows = db.scalars(select(TelemetryEvent).where(
        metrics_actor_scope(TelemetryEvent.actor_id, include_demo),
        TelemetryEvent.node.in_(nodes), TelemetryEvent.created_at >= since,
        TelemetryEvent.created_at < until, TelemetryEvent.event != 'generated')).all()
    out = []
    # Anchor observations to the provider result, even if experiments changed after generation.
    shown, gen, applied = (aliased(TelemetryEvent) for _ in range(3))
    vision_counts = defaultdict(lambda: [0, 0])
    for field in VISION:
        found = db.execute(select(gen.variant, gen.data, applied.id)
            .select_from(shown)
            .join(gen, and_(gen.node == shown.node, gen.actor_id == shown.actor_id,
                            gen.attempt_id == shown.attempt_id, gen.event == 'generated'))
            .outerjoin(applied, and_(applied.node == shown.node, applied.actor_id == shown.actor_id,
                                     applied.attempt_id == shown.attempt_id, applied.event == f'applied_{field}',
                                     applied.created_at < until))
            .where(metrics_actor_scope(shown.actor_id, include_demo),
                   shown.node == 'vision_draft', shown.event == f'shown_{field}',
                   shown.created_at >= since, shown.created_at < until))
        for version, payload, application in found:
            if field in payload['fields']:
                counts = vision_counts[version, field]
                counts[0] += int(application is not None)
                counts[1] += 1
    for variant in ('A', 'B'):
        by = defaultdict(list)
        for row in rows:
            if row.variant == variant:
                by[row.node, row.event].append(row)

        def add(module, metric, n, d, unit='%', value=None, **extra):
            out.append(dict(module=module, metric=metric, variant=variant, numerator=n, denominator=d,
                            unit=unit, value=(round(100 * n / d, 2) if d else None) if unit == '%' else value, **extra))

        for entry, fields in (('wanted', WANTED), ('intent', INTENT)):
            confirmed = [r.data['fields'] for r in by['intent_parse', 'confirmed'] if r.data['entry'] == entry]
            for f in fields:
                changes = {k: sum(s.get(f) == k for s in confirmed) for k in ('added', 'removed', 'replaced')}
                add('需求理解', f'{ENTRY[entry]} · {LABEL[f]}改动率', sum(changes.values()),
                    sum(f in s for s in confirmed), **changes)
            changed = sum(any(v != 'same' for v in s.values()) for s in confirmed)
            add('需求理解', f'{ENTRY[entry]} · 确认前关键条件改动率', changed, len(confirmed))
        published_rows = by['item_parse', 'published']
        for f in ITEM:
            observed = [r.data['fields'][f] for r in published_rows if f in r.data['fields']]
            add('文字生成商品草稿', f'{LABEL[f]}修改率', sum(v != 'same' for v in observed), len(observed),
                supplemented=sum(f in r.data['supplemented'] for r in published_rows))
        finishes = {(r.actor_id, r.attempt_id): r.created_at for r in published_rows}
        durations, mature, mature_published = [], 0, 0
        for start in by['item_parse', 'started']:
            end = finishes.get((start.actor_id, start.attempt_id))
            within = end is not None and start.created_at <= end <= start.created_at + timedelta(hours=24)
            if within:
                durations.append((end - start.created_at).total_seconds())
            if start.created_at + timedelta(hours=24) <= until:
                mature += 1
                mature_published += int(within)
        add('文字生成商品草稿', '从识别到发布用时（24 小时内中位数）', None, len(durations), '秒',
            round(median(durations), 2) if durations else None, matured=mature, matured_published=mature_published)
        for f in VISION:
            n, d = vision_counts[variant, f]
            add('单件识图', f'{LABEL[f]}建议应用率', n, d)
    return out
