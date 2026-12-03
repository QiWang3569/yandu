"""Shared keys and immutable observations for AI product metrics."""
import hashlib

from sqlalchemy import true
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .models import TelemetryEvent


def metrics_actor_scope(actor_id, include_demo):
    return true() if include_demo else actor_id.not_like('demo-%')


def experiment_variant(settings, node: str, subject_id: str) -> str:
    if node not in {name.strip() for name in settings.ai_experiments.split(',')}:
        return 'A'
    bucket = hashlib.sha256(f'{node}:{subject_id}'.encode()).digest()[0]
    return 'A' if bucket < 128 else 'B'


def record_event(db, actor_id, node, event, attempt_id, variant, data, *, created_at=None):
    """Use the caller's transaction. A retried event retains its first timestamp and payload."""
    insert = pg_insert if db.get_bind().dialect.name == 'postgresql' else sqlite_insert
    values = dict(actor_id=actor_id, node=node, event=event, attempt_id=attempt_id,
                  variant=variant, data=data)
    if created_at is not None:
        values['created_at'] = created_at
    db.execute(insert(TelemetryEvent).values(**values).on_conflict_do_nothing(
        index_elements=['actor_id', 'node', 'event', 'attempt_id']))
