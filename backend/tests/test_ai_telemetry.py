import csv
import io
from datetime import timedelta

from sqlalchemy import select

from app import reminder_metrics
from app.config import Settings
from app.models import Intent, Notification, TelemetryEvent, User, now
from app.password_auth import hash_password
from app.telemetry import experiment_variant, record_event
from conftest import intent, login, publish


def test_reminder_counts_only_first_detail_click_from_its_buyer(client, app):
    login(client, 'seller')
    item_id = publish(client).json()['id']
    login(client)
    assert intent(client).is_success
    notice = next(n for n in client.get('/api/v1/notifications/').json() if n['item']['id'] == item_id)
    path = f"/api/v1/notifications/{notice['id']}"

    def events():
        with app.state.session_factory() as db:
            return db.scalars(select(TelemetryEvent.event).where(
                TelemetryEvent.node == 'candidate_review', TelemetryEvent.attempt_id == notice['id'])).all()

    assert client.patch(path + '/read').is_success
    assert events() == ['delivered']
    login(client, 'seller')
    assert client.patch(path + '/open').status_code == 404
    login(client)
    for _ in range(2):
        assert client.patch(path + '/open').is_success
    assert sorted(events()) == ['delivered', 'opened']
    assert client.post('/api/v1/telemetry/events', json={
        'node': 'candidate_review', 'event': 'opened', 'attempt_id': notice['id'], 'data': {}
    }).status_code == 422


def test_reminder_excludes_immature_and_late_clicks(client, app):
    owner = login(client)['id']
    end = now()
    mature = end - timedelta(days=2)
    with app.state.session_factory.begin() as db:
        for key, sent, opened in [('early', mature, mature + timedelta(hours=23)),
                                  ('late', mature, mature + timedelta(hours=24)),
                                  ('unopened', mature, None), ('new', end, end)]:
            record_event(db, owner, 'candidate_review', 'delivered', key, 'B', {}, created_at=sent)
            if opened:
                record_event(db, owner, 'candidate_review', 'opened', key, 'B', {}, created_at=opened)
        rows = {r['variant']: r for r in reminder_metrics.summary(db, mature, end, include_demo=True)}
        metric = rows['B']
        assert rows['A']['value'] is None
    assert (metric['numerator'], metric['denominator'], metric['value']) == (1, 3, 33.33)


def test_admin_report_and_sample_access(client):
    report = '/api/v1/admin/analytics/ai-telemetry'
    export = '/api/v1/admin/analytics/ai-audit.csv'
    assert client.get(report).status_code == 401
    login(client)
    assert client.get(export).status_code == 403
    assert client.get(report).status_code == 403
    login(client, 'seller')
    assert publish(client, title='=实验商品 静音鼠标').is_success
    login(client)
    assert intent(client).is_success
    login(client, 'admin')
    rows = client.get(report).json()['metrics']
    assert {r['module'] for r in rows} == {'需求理解', '文字生成商品草稿', '单件识图', '批量识图', '候选商品精筛', '向量召回'}
    response = client.get(export)
    assert response.is_success
    sample = list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))
    assert any(r['商品标题'].startswith("'=") and r['线上入选'] == '1' for r in sample)
    assert client.get(report + '?days=91').status_code == 422
    start = (now() - timedelta(hours=2)).isoformat() + 'Z'
    assert client.get(report, params={'start_at': start}).json()['since'] == start
    assert client.get(report, params={'start_at': '2000-01-01T00:00:00Z'}).status_code == 422


def test_report_and_audit_exclude_demo_activity_when_demo_is_disabled(client, app):
    with app.state.session_factory.begin() as db:
        db.add(User(id='registered-admin', nickname='管理员', campus='燕园校本部', role='admin',
                    email='audit@pku.edu.cn', password_hash=hash_password('LocalTest9')))
    demo_id = login(client)['id']

    def complete_task():
        task = intent(client).json()['intent']['id']
        with app.state.session_factory.begin() as db:
            if not db.scalar(select(Notification.id).where(Notification.intent_id == task, Notification.item_id == 'sample-1')):
                buyer_id = db.scalar(select(Intent.buyer_id).where(Intent.id == task))
                db.add(Notification(buyer_id=buyer_id, intent_id=task, item_id='sample-1', score=1, reason='测试匹配'))
        assert client.post(f'/api/v1/intents/{task}/complete', json={'item_id': 'sample-1'}).is_success
        return task

    demo_task = complete_task()
    assert client.post('/api/v1/auth/password/login', json={
        'email': 'audit@pku.edu.cn', 'password': 'LocalTest9'}).is_success
    real_task = complete_task()
    with app.state.session_factory.begin() as db:
        for actor in (demo_id, 'registered-admin'):
            record_event(db, actor, 'vision_draft', 'generated', 'same-attempt', 'B', {'fields': ['title']})
            record_event(db, actor, 'vision_draft', 'shown_title', 'same-attempt', 'B', {})
            record_event(db, actor, 'candidate_review', 'delivered', 'same-notice', 'B', {},
                         created_at=now() - timedelta(days=2))
        record_event(db, demo_id, 'vision_draft', 'applied_title', 'same-attempt', 'B', {})

    for include_demo, expected_tasks in ((True, {demo_task, real_task}), (False, {real_task})):
        app.state.settings.demo_mode = include_demo
        response = client.get('/api/v1/admin/analytics/ai-telemetry')
        assert response.is_success
        rows = {(r['metric'], r['variant']): r for r in response.json()['metrics']}
        sample_size = len(expected_tasks)
        assert rows['结束任务中明确关联商品的占比', '全部']['denominator'] == sample_size
        assert rows['已选商品中未进入候选的占比', '线上全部可核配对']['denominator'] == sample_size
        assert rows['提醒点击率（24 小时）', 'B']['denominator'] == sample_size
        vision = rows['标题建议应用率', 'B']
        assert (vision['numerator'], vision['denominator']) == (int(include_demo), sample_size)
        response = client.get('/api/v1/admin/analytics/ai-audit.csv')
        assert response.is_success
        sample = csv.DictReader(io.StringIO(response.content.decode('utf-8-sig')))
        assert {r['任务编号'] for r in sample} == expected_tasks


def test_experiments_are_opt_in_and_stable():
    settings = Settings(ai_experiments='candidate_review')
    subjects = [str(i) for i in range(100)]
    variants = [experiment_variant(settings, 'candidate_review', s) for s in subjects]
    assert set(variants) == {'A', 'B'}
    assert variants == [experiment_variant(settings, 'candidate_review', s) for s in subjects]
    assert all(experiment_variant(settings, 'vision_batch', s) == 'A' for s in subjects)
