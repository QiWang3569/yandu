"""Exercise follow-up features against an isolated, disposable pgvector container.

Requires Docker, a local pgvector/pgvector:pg16 image, and backend dependencies.
Creates its own database in tmpfs, binds a random loopback port, uses synthetic
data and a stub mail sender, and removes only its own container in finally.
No production database URL, backup, SMTP credentials, or volumes are used.
"""
import argparse
import json
import secrets
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, inspect, select, text, update
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app import chat_email, main as app_main
from app.chat_email import ChatEmailQueue, ChatEmailReceipt, process_chat_email_batch
from app.config import Settings
from app.database import prepare_database
from app.models import ChatMessage, Conversation, Intent, Item, ItemDraft, User, Wanted, now
from app.services import seed


IMAGE = 'pgvector/pgvector:pg16'
WANTED = {'title': '求购静音鼠标', 'description': '需要静音鼠标，用于自习室学习',
          'category': '数码与影音', 'budget': 300, 'campus': '万柳学区'}
ITEM = {'title': '长期出售静音鼠标', 'description': '静音无线鼠标，功能正常，万柳面交。',
        'category': '数码与影音', 'price': 100, 'campus': '万柳学区'}


def docker(*args):
    return subprocess.run(['docker', *args], check=True, capture_output=True, text=True, timeout=60).stdout.strip()


def request(client, method, path, expected=200, **kwargs):
    response = getattr(client, method)(path, **kwargs)
    assert response.status_code == expected, (path, response.status_code, response.text)
    return response.json()


def login(client, profile='buyer'):
    request(client, 'post', '/api/v1/auth/demo', json={'profile': profile})


def legacy_upgrade(engine, factory):
    prepare_database(engine)
    with factory.begin() as db:
        seed(db)
    with factory.begin() as db:
        db.add(Intent(id='legacy-intent', buyer_id='demo-buyer', raw_query='鼠标',
                      keywords=['鼠标'], status='PAUSED'))
        db.add(Wanted(id='legacy-wanted', buyer_id='demo-buyer', title='旧求购鼠标', description='求购静音鼠标',
                      category='数码与影音', budget_cents=5000, campus='万柳学区'))
        db.add(ItemDraft(id='legacy-draft', seller_id='demo-seller', raw='旧草稿静音鼠标'))
    # Simulate the old expiry schema and local optional wanted-watch association.
    with engine.begin() as connection:
        for table in ('chat_email_receipts', 'chat_email_queue'):
            connection.execute(text(f'DROP TABLE {table}'))
        for table in ('items', 'buyer_intents', 'wanted_posts'):
            connection.execute(text(f"ALTER TABLE {table} ADD COLUMN expires_at TIMESTAMP NOT NULL DEFAULT '2000-01-01'"))
        connection.execute(text("UPDATE items SET status='EXPIRED' WHERE id='sample-1'"))
        connection.execute(text('DROP INDEX idx_intents_active'))
        connection.execute(text('CREATE INDEX idx_intents_active ON buyer_intents(status, expires_at)'))
        connection.execute(text('ALTER TABLE wanted_posts DROP COLUMN intent_id'))
        for column in ('category', 'budget_cents'):
            connection.execute(text(f'ALTER TABLE wanted_posts ALTER COLUMN {column} SET NOT NULL'))
        connection.execute(text('CREATE TABLE wanted_watches (wanted_id VARCHAR(36) PRIMARY KEY REFERENCES wanted_posts(id), intent_id VARCHAR(36) UNIQUE NOT NULL REFERENCES buyer_intents(id))'))
        connection.execute(text("INSERT INTO wanted_watches VALUES ('legacy-wanted', 'legacy-intent')"))
        connection.execute(text('ALTER TABLE users DROP COLUMN email_notifications'))
        connection.execute(text('ALTER TABLE uploads DROP COLUMN uploaded_at'))
        connection.execute(text("INSERT INTO uploads (path, user_id) VALUES ('legacy-image', 'demo-buyer')"))
        connection.execute(text('ALTER TABLE login_sessions ALTER COLUMN created_at DROP NOT NULL, '
                                'ALTER COLUMN refreshed_at DROP NOT NULL'))
        connection.execute(text("INSERT INTO login_sessions (token_hash, user_id, created_at, refreshed_at, expires_at) "
                                "VALUES ('legacy-session', 'demo-buyer', '2000-01-01', '2000-01-02', '2000-01-09')"))
    for _ in range(2):
        prepare_database(engine)
        with factory() as db:
            assert db.get(Item, 'sample-1').status == 'ACTIVE'
            wanted = db.get(Wanted, 'legacy-wanted')
            assert wanted.intent_id == 'legacy-intent' and wanted.status == 'PAUSED'
            assert db.get(Intent, 'legacy-intent').keywords == ['鼠标']
            assert db.get(ItemDraft, 'legacy-draft').raw == '旧草稿静音鼠标'
            assert db.get(User, 'demo-buyer').email_notifications is False
        with engine.begin() as connection:
            assert connection.scalar(text("SELECT column_default FROM information_schema.columns WHERE table_name='users' AND column_name='email_notifications'")) == 'true'
            # A persisted opt-out must not be overwritten by default migration.
            assert connection.scalar(text("SELECT email_notifications FROM users WHERE id='demo-buyer'")) is False
            assert connection.execute(text("SELECT user_id, uploaded_at FROM uploads WHERE path='legacy-image'")).one() == ('demo-buyer', None)
            assert connection.scalar(text("SELECT created_at='2000-01-01' AND refreshed_at='2000-01-02' "
                                          "AND expires_at='2000-01-09' FROM login_sessions WHERE token_hash='legacy-session'"))
            columns = {c['name']: c for c in inspect(connection).get_columns('login_sessions')}
            assert not columns['created_at']['nullable'] and not columns['refreshed_at']['nullable']
        tables = set(inspect(engine).get_table_names())
        assert {'chat_email_queue', 'chat_email_receipts'} <= tables and 'wanted_watches' not in tables
        for table in ('items', 'buyer_intents', 'wanted_posts'):
            assert 'expires_at' not in {c['name'] for c in inspect(engine).get_columns(table)}


def shared_need_checks(first, second, factory):
    login(first, 'seller')
    item = request(first, 'post', '/api/v1/items/', 201, json=ITEM)
    assert item['expires_at'] is None
    login(first)
    login(second)
    task_id = request(first, 'post', '/api/v1/intents/', 201,
                      json={'raw_query': '静音鼠标', 'parsed': {'keywords': ['鼠标']}})['intent']['id']
    barrier = Barrier(2)

    def publish_shared(client):
        barrier.wait(timeout=10)
        return client.post('/api/v1/wanted/', json={**WANTED, 'intent_id': task_id})

    # Separate app instances: the database user lock must prevent duplicate posts.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(publish_shared, client) for client in (first, second)]
        responses = [future.result(timeout=20) for future in futures]
    assert sorted(response.status_code for response in responses) == [201, 409]
    post = next(response.json() for response in responses if response.status_code == 201)
    assert post['intent']['id'] == task_id
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Wanted).where(Wanted.intent_id == task_id)) == 1
    for _ in range(6):
        request(first, 'post', '/api/v1/intents/', 201,
                json={'raw_query': '静音鼠标', 'parsed': {'keywords': ['鼠标']}})
    assert len(request(first, 'get', '/api/v1/intents/my')) > 5
    changed = request(first, 'patch', f"/api/v1/wanted/{post['id']}", json={'budget': 100})
    assert changed['intent']['max_price'] == 100
    request(first, 'delete', f"/api/v1/wanted/{post['id']}")
    with factory() as db:
        assert db.get(Wanted, post['id']).status == db.get(Intent, task_id).status == 'COMPLETED'
    return item['id']


def locked_sale_check(client, app, engine, factory):
    login(client)
    conversation = request(client, 'post', '/api/v1/items/sample-1/conversations', 201,
                           json={'body': '测试并发预订'})['conversation']['id']
    path = f'/api/v1/conversations/{conversation}/deal'
    request(client, 'post', path, json={'action': 'request'})
    login(client, 'seller')
    request(client, 'post', path, json={'action': 'reserve'})
    login(client)
    entering_lock = Event()

    def observe_stale_conversation(execution):
        if not execution.is_select or execution.statement._for_update_arg is None:
            return
        if Item not in [column.get('entity') for column in execution.statement.column_descriptions]:
            return
        loaded = [row for row in execution.session.identity_map.values()
                  if isinstance(row, Conversation) and row.id == conversation]
        if loaded:
            assert loaded[0].deal_status == 'RESERVED'
            entering_lock.set()

    with engine.connect() as seller_connection:
        transaction = seller_connection.begin()
        seller_pid = seller_connection.scalar(text('SELECT pg_backend_pid()'))
        seller_connection.execute(select(Item.id).where(Item.id == 'sample-1').with_for_update())
        event.listen(app.state.session_factory.class_, 'do_orm_execute', observe_stale_conversation)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(client.post, path, json={'action': 'cancel'})
                try:
                    assert entering_lock.wait(timeout=10), 'Buyer did not reach the item row lock'
                    blocked = False
                    for _ in range(100):
                        with engine.connect() as observer:
                            blocked = bool(observer.scalar(text(
                                'SELECT EXISTS (SELECT 1 FROM pg_stat_activity '
                                "WHERE datname = current_database() AND wait_event_type = 'Lock' "
                                'AND :seller = ANY(pg_blocking_pids(pid)))'), {'seller': seller_pid}))
                        if blocked:
                            break
                        time.sleep(0.05)
                    assert blocked, 'Did not observe an actual PostgreSQL row-lock wait'
                    seller_connection.execute(update(Item).where(Item.id == 'sample-1').values(status='SOLD'))
                    seller_connection.execute(update(Conversation).where(Conversation.id == conversation).values(deal_status='SOLD'))
                    transaction.commit()
                finally:
                    if transaction.is_active:
                        transaction.rollback()
                response = future.result(timeout=10)
                assert response.status_code == 409, response.text
        finally:
            event.remove(app.state.session_factory.class_, 'do_orm_execute', observe_stale_conversation)
            if transaction.is_active:
                transaction.rollback()
    with factory() as db:
        assert db.get(Item, 'sample-1').status == 'SOLD'
        assert db.get(Conversation, conversation).deal_status == 'SOLD'
    assert request(client, 'post', path, json={'action': 'confirm'})['deal_status'] == 'CONFIRMED'


def mail_checks(engine, factory, settings):
    instant = now()
    with factory.begin() as db:
        db.add_all([User(id='qa-buyer', nickname='测试买家', campus='万柳学区', email='qa-buyer@pku.edu.cn'),
                    User(id='qa-seller', nickname='测试卖家', campus='万柳学区',
                         email='qa-seller@pku.edu.cn', email_notifications=True)])
        db.flush()
        db.add(Item(id='qa-item', seller_id='qa-seller', title='测试商品', category='数码与影音',
                    campus='万柳学区', price_cents=1000))
        db.flush()
        db.add(Conversation(id='qa-conversation', item_id='qa-item', buyer_id='qa-buyer', seller_id='qa-seller'))
        db.flush()
        db.add_all([ChatMessage(id=f'qa-message-{index}', conversation_id='qa-conversation', sender_id='qa-buyer',
                               body='仅在隔离数据库中使用的测试消息', created_at=instant - timedelta(minutes=6))
                    for index in range(2)])
    configured = replace(settings, chat_email_enabled=True, public_app_url='https://yandu.example',
                         smtp_host='unused.invalid', smtp_from='qa@example.org')
    with patch.object(chat_email, 'send_chat_email', side_effect=RuntimeError('simulated SMTP outage')):
        assert process_chat_email_batch(factory, configured, at=instant) == 0
    with factory() as db:
        queue = db.get(ChatEmailQueue, ('qa-conversation', 'qa-seller'))
        assert queue.attempts == 1 and queue.lease_token is None
    sent = []

    def capture(_, message):
        assert engine.pool.checkedout() == 0, 'Mail sender held a database transaction'
        sent.append(message)

    with patch.object(chat_email, 'send_chat_email', capture):
        assert process_chat_email_batch(factory, configured, at=instant + timedelta(seconds=31)) == 1
        assert process_chat_email_batch(factory, configured, at=instant + timedelta(days=1)) == 0
    assert len(sent) == 1 and '2 条未读消息' in sent[0]['Subject']
    assert 'https://yandu.example/#messages/qa-conversation' in sent[0].get_content()
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(ChatEmailReceipt)) == 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schema-only', action='store_true',
                        help='test fresh setup and legacy migrations without starting the web application')
    args = parser.parse_args()
    docker('image', 'inspect', IMAGE)
    name = 'yandu-followup-verify-' + uuid4().hex[:12]
    password = secrets.token_hex(24)
    container_id = None
    engine = None
    checks = []
    try:
        container_id = docker('run', '-d', '--name', name, '--label', 'yandu.verification=followup',
                              '--tmpfs', '/var/lib/postgresql/data:rw', '-p', '127.0.0.1::5432',
                              '-e', 'POSTGRES_DB=yandu_followup_verify', '-e', 'POSTGRES_USER=yandu_verify',
                              '-e', 'POSTGRES_PASSWORD=' + password, IMAGE)
        port = int(docker('port', container_id, '5432/tcp').rsplit(':', 1)[1])
        url = f'postgresql+psycopg://yandu_verify:{password}@127.0.0.1:{port}/yandu_followup_verify'
        engine = create_engine(url, pool_pre_ping=True, connect_args={'connect_timeout': 3})
        for attempt in range(60):
            try:
                with engine.connect() as connection:
                    version = connection.scalar(text('SHOW server_version'))
                break
            except Exception:
                if attempt == 59:
                    raise RuntimeError('Isolated PostgreSQL did not become ready') from None
                time.sleep(0.5)
        factory = sessionmaker(engine, expire_on_commit=False)
        legacy_upgrade(engine, factory)
        checks.extend(['legacy_schema_upgrade_idempotent_preserves_data',
                       'session_times_preserved_and_required', 'legacy_upload_time_unknown'])
        if args.schema_only:
            print(json.dumps({'status': 'passed', 'postgresql': version, 'checks': checks,
                              'storage': 'isolated tmpfs'}), flush=True)
            return
        with tempfile.TemporaryDirectory(prefix='yandu-pg-verify-') as directory:
            settings = Settings(app_env='local', database_url=url, data_dir=Path(directory), demo_mode=True,
                                ai_mode='local', embedding_mode='local', session_cookie_secure=False,
                                chat_email_enabled=False, public_app_url='', smtp_host='', smtp_from='',
                                origins=['http://testserver'])
            app = app_main.create_app(settings)
            with TestClient(app) as first, TestClient(app_main.create_app(settings)) as second:
                permanent_id = shared_need_checks(first, second, factory)
                checks.extend(['permanent_item_public_filter', 'shared_need_concurrent_publish_deduplication',
                               'no_active_need_quota', 'wanted_edits_and_close_sync_to_task'])
                locked_sale_check(first, app, engine, factory)
                checks.append('postgres_row_lock_stale_cancel_cannot_overwrite_sale')
            mail_checks(engine, factory, settings)
            checks.append('postgres_mail_batch_merge_retry_receipts_no_live_smtp')
            with TestClient(app_main.create_app(settings)) as restarted:
                login(restarted)
                assert request(restarted, 'get', f'/api/v1/items/{permanent_id}')['expires_at'] is None
                with factory() as db:
                    assert db.get(ItemDraft, 'legacy-draft') is not None
                    assert db.scalar(select(func.count()).select_from(ChatEmailReceipt)) == 2
            checks.append('restart_preserves_feature_and_legacy_data')
        print(json.dumps({'status': 'passed', 'postgresql': version, 'checks': checks,
                          'smtp': 'stub only', 'storage': 'isolated tmpfs'}, ensure_ascii=False), flush=True)
    finally:
        if engine:
            engine.dispose()
        if container_id:
            docker('rm', '-f', '-v', container_id)
            print(json.dumps({'cleanup': 'removed own container', 'name': name}), flush=True)


if __name__ == '__main__':
    main()
