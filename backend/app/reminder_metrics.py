from collections import Counter
from datetime import timedelta

from sqlalchemy import and_, select
from sqlalchemy.orm import aliased

from .models import TelemetryEvent
from .telemetry import metrics_actor_scope, record_event


def record_notice_open(db, notice):
    delivery = db.scalar(select(TelemetryEvent.variant).where(
        TelemetryEvent.actor_id == notice.buyer_id, TelemetryEvent.node == 'candidate_review',
        TelemetryEvent.event == 'delivered', TelemetryEvent.attempt_id == notice.id))
    if delivery is not None:
        record_event(db, notice.buyer_id, 'candidate_review', 'opened', notice.id, delivery, {})


def summary(db, since, until, *, include_demo=False):
    sent, opened = aliased(TelemetryEvent), aliased(TelemetryEvent)
    rows = db.execute(select(sent.variant, sent.created_at, opened.created_at)
        .outerjoin(opened, and_(opened.actor_id == sent.actor_id, opened.node == sent.node,
                               opened.attempt_id == sent.attempt_id, opened.event == 'opened'))
        .where(metrics_actor_scope(sent.actor_id, include_demo),
               sent.node == 'candidate_review', sent.event == 'delivered',
               sent.created_at >= since, sent.created_at <= until - timedelta(days=1))
        .execution_options(yield_per=1000))
    delivered, clicked = Counter(), Counter()
    for variant, sent_at, opened_at in rows:
        delivered[variant] += 1
        if opened_at is not None and sent_at <= opened_at < sent_at + timedelta(days=1):
            clicked[variant] += 1
    return [dict(module='候选商品精筛', metric='提醒点击率（24 小时）', variant=variant,
                 numerator=clicked[variant], denominator=delivered[variant], unit='%',
                 value=round(100 * clicked[variant] / delivered[variant], 2) if delivered[variant] else None)
            for variant in sorted({'A', 'B'} | set(delivered))]
