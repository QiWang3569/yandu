"""Learning lifecycle tests with a temporary database and local model doubles."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import concept_learning
from app.main import create_app
from app.models import Concept, ConceptJob, ConceptProposal, Item, ItemConcept
from conftest import login, login_member, publish


def remote(app):
    return replace(app.state.settings, demo_mode=False, ai_mode='remote', deepseek_key='test-key')


@pytest.fixture
def runner(client, app):
    # The app started locally, so its worker can be driven synchronously.
    queue = app.state.concept_learning
    queue.settings = remote(app)
    return queue


def patch(client, item_id, **values):
    response = client.patch('/api/v1/items/' + item_id, json=values)
    assert response.status_code == 200, response.text


def job_state(app, item_id):
    with app.state.session_factory() as db:
        job = db.get(ConceptJob, item_id)
        return (job.status, job.attempts, job.error_code) if job else None


def links(app, item_id):
    with app.state.session_factory() as db:
        rows = db.execute(select(Concept.name, ItemConcept.source)
                          .join(ItemConcept).where(ItemConcept.item_id == item_id))
        return set(rows.all())


def test_edit_refreshes_links_and_requeues_only_when_model_inputs_change(client, app, runner, monkeypatch):
    login_member(client)
    item = publish(client).json()
    item_id = item['id']
    with app.state.session_factory.begin() as db:
        db.add(Concept(id='book', name='课本', definition='课堂使用的教材'))
    monkeypatch.setattr(concept_learning, 'propose', lambda *_: {'assignments': [
        {'name': '指针设备', 'definition': '控制屏幕指针', 'evidence': '无线鼠标'}]})
    runner.process(item_id)
    assert links(app, item_id) == {('指针设备', 'assignment')}

    patch(client, item_id, title=item['title'], tags=item['tags'], price=75)
    assert links(app, item_id) == {('指针设备', 'assignment')}
    assert job_state(app, item_id) == ('DONE', 1, '')

    patch(client, item_id, title='数学课本', description='老师推荐的数学课本',
          tags=['课本'], category='课程资料与书籍')
    assert links(app, item_id) == {('课本', 'catalog')}
    assert job_state(app, item_id) == ('PENDING', 0, '')


@pytest.mark.parametrize('change', [
    {'title': '新标题'}, {'description': '全新的商品描述'},
    {'category': '课程资料与书籍'}, {'tags': ['新标签']},
])
def test_edit_resets_exhausted_job_for_each_input(client, app, runner, change):
    login_member(client)
    item_id = publish(client).json()['id']
    with app.state.session_factory.begin() as db:
        job = db.get(ConceptJob, item_id)
        job.status, job.attempts, job.error_code = 'FAILED', 3, 'learning_error'
    patch(client, item_id, **change)
    assert job_state(app, item_id) == ('PENDING', 0, '')


@pytest.mark.parametrize('mode', ['edit', 'direct_db_change', 'late_error'])
def test_superseded_response_does_not_apply_or_spend_fresh_retry(client, app, runner, monkeypatch, mode):
    login_member(client)
    item_id = publish(client).json()['id']

    def superseded(*_):
        if mode == 'direct_db_change':
            with app.state.session_factory.begin() as db:
                db.get(Item, item_id).category = '美妆服饰与周边'
        else:
            patch(client, item_id, category='美妆服饰与周边')
        if mode == 'late_error':
            raise RuntimeError('old call timed out')
        # The evidence still appears verbatim even though category has changed.
        return {'assignments': [{'name': '过时判断', 'definition': '先前的商品族', 'evidence': '鼠标'}]}

    monkeypatch.setattr(concept_learning, 'propose', superseded)
    runner.process(item_id)
    assert job_state(app, item_id) == ('PENDING', 0, '')
    with app.state.session_factory() as db:
        assert db.scalar(select(Concept)) is None
        assert db.scalar(select(ConceptProposal)) is None

    seen = []

    def fresh(item, *_):
        seen.append(item.category)
        return {'assignments': []}

    monkeypatch.setattr(concept_learning, 'propose', fresh)
    runner.process(item_id)
    assert seen == ['美妆服饰与周边']
    assert job_state(app, item_id) == ('DONE', 1, '')


def test_demo_seller_excluded_at_publish_edit_and_worker_claim(client, app, runner, monkeypatch):
    login(client, 'seller')
    item_id = publish(client).json()['id']
    patch(client, item_id, title='修改后的演示商品')
    assert job_state(app, item_id) is None

    with app.state.session_factory.begin() as db:
        db.add(ConceptJob(item_id=item_id))
    calls = []
    monkeypatch.setattr(concept_learning, 'propose', lambda *_: calls.append(True))
    runner.process(item_id)
    assert calls == []
    assert job_state(app, item_id)[0] == 'SKIPPED'


def test_startup_backfill_is_idempotent_and_keeps_retry_limit(app, monkeypatch):
    with TestClient(app) as client:
        login_member(client)
        new, empty, failed, final, interrupted = [publish(client).json()['id'] for _ in range(5)]
        with app.state.session_factory.begin() as db:
            db.add_all([
                ConceptJob(item_id=empty, status='DONE', attempts=1),
                ConceptJob(item_id=failed, status='FAILED', attempts=3, error_code='learning_error'),
                ConceptJob(item_id=final, status='RUNNING', attempts=3),
                ConceptJob(item_id=interrupted, status='RUNNING', attempts=1),
            ])

    monkeypatch.setattr(concept_learning.ConceptRunner, '_work', lambda self: None)
    for _ in range(2):
        active = create_app(remote(app))
        with TestClient(active):
            assert job_state(active, new) == ('PENDING', 0, '')
            assert job_state(active, empty) == ('DONE', 1, '')
            assert job_state(active, failed) == ('FAILED', 3, 'learning_error')
            assert job_state(active, final) == ('FAILED', 3, 'interrupted')
            assert job_state(active, interrupted) == ('PENDING', 1, '')
            with active.state.session_factory() as db:
                assert set(db.scalars(select(ConceptJob.item_id))) == {new, empty, failed, final, interrupted}
