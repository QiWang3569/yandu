"""Frozen inventories, buyer-selected positives and paired keyword/vector recall."""
import hashlib
import math
from collections import Counter
from copy import copy
from datetime import datetime, timedelta

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, JSON, String, UniqueConstraint, func, or_, select, true
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Mapped, defer, load_only, mapped_column

from .models import ActionLog, Base, Intent, Item, MatchJob, Wanted, now, uid
from .search import item_snapshot, matches_hard_constraints
from .services import embed, keyword_coverage
from .telemetry import metrics_actor_scope


class RecallRound(Base):
    __tablename__ = 'recall_rounds'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    intent_id: Mapped[str] = mapped_column(ForeignKey('buyer_intents.id'))
    condition_version: Mapped[str] = mapped_column(String(36))
    job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    scoped_item_id: Mapped[str | None] = mapped_column(String(36))
    spec: Mapped[dict] = mapped_column(JSON)
    inventory: Mapped[list] = mapped_column(JSON)
    candidate_limit: Mapped[int] = mapped_column(Integer)
    threshold: Mapped[float] = mapped_column(Float)
    served_ids: Mapped[list] = mapped_column(JSON)
    keyword_ids: Mapped[list] = mapped_column(JSON)
    vector_ids: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    review_verdicts: Mapped[dict] = mapped_column(JSON, default=dict)
    review_status: Mapped[str] = mapped_column(String(20), default='pending')
    review_variant: Mapped[str] = mapped_column(String(20), default='local')
    shadow_model: Mapped[str] = mapped_column(String(100))
    shadow_status: Mapped[str] = mapped_column(String(24))
    shadow_attempts: Mapped[int] = mapped_column(Integer, default=0)
    shadow_next_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (Index('idx_recall_round_scope', 'intent_id', 'condition_version', 'captured_at'),
                      Index('idx_recall_shadow_work', 'shadow_status', 'shadow_next_at'))


class RecallSelection(Base):
    __tablename__ = 'recall_selections'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    intent_id: Mapped[str] = mapped_column(ForeignKey('buyer_intents.id'))
    condition_version: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(ForeignKey('items.id'))
    round_id: Mapped[str | None] = mapped_column(ForeignKey('recall_rounds.id'))
    status: Mapped[str] = mapped_column(String(24))
    source: Mapped[str] = mapped_column(String(20))
    selected_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    __table_args__ = (UniqueConstraint('intent_id', 'condition_version', 'item_id'),)


class RecallEmbedding(Base):
    __tablename__ = 'recall_embedding_cache'
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    vector: Mapped[list] = mapped_column(JSON)


def rank(scored, limit):
    return [item['id'] for item, _ in sorted(scored, key=lambda pair: (-pair[1], pair[0]['price_cents'], pair[0]['id']))[:limit]]


def freeze_round(db, intent, spec, settings, scoped_item_id, excluded, candidates, limit):
    query = select(Item).where(Item.status == 'ACTIVE', Item.seller_id != intent.buyer_id)
    if not settings.demo_mode:
        query = query.where(Item.seller_id.not_like('demo-%'))
    if scoped_item_id:
        query = query.where(Item.id == scoped_item_id)
    vector_live = settings.embedding_mode == 'remote'
    vectors_complete = intent.embedding is not None
    query = query.options(defer(Item.embedding)).order_by(Item.id)
    if vector_live:
        present = Item.embedding.is_not(None)
        if db.get_bind().dialect.name == 'sqlite':
            present = func.json_type(Item.embedding) == 'array'
        items = db.execute(query.add_columns(present))
    else:
        items = ((item, False) for item in db.scalars(query))
    inventory, keyword_scores = [], []
    for item, has_vector in items:
        eligible = matches_hard_constraints(item, intent)
        snapshot = dict(item_snapshot(item), category=item.category, status=item.status, eligible=eligible,
                        previously_notified=item.id in excluded)
        inventory.append(snapshot)
        if eligible and item.id not in excluded:
            if vector_live and (not has_vector or item.embedding_model != intent.embedding_model):
                vectors_complete = False
            score = keyword_coverage(intent.keywords, item)[1] if intent.keywords else 0.0
            if score >= settings.threshold or settings.ai_mode == 'remote':
                keyword_scores.append((snapshot, score))
    served = [item['id'] for item, score in candidates]
    vector_ids = served if vector_live and vectors_complete else None
    if vector_ids is not None:
        shadow_status = 'done'
    elif settings.recall_shadow_enabled:
        shadow_status = 'pending' if settings.embedding_key else 'unconfigured'
    else:
        shadow_status = 'incomplete' if vector_live else 'disabled'
    return RecallRound(intent_id=intent.id, condition_version=intent.condition_version, captured_at=now(),
                       scoped_item_id=scoped_item_id, spec=spec, inventory=inventory, candidate_limit=limit,
                       threshold=settings.threshold, served_ids=served,
                       keyword_ids=rank(keyword_scores, limit) if vector_live else served,
                       vector_ids=vector_ids, shadow_model=settings.embedding_model, shadow_status=shadow_status)


def record_selection(db, intent, item_id, source):
    previous = db.scalar(select(RecallSelection.id).where(RecallSelection.intent_id == intent.id,
                         RecallSelection.condition_version == intent.condition_version, RecallSelection.item_id == item_id))
    if previous:
        return
    selected_at = now()
    rounds = db.scalars(select(RecallRound).where(RecallRound.intent_id == intent.id,
                       RecallRound.condition_version == intent.condition_version, RecallRound.completed_at <= selected_at,
                       or_(RecallRound.scoped_item_id.is_(None), RecallRound.scoped_item_id == item_id))
                       .options(load_only(RecallRound.id, RecallRound.inventory, RecallRound.captured_at))
                       .order_by(RecallRound.captured_at, RecallRound.id).execution_options(yield_per=1))
    chosen, status = None, 'missing_round'
    for batch in rounds:
        row = next((row for row in batch.inventory if row['id'] == item_id), None)
        if row is None:
            continue
        if not row['eligible']:
            status = 'ineligible'
        elif not row['previously_notified']:
            chosen, status = batch.id, 'eligible'
            break
        else:
            status = 'missing_round'
    if intent.condition_version == 'initial':
        # Legacy rounds only have job logs. An earlier opportunity with no snapshot prevents
        # a later run from becoming the reference round for a pre-existing item.
        recorded_jobs = select(RecallRound.job_id).where(RecallRound.intent_id == intent.id, RecallRound.job_id.is_not(None))
        old_job = db.scalar(select(MatchJob.id).where(
            MatchJob.status == 'DONE', MatchJob.created_at >= db.get(Item, item_id).created_at,
            MatchJob.created_at < (db.get(RecallRound, chosen).captured_at if chosen else selected_at),
            MatchJob.id.not_in(recorded_jobs),
            or_((MatchJob.kind == 'intent') & (MatchJob.target_id == intent.id) &
                (MatchJob.item_id.is_(None) | (MatchJob.item_id == item_id)),
                (MatchJob.kind == 'item') & (MatchJob.target_id == item_id) & (MatchJob.created_at >= intent.created_at)),
        ).limit(1))
        if old_job:
            chosen, status = None, 'missing_round'
    db.add(RecallSelection(intent_id=intent.id, condition_version=intent.condition_version, item_id=item_id,
                           round_id=chosen, status=status, source=source, selected_at=selected_at))


def _cached_vector(factory, settings, model, content, *, item_id=None, intent_id=None):
    key = hashlib.sha256(f'{settings.embedding_url}\0{model}\0{content}'.encode()).hexdigest()
    with factory() as db:
        cached = db.get(RecallEmbedding, key)
        if cached is not None:
            return cached.vector
        if item_id:
            saved = db.execute(select(Item.title, Item.description, Item.tags, Item.embedding).where(
                Item.id == item_id, Item.embedding_model == model)).first()
            saved_text = saved.title + ' ' + saved.description + ' ' + ' '.join(saved.tags) if saved else None
        else:
            saved = db.execute(select(Intent.keywords, Intent.embedding).where(
                Intent.id == intent_id, Intent.embedding_model == model)).first()
            saved_text = ' '.join(saved.keywords) if saved else None
        if saved_text == content and saved.embedding is not None and any(saved.embedding):
            return [float(value) for value in saved.embedding]
    # The serving configuration stays in keyword mode. Only this background request needs a vector.
    vector_settings = copy(settings)
    vector_settings.embedding_mode, vector_settings.embedding_model = 'remote', model
    vector = embed(content, vector_settings)
    if not vector or not all(math.isfinite(x) for x in vector) or not any(vector):
        raise ValueError('invalid embedding')
    with factory.begin() as db:
        if db.get(RecallEmbedding, key) is None:
            db.add(RecallEmbedding(key=key, vector=vector))
    return vector


def run_shadow(factory, settings, round_id, stopping):
    with factory() as db:
        batch = db.get(RecallRound, round_id)
        if not batch or batch.shadow_status != 'pending' or not batch.completed_at:
            return
        model, keywords = batch.shadow_model, batch.spec['keywords']
        intent_id, limit, threshold = batch.intent_id, batch.candidate_limit, batch.threshold
        inventory = [row for row in batch.inventory if row['eligible'] and not row['previously_notified']]
    try:
        scored = []
        if inventory:
            query_vector = _cached_vector(factory, settings, model, ' '.join(keywords), intent_id=intent_id)
            query_norm = math.sqrt(sum(x*x for x in query_vector))
            for row in inventory:
                if stopping.is_set():
                    return
                content = row['title'] + ' ' + row['description'] + ' ' + ' '.join(row['tags'])
                vector = _cached_vector(factory, settings, model, content, item_id=row['id'])
                if len(vector) != len(query_vector):
                    raise ValueError('incompatible embeddings')
                score = sum(x*y for x, y in zip(query_vector, vector)) / (query_norm * math.sqrt(sum(x*x for x in vector)))
                if score >= threshold:
                    scored.append((row, score))
        ids = rank(scored, limit)
    except Exception:
        # Never store provider response text. Partial inventories cannot form a paired sample.
        with factory.begin() as db:
            batch = db.get(RecallRound, round_id)
            batch.shadow_attempts += 1
            batch.shadow_status = 'failed' if batch.shadow_attempts >= settings.match_attempts else 'pending'
            batch.shadow_next_at = now() + timedelta(seconds=2 ** batch.shadow_attempts)
        return
    with factory.begin() as db:
        batch = db.get(RecallRound, round_id)
        batch.vector_ids, batch.shadow_status = ids, 'done'


def shadow_loop(factory, settings, stopping):
    while not stopping.is_set():
        try:
            with factory() as db:
                next_id = db.scalar(select(RecallRound.id).where(RecallRound.shadow_status == 'pending',
                                    RecallRound.completed_at.is_not(None), RecallRound.shadow_next_at <= now())
                                    .order_by(RecallRound.captured_at).limit(1))
            if next_id is None:
                stopping.wait(1)
            else:
                run_shadow(factory, settings, next_id, stopping)
        except SQLAlchemyError:
            # A transient database outage leaves the frozen round eligible for a retry.
            stopping.wait(2)


def metrics_intent_scope(intent_id, include_demo):
    if include_demo:
        return true()
    return select(Intent.id).where(Intent.id == intent_id, Intent.buyer_id.not_like('demo-%')).exists()


def summary(db, since, until, *, include_demo=False):
    pairs = db.execute(select(RecallSelection, RecallRound).outerjoin(RecallRound, RecallRound.id == RecallSelection.round_id)
                       .options(load_only(RecallRound.id, RecallRound.served_ids, RecallRound.keyword_ids,
                                          RecallRound.vector_ids, RecallRound.shadow_status))
                       .where(metrics_intent_scope(RecallSelection.intent_id, include_demo),
                              RecallSelection.selected_at >= since, RecallSelection.selected_at < until)).all()
    counts = Counter()
    for pair, batch in pairs:
        if pair.status != 'eligible' or batch is None:
            counts[pair.status] += 1
            continue
        counts['served_count'] += 1
        counts['served_miss'] += pair.item_id not in batch.served_ids
        if batch.vector_ids is None:
            counts['shadow_' + batch.shadow_status] += 1
        else:
            counts['paired'] += 1
            counts['keyword_miss'] += pair.item_id not in batch.keyword_ids
            counts['vector_miss'] += pair.item_id not in batch.vector_ids

    closed_events = db.execute(select(ActionLog.action, ActionLog.target_id, ActionLog.detail)
                               .where(metrics_actor_scope(ActionLog.actor_id, include_demo),
                                      ActionLog.action.in_(['intent.fulfilled', 'intent.complete', 'wanted.complete']),
                                      ActionLog.created_at >= since, ActionLog.created_at < until)).all()
    wanted_ids = {event.target_id for event in closed_events if event.action == 'wanted.complete'}
    wanted_intents = dict(db.execute(select(Wanted.id, Wanted.intent_id).where(Wanted.id.in_(wanted_ids))).all()) if wanted_ids else {}
    closed = {wanted_intents.get(event.target_id) if event.action == 'wanted.complete' else event.target_id for event in closed_events}
    closed.discard(None)
    linked = {event.target_id for event in closed_events if event.action == 'intent.fulfilled' and event.detail}
    # Pre-instrumentation confirmations still count towards coverage; no reconstructed candidate list.
    known = set(db.execute(select(RecallSelection.intent_id, RecallSelection.item_id)
                          .where(RecallSelection.intent_id.in_(linked))).all()) if linked else set()
    legacy = {(event.target_id, event.detail) for event in closed_events if event.action == 'intent.fulfilled'
              and event.detail and (event.target_id, event.detail) not in known}
    counts['missing_round'] += len(legacy)

    def row(metric, variant, numerator, denominator=None):
        pct = None if not denominator else round(100 * numerator / denominator, 1)
        return dict(module='向量召回', metric=metric, variant=variant, numerator=numerator, denominator=denominator,
                    value=numerator if denominator is None else pct, unit='个' if denominator is None else '%')

    rows = [row('已选商品中未进入候选的占比', variant, counts[key], counts['paired'])
            for variant, key in [('关键词', 'keyword_miss'), ('向量', 'vector_miss')]]
    for key, label in [('missing_round', '已选配对缺少可比轮次或快照'), ('ineligible', '已选配对不满足当轮硬条件'),
                       ('shadow_disabled', '已选配对未开启向量影子'), ('shadow_pending', '已选配对等待向量影子'),
                       ('shadow_failed', '已选配对向量影子计算失败'), ('shadow_incomplete', '已选配对库存向量不完整'),
                       ('shadow_unconfigured', '已选配对未配置向量服务')]:
        rows.append(row(label, '全部', counts[key]))
    rows.insert(0, row('已选商品中未进入候选的占比', '线上全部可核配对', counts['served_miss'], counts['served_count']))
    rows.append(row('结束任务中明确关联商品的占比', '全部', len(linked), len(closed)))
    failed = db.scalar(select(func.count(RecallRound.id)).where(
        metrics_intent_scope(RecallRound.intent_id, include_demo),
        RecallRound.review_status.in_(['failed', 'interrupted']),
        RecallRound.captured_at >= since, RecallRound.captured_at < until))
    if failed:
        rows.append(dict(module='候选商品精筛', metric='精筛失败轮次', variant='全部', numerator=failed,
                         denominator=None, value=failed, unit='轮'))
    return rows
