from datetime import timedelta
from threading import Event

from sqlalchemy import select

from app.models import Intent, Item, Notification, now
from app.recall_telemetry import RecallRound, RecallSelection, run_shadow, summary
from conftest import login


def task_payload(word='指针设备', budget=300):
    return {'raw_query': f'找{word}', 'parsed': {'keywords': [word], 'category': '数码与影音', 'max_price': budget}}


def create_task(client, **options):
    result = client.post('/api/v1/intents/', json=task_payload(**options))
    assert result.status_code == 201, result.text
    return result.json()['intent']['id']


def reports(db):
    moment = now()
    return {(row['metric'], row['variant']): row for row in summary(db, moment - timedelta(days=1), moment + timedelta(seconds=1), include_demo=True)}


def add_notice(factory, task_id, item_id='sample-1'):
    with factory.begin() as db:
        if not db.scalar(select(Notification.id).where(Notification.intent_id == task_id, Notification.item_id == item_id)):
            buyer_id = db.get(Intent, task_id).buyer_id
            db.add(Notification(buyer_id=buyer_id, intent_id=task_id, item_id=item_id, score=1, reason='测试匹配'))


def test_notification_selection_uses_frozen_first_eligible_round_and_paired_shadow(client, app, monkeypatch):
    login(client)
    settings, factory = app.state.settings, app.state.session_factory
    # Enable for this task after startup; run the background step synchronously without a provider.
    settings.recall_shadow_enabled, settings.embedding_key = True, 'test'
    task_id = create_task(client)
    with factory.begin() as db:
        first = db.scalar(select(RecallRound).where(RecallRound.intent_id == task_id))
        assert 'sample-1' not in first.served_ids and first.shadow_status == 'pending'
        assert next(row for row in first.inventory if row['id'] == 'sample-1')['eligible']
        db.get(Item, 'sample-1').title = '指针设备，标题已修改'
    # Later match would hit; the earlier snapshot is still the reference.
    rejected = client.post(f'/api/v1/intents/{task_id}/complete', json={'item_id': 'sample-1'})
    assert rejected.status_code == 422
    app.state.matching._match(task_id, 'sample-1')
    add_notice(factory, task_id)
    response = client.post(f'/api/v1/intents/{task_id}/complete', json={'item_id': 'sample-1'})
    assert response.status_code == 200
    with factory() as db:
        pair = db.scalar(select(RecallSelection).where(RecallSelection.intent_id == task_id))
        assert pair.round_id == first.id and pair.source == 'notification'
        data = reports(db)
        assert data['已选商品中未进入候选的占比', '向量']['value'] is None
        assert data['已选商品中未进入候选的占比', '线上全部可核配对']['value'] == 100
    texts = []

    def fake_embed(content, options):
        assert options.embedding_mode == 'remote' and settings.embedding_mode == 'local'
        texts.append(content)
        return [1., 0.] if content == '指针设备' or 'MX Master' in content else [0., 1.]

    monkeypatch.setattr('app.recall_telemetry.embed', fake_embed)
    run_shadow(factory, settings, first.id, Event())
    assert '指针设备' in texts and not any('标题已修改' in content for content in texts)
    with factory() as db:
        data = reports(db)
        assert data['已选商品中未进入候选的占比', '关键词']['value'] == 100
        assert data['已选商品中未进入候选的占比', '向量']['value'] == 0
        assert data['已选商品中未进入候选的占比', '向量']['denominator'] == 1
        assert data['结束任务中明确关联商品的占比', '全部']['numerator'] == 1


def test_condition_revision_and_no_snapshot_do_not_count_as_misses(client, app):
    login(client)
    task = create_task(client, word='鼠标')
    with app.state.session_factory() as db:
        old_version = db.get(Intent, task).condition_version
    changed = client.patch(f'/api/v1/intents/{task}/details', json=task_payload(word='鼠标', budget=50))
    assert changed.status_code == 200
    add_notice(app.state.session_factory, task)
    assert client.post(f'/api/v1/intents/{task}/complete', json={'item_id': 'sample-1'}).status_code == 200
    second = create_task(client)
    with app.state.session_factory.begin() as db:
        for batch in db.scalars(select(RecallRound).where(RecallRound.intent_id == second)):
            db.delete(batch)
    add_notice(app.state.session_factory, second)
    assert client.post(f'/api/v1/intents/{second}/complete', json={'item_id': 'sample-1'}).status_code == 200
    third = create_task(client)
    assert client.post(f'/api/v1/intents/{third}/complete', json={}).status_code == 200
    with app.state.session_factory() as db:
        pair = db.scalar(select(RecallSelection).where(RecallSelection.intent_id == task))
        assert pair.condition_version != old_version and pair.status == 'ineligible'
        data = reports(db)
        assert data['已选配对缺少可比轮次或快照', '全部']['value'] == 1
        assert data['已选配对不满足当轮硬条件', '全部']['value'] == 1
        assert data['已选商品中未进入候选的占比', '线上全部可核配对']['denominator'] == 0
        coverage = data['结束任务中明确关联商品的占比', '全部']
        assert (coverage['numerator'], coverage['denominator']) == (2, 3)


def test_shadow_errors_keep_served_result_and_exclude_unpaired_positives(client, app, monkeypatch):
    login(client)
    settings, factory = app.state.settings, app.state.session_factory
    settings.recall_shadow_enabled, settings.embedding_key = True, 'test'
    settings.match_attempts = 1
    task = create_task(client, word='鼠标')
    with factory() as db:
        batch = db.scalar(select(RecallRound).where(RecallRound.intent_id == task))
        assert 'sample-1' in batch.served_ids
    def broken_provider(*args):
        raise ValueError('unavailable')

    monkeypatch.setattr('app.recall_telemetry.embed', broken_provider)
    run_shadow(factory, settings, batch.id, Event())
    assert client.post(f'/api/v1/intents/{task}/complete', json={'item_id': 'sample-1'}).status_code == 200
    with factory() as db:
        data = reports(db)
        assert data['已选配对向量影子计算失败', '全部']['value'] == 1
        assert data['已选商品中未进入候选的占比', '关键词']['value'] is None
        assert data['已选商品中未进入候选的占比', '线上全部可核配对']['value'] == 0



def test_prior_uninstrumented_round_cannot_be_replaced_by_a_later_snapshot(client, app):
    login(client)
    task = create_task(client)
    factory = app.state.session_factory
    with factory.begin() as db:
        db.get(Intent, task).condition_version = 'initial'
        for batch in db.scalars(select(RecallRound).where(RecallRound.intent_id == task)):
            db.delete(batch)
    app.state.matching._match(task, 'sample-1')
    add_notice(factory, task)
    assert client.post(f'/api/v1/intents/{task}/complete', json={'item_id': 'sample-1'}).status_code == 200
    with factory() as db:
        pair = db.scalar(select(RecallSelection).where(RecallSelection.intent_id == task))
        assert pair.status == 'missing_round' and pair.round_id is None


def test_shadow_setting_with_only_a_shadow_key_keeps_keyword_serving():
    from app.config import Settings

    settings = Settings(ai_mode='remote', deepseek_key='test', embedding_key='test', recall_shadow_enabled=True)
    assert settings.embedding_mode == 'local'
    assert Settings(recall_shadow_enabled=True, embedding_key='').embedding_mode == 'local'
