import json
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select

from app import draft_metrics, services
from app.config import Settings
from app.models import TelemetryEvent, now
from app.telemetry import record_event
from conftest import login


def get_metrics(app):
    with app.state.session_factory() as db:
        return draft_metrics.summary(db, now() - timedelta(days=2), now() + timedelta(seconds=1), include_demo=True)


def metric(rows, name, version='A'):
    return next(row for row in rows if row['metric'] == name and row['variant'] == version)


def test_real_intent_confirmations_only_and_blind_field_comparison(client, app):
    login(client)
    raw = {'raw_query': '万柳300以内无线鼠标，别要游戏鼠标'}
    issued = client.post('/api/v1/intents/parse', json=raw, headers={'X-Yandu-Confirmation': '1'}).json()
    modified = dict(issued['parsed'], max_price='350.00', excluded_keywords=[],
                    keywords=list(reversed(issued['parsed']['keywords'])))
    headers = {'X-Yandu-Generation': issued['generation']}
    bad = client.post('/api/v1/intents/', headers=headers, json={**raw, 'parsed': {**modified, 'keywords': []}})
    assert bad.status_code == 422
    assert metric(get_metrics(app), '代蹲 · 确认前关键条件改动率')['denominator'] == 0
    response = client.post('/api/v1/intents/', headers=headers, json={**raw, 'parsed': modified})
    assert response.status_code == 201, response.text
    # Another save from the same parse does not add a second confirmation.
    saved = response.json()['intent']['id']
    assert client.patch(f'/api/v1/intents/{saved}/details', headers=headers,
                        json={**raw, 'parsed': modified}).status_code == 200
    rows = get_metrics(app)
    assert metric(rows, '代蹲 · 预算改动率')['replaced'] == 1
    assert metric(rows, '代蹲 · 必需项改动率')['value'] == 0
    assert metric(rows, '代蹲 · 确认前关键条件改动率')['denominator'] == 1
    assert metric(rows, '求购 · 确认前关键条件改动率')['denominator'] == 0
    with app.state.session_factory() as db:
        gen = db.scalar(select(TelemetryEvent).where(TelemetryEvent.node == 'intent_parse',
                                                     TelemetryEvent.event == 'generated'))
        assert issued['generation'] not in str(gen.data) and gen.attempt_id != issued['generation']
        assert '鼠标' not in str(gen.data) and '万柳' not in str(gen.data)


def test_wanted_only_fields_displayed_and_preserved_defaults(client, app):
    login(client)
    out = client.post('/api/v1/wanted/parse', headers={'X-Yandu-Confirmation': '1'},
                      json={'raw': '求收无线鼠标'}).json()
    base = out['parsed']
    assert base['budget'] is None
    body = {k: base[k] for k in ['title', 'description', 'category', 'campus']}
    response = client.post('/api/v1/wanted/', json={**body, 'budget': 20}, headers={
        'X-Yandu-Generation': out['generation'], 'X-Yandu-Preserved': '{"budget":"same"}'})
    assert response.status_code == 201, response.text
    assert metric(get_metrics(app), '求购 · 预算改动率')['value'] == 0


def test_text_publish_with_two_generations_failed_submit_and_privacy(client, app):
    login(client, 'seller')
    attempt = str(uuid4())
    ahead = {'X-Yandu-Attempt': attempt}
    first = client.post('/api/v1/items/parse', json={'raw': '万柳卖无线鼠标，30元'}, headers=ahead).json()
    second = client.post('/api/v1/items/parse', json={'raw': '九成新静音鼠标'}, headers=ahead).json()
    sources = {'price': first['generation'], 'condition_grade': second['generation']}
    headers = {**ahead, 'X-Yandu-Sources': json.dumps(sources)}
    item = dict(title='无线鼠标', category='数码与影音', description='转让一件无线鼠标', campus='万柳学区',
                price=40, condition_grade='9成新', tags=[], images=[])
    assert client.post('/api/v1/items/', json={**item, 'price': -1}, headers=headers).status_code == 422
    assert metric(get_metrics(app), '价格修改率')['denominator'] == 0
    assert client.post('/api/v1/items/', json=item, headers=headers).status_code == 201
    rows = get_metrics(app)
    assert metric(rows, '价格修改率')['numerator'] == 1
    assert metric(rows, '成色修改率')['value'] == 0 and metric(rows, '成色修改率')['denominator'] == 1
    duration = metric(rows, '从识别到发布用时（24 小时内中位数）')
    assert duration['denominator'] == 1 and duration['value'] >= 0 and not duration['matured']
    with app.state.session_factory() as db:
        starts = db.scalars(select(TelemetryEvent).where(TelemetryEvent.event == 'started')).all()
        assert len(starts) == 1


def test_variant_b_leaves_unstated_fields_empty_and_uses_contrastive_prompt(monkeypatch):
    baseline = services.parse_item('转让一个蓝牙耳机', Settings(ai_mode='local'))
    alternate = services.parse_item('转让一个蓝牙耳机', Settings(ai_mode='local'), variant='B')
    assert baseline.campus and baseline.condition_grade
    assert alternate.campus is None and alternate.condition_grade is None
    explicit = services.parse_item('万柳，九成新，蓝牙耳机', Settings(ai_mode='local'), variant='B')
    assert explicit.campus == '万柳学区' and explicit.condition_grade == '9成新'
    prompts = []

    def chat(prompt, payload, settings, **kwargs):
        prompts.append(prompt)
        parsed = services.parse_local(payload['query'])
        return {'category': parsed.category,
                'max_price': float(parsed.max_price) if parsed.max_price is not None else None,
                'campus': parsed.campus,
                'condition_grade': parsed.condition_grade,
                'conditions': [{'role': 'required', 'term': term, 'quote': term}
                               for term in parsed.keywords]}

    monkeypatch.setattr(services, 'chat_json', chat)
    remote = Settings(ai_mode='remote', deepseek_key='test')
    for version in ('A', 'B'):
        services.parse_intent('万柳无线鼠标', remote, variant=version)
    assert '对照：必须静音' not in prompts[0] and '对照：必须静音' in prompts[1]


def test_generated_vision_is_authoritative_and_counts_actual_application(client, app):
    actor = login(client, 'seller')['id']
    attempt = str(uuid4())
    with app.state.session_factory.begin() as db:
        record_event(db, actor, 'vision_draft', 'generated', attempt, 'B', {'fields': ['title', 'category']})
        for event in ['shown_title', 'shown_title', 'applied_title', 'shown_category', 'shown_tags', 'applied_tags']:
            record_event(db, actor, 'vision_draft', event, attempt, 'A', {})
        record_event(db, actor, 'vision_draft', 'shown_title', str(uuid4()), 'B', {})
    rows = get_metrics(app)
    assert metric(rows, '标题建议应用率', 'B')['value'] == 100
    assert metric(rows, '标题建议应用率', 'B')['denominator'] == 1
    assert metric(rows, '类目建议应用率', 'B')['value'] == 0
    assert metric(rows, '标签建议应用率', 'B')['denominator'] == 0
    assert metric(rows, '标题建议应用率', 'A')['denominator'] == 0


def test_dev_origin_can_send_metrics_headers(client):
    headers = {'Origin': 'http://127.0.0.1:5173', 'Access-Control-Request-Method': 'POST',
               'Access-Control-Request-Headers': 'x-yandu-attempt,x-yandu-blankS,x-yandu-generation,x-yandu-sources,x-yandu-preserved,x-yandu-confirmation'}
    assert client.options('/api/v1/items/', headers=headers).status_code == 200


def test_persistent_text_source_survives_save_reopen_and_batch_publish(client, app):
    login(client, 'seller')
    out = client.post('/api/v1/item-drafts/import', headers={'X-Yandu-Attempt': str(uuid4())},
                      json={'text': '万柳卖无线鼠标，30元'})
    assert out.status_code == 201, out.text
    draft = out.json()[0]
    assert draft['text_telemetry']['sources']['price']
    # A subsequent visit edits the saved draft without the original component's in-memory provenance.
    update = client.patch('/api/v1/item-drafts/' + draft['id'], json={'price': 35})
    assert update.status_code == 200, update.text
    refreshed = client.get('/api/v1/item-drafts/').json()[0]
    payload = {'request_id': str(uuid4()), 'drafts': [{'id': refreshed['id'], 'updated_at': refreshed['updated_at']}]}
    for _ in range(2):
        resp = client.post('/api/v1/item-drafts/publish-batch', json=payload)
        assert resp.status_code == 201, resp.text
    changed = metric(get_metrics(app), '价格修改率')
    assert (changed['numerator'], changed['denominator']) == (1, 1)


def test_closed_24h_cohort_and_immature_attempts_are_separate(client, app):
    actor = login(client, 'seller')['id']
    until = now()
    with app.state.session_factory.begin() as db:
        for age, delay in [(30, 24), (32, 25), (26, None), (6, 1), (1, None)]:
            attempt = str(uuid4())
            start = until - timedelta(hours=age)
            record_event(db, actor, 'item_parse', 'started', attempt, 'B', {}, created_at=start)
            if delay is not None:
                record_event(db, actor, 'item_parse', 'published', attempt, 'B', {'fields': {}, 'supplemented': []},
                             created_at=start + timedelta(hours=delay))
    with app.state.session_factory() as db:
        row = metric(draft_metrics.summary(db, until - timedelta(days=2), until, include_demo=True),
                     '从识别到发布用时（24 小时内中位数）', 'B')
    assert (row['denominator'], row['value']) == (2, 12.5 * 3600)
    assert (row['matured'], row['matured_published']) == (3, 1)


def test_local_intent_does_not_manufacture_a_prompt_experiment(client, app, monkeypatch):
    login(client)
    monkeypatch.setattr('app.main.experiment_variant', lambda *args: 'B')
    resp = client.post('/api/v1/intents/parse', json={'raw_query': '无线鼠标'},
                       headers={'X-Yandu-Confirmation': '1'})
    assert resp.status_code == 200
    with app.state.session_factory() as db:
        gen = db.scalar(select(TelemetryEvent).where(TelemetryEvent.event == 'generated', TelemetryEvent.node == 'intent_parse'))
        assert gen.variant == 'A' and gen.data['mode'] == 'local'
