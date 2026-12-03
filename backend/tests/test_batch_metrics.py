import json
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select

from app.batch_metrics import summary
from app.models import TelemetryEvent, now
from app.vision import BATCH_DEDUP_PROMPT, BATCH_PROMPT, SUBJECT_FIRST_PROMPT, SYSTEM_PROMPT
from conftest import login, photo
from test_draft_batches import batch_answer, candidate, import_payload, reply
from test_vision import provider


def test_seller_variant_serves_the_matching_prompt_and_isolates_cache(client, app, provider, monkeypatch):
    login(client)
    variant = 'A'
    monkeypatch.setattr('app.vision.experiment_variant', lambda *_: variant)
    payload = {'images': [photo(client)]}
    for path, baseline, treatment in (
        ('vision-draft', SYSTEM_PROMPT, SUBJECT_FIRST_PROMPT),
        ('vision-batch', BATCH_PROMPT, BATCH_DEDUP_PROMPT),
    ):
        for variant, prompt in (('A', baseline), ('B', treatment)):
            requests, _ = provider
            if path == 'vision-batch':
                reply(provider, batch_answer())
            before = len(requests)
            for _ in range(2):
                response = client.post(f'/api/v1/items/{path}', json=payload)
                assert response.status_code == 200, response.text
                assert response.headers['X-Yandu-AI-Variant'] == variant
            assert len(requests) == before + 1
            assert json.loads(requests[-1].content)['messages'][0]['content'] == prompt
        # A lost response may be retried after the experiment setting changes.
        attempt = {**payload, 'attempt_id': str(uuid4())}
        assert client.post(f'/api/v1/items/{path}', json=attempt).headers['X-Yandu-AI-Variant'] == 'B'
        variant = 'A'
        assert client.post(f'/api/v1/items/{path}', json=attempt).headers['X-Yandu-AI-Variant'] == 'B'


def test_completed_review_metrics_and_coverage(client, app, provider):
    login(client)
    photo_url = photo(client)
    settings = app.state.settings
    settings.ai_experiments = ''
    # The same photo request is cached, but each newly displayed batch is its own observation.
    answer = batch_answer()
    answer['items'] *= 3
    reply(provider, answer)
    cards = [1, 2, 3]

    def emit(attempt, event, data):
        return client.post('/api/v1/telemetry/events', json={
            'node': 'vision_batch', 'event': event, 'attempt_id': attempt, 'data': data})

    def start(display=True):
        attempt = str(uuid4())
        response = client.post('/api/v1/items/vision-batch', json={'images': [photo_url], 'attempt_id': attempt})
        assert response.status_code == 200, response.text
        if display:
            assert emit(attempt, 'shown', {'initial_cards': cards}).status_code == 200
        return attempt

    def progress(operations, saved):
        return {'initial_cards': cards, 'operations': operations, 'saved_cards': saved, 'saved_count': len(saved)}

    adjusted = start()
    ops = [{'kind': 'merge', 'cards': [1, 2], 'result': 4}, {'kind': 'remove', 'card': 3}]
    body = {**import_payload(candidate()), 'review': {'attempt_id': adjusted, **progress(ops, [4])}}
    for _ in range(2):
        assert client.post('/api/v1/item-drafts/import-vision', json=body).status_code == 201
    empty, ordinary, abandoned = start(), start(), start()
    all_removed = [{'kind': 'remove', 'card': card} for card in cards]
    assert emit(empty, 'completed', progress(all_removed, [])).status_code == 200
    assert emit(ordinary, 'completed', progress([], cards)).status_code == 200
    assert emit(abandoned, 'canceled', {**progress(ops[:1], []), 'reason': 'regenerated'}).status_code == 200
    start()
    assert emit(start(display=False), 'completed', progress(all_removed, [])).status_code == 200
    # Replaying a card action that refers to an already-merged card is invalid.
    invalid = progress([ops[0], {'kind': 'remove', 'card': 1}], [3, 4])
    assert emit(adjusted, 'completed', invalid).status_code == 422
    assert len(provider[0]) == 1
    with app.state.session_factory() as db:
        assert len(db.scalars(select(TelemetryEvent).where(TelemetryEvent.event == 'completed',
                                                         TelemetryEvent.attempt_id == adjusted)).all()) == 1
        report = summary(db, now() - timedelta(days=1), now(), include_demo=True)
    a = {row['metric']: row for row in report if row['variant'] == 'A'}
    changed = a['发生合并或移除的已核对批次占比']
    assert (changed['numerator'], changed['denominator'], changed['value']) == (2, 3, 66.67)
    assert a['每个已核对批次的平均合并操作次数']['value'] == 0.33
    assert a['每个已核对批次的平均移除卡数']['value'] == 1.33
    assert a['明确中途退出的批次']['value'] == a['尚未观测到结束的批次']['value'] == 1
    assert a['已展示批次']['value'] == 5
    assert a['明确核对后保存 0 件的批次']['value'] == 1
    assert a['完成核对且有保存的批次']['value'] == 2
    assert all(row['value'] is None for row in report if row['variant'] == 'B' and row['unit'] != '批')
