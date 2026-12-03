from datetime import timedelta, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import AwareDatetime, Field, ValidationError
from sqlalchemy import select

from . import batch_metrics, draft_metrics, recall_telemetry, reminder_metrics
from .models import TelemetryEvent, now
from .schemas import StrictModel
from .telemetry import record_event
from .telemetry_audit import audit_csv


class ClientEvent(StrictModel):
    node: str = Field(min_length=1, max_length=32)
    event: str = Field(min_length=1, max_length=40)
    attempt_id: UUID
    data: dict = Field(max_length=20)


def report_window(days, start_at):
    until = now()
    since = start_at.astimezone(timezone.utc).replace(tzinfo=None) if start_at else until - timedelta(days=days)
    if not until - timedelta(days=90) <= since < until:
        raise HTTPException(422, '开始时间须在过去 90 天内')
    return since, until


def register_telemetry(app, get_db, require_user, require_admin):
    client_events = {**draft_metrics.CLIENT_EVENTS, **batch_metrics.CLIENT_EVENTS}

    @app.post('/api/v1/telemetry/events')
    def collect(body: ClientEvent, db=Depends(get_db), user=Depends(require_user)):
        schema = client_events.get((body.node, body.event))
        if schema is None:
            raise HTTPException(422, '未知的遥测事件')
        try:
            data = schema.model_validate(body.data).model_dump(mode='json')
        except ValidationError:
            raise HTTPException(422, '事件字段不符合要求') from None
        attempt = str(body.attempt_id)
        generation = db.scalar(select(TelemetryEvent).where(
            TelemetryEvent.actor_id == user.id, TelemetryEvent.node == body.node,
            TelemetryEvent.event == 'generated', TelemetryEvent.attempt_id == attempt))
        if generation is None:
            raise HTTPException(422, '找不到对应的识图结果')
        if body.node == 'vision_batch' and len(data['initial_cards']) != generation.data['candidate_count']:
            raise HTTPException(422, '初始卡数与识图结果不符')
        if body.node == 'vision_draft' and body.event.split('_', 1)[1] not in generation.data['fields']:
            raise HTTPException(422, '该字段没有识图建议')
        record_event(db, user.id, body.node, body.event, attempt, generation.variant, data)
        db.commit()
        return {'ok': True}

    @app.get('/api/v1/admin/analytics/ai-telemetry')
    def report(days: int = Query(30, ge=1, le=90), start_at: AwareDatetime | None = None,
               db=Depends(get_db), user=Depends(require_admin)):
        since, until = report_window(days, start_at)
        rows = []
        for module in (draft_metrics, batch_metrics, reminder_metrics, recall_telemetry):
            rows.extend(module.summary(db, since, until, include_demo=app.state.settings.demo_mode))
        return {'since': since.isoformat() + 'Z', 'until': until.isoformat() + 'Z', 'metrics': rows}

    @app.get('/api/v1/admin/analytics/ai-audit.csv')
    def sample(days: int = Query(30, ge=1, le=90), tasks: int = Query(3, ge=1, le=20), start_at: AwareDatetime | None = None,
               db=Depends(get_db), user=Depends(require_admin)):
        since, until = report_window(days, start_at)
        content = audit_csv(db, since, until, tasks, include_demo=app.state.settings.demo_mode)
        return Response(content, media_type='text/csv',
                        headers={'Content-Disposition': 'attachment; filename="ai-recall-review.csv"',
                                 'Cache-Control': 'no-store'})
