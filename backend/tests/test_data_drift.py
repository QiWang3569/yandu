from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from scripts.check_data_drift import compare_windows
from app.models import Base, Item, TelemetryEvent
from app.schemas import CATEGORIES


def test_drift_in_buyers_selected_items_uses_only_checkable_pairs(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from app.models import Intent, User
    from app.recall_telemetry import RecallRound, RecallSelection
    from scripts.check_data_drift import main

    database_url = f'sqlite:///{tmp_path / "selection.db"}'
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    end = datetime(2026, 12, 1)
    with Session(engine) as db:
        for actor in ('buyer', 'demo-buyer', 'seller'):
            db.add(User(id=actor, email=f'{actor}@example.test', nickname=actor, campus='测试校区'))
        item_ids = [f'item-{i}' for i in range(32)]
        for item_id in item_ids:
            db.add(Item(id=item_id, seller_id='seller', title='测试商品', category=CATEGORIES[0],
                        price_cents=100, campus='测试校区'))
        for window, days_ago, missing in [('baseline', 8, 3), ('recent', 1, 9)]:
            at = end - timedelta(days=days_ago)
            for actor in ('buyer', 'demo-buyer'):
                intent_id = f'{actor}-{window}'
                db.add(Intent(id=intent_id, buyer_id=actor, raw_query='测试需求', condition_version='v1'))
                db.add(RecallRound(id=intent_id, intent_id=intent_id, condition_version='v1',
                                   captured_at=at - timedelta(hours=1), completed_at=at,
                                   spec={}, inventory=[], candidate_limit=30, threshold=0,
                                   served_ids=item_ids[missing:30], keyword_ids=item_ids[missing:30],
                                   shadow_model='local', shadow_status='disabled'))
                for item_id, status in zip(item_ids, ['eligible'] * 30 + ['ineligible', 'missing_round'], strict=True):
                    db.add(RecallSelection(intent_id=intent_id, condition_version='v1', item_id=item_id,
                                           round_id=None if status == 'missing_round' else intent_id,
                                           source='buyer', status=status, selected_at=at))
        db.commit()
    engine.dispose()
    monkeypatch.setenv('DATABASE_URL', database_url)
    monkeypatch.setattr(sys, 'argv', ['check_data_drift.py', '--end-date', '2026-12-01', '--fail-on-alert'])
    assert main() == 1
    report = json.loads(capsys.readouterr().out)
    metric, = [row for row in report['metrics'] if row['metric'] == '已选商品中未进入候选的占比']
    assert metric['group'] == '线上全部可核配对'
    assert metric['baseline'] == {'n': 3, 'd': 30}
    assert metric['recent'] == {'n': 9, 'd': 30}
    assert (metric['delta_pp'], metric['status']) == (20, 'alert')


def test_window_counts_and_alert_boundary():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    end = datetime(2026, 12, 1)
    split = end - timedelta(days=7)
    start = split - timedelta(days=28)
    with Session(engine) as db:
        for i in range(10):
            for j, at in enumerate((start, split)):
                edited = i < 1 + j
                db.add(TelemetryEvent(actor_id='buyer', node='intent_parse', event='confirmed',
                                      attempt_id=f'{i}-{j}', variant='A', created_at=at,
                                      data={'entry': 'intent', 'fields': {'keywords': 'added' if edited else 'same'}}))
                db.add(Item(seller_id='seller', title='sample', category=CATEGORIES[int(edited)],
                            price_cents=1, campus='test', created_at=at))
        for at in (start, split):
            db.add(TelemetryEvent(actor_id='demo-buyer', node='intent_parse', event='confirmed',
                                  attempt_id=str(at), variant='A', created_at=at,
                                  data={'entry': 'intent', 'fields': {'keywords': 'added'}}))
        for at, seller in [(end, 'seller'), (start - timedelta(seconds=1), 'seller'), (split, 'demo-seller')]:
            db.add(Item(seller_id=seller, title='excluded', category=CATEGORIES[0], price_cents=1,
                        campus='test', created_at=at))
        db.flush()
        result = compare_windows(db, end, 7, 28, 10, 10)
        metrics = {(r['metric'], r['group']): r for r in result['metrics']}
        changed = metrics['代蹲 · 必需项改动率', 'A']
        assert changed['baseline'] == {'n': 1, 'd': 10}
        assert changed['recent'] == {'n': 2, 'd': 10}
        assert (changed['delta_pp'], changed['status']) == (10, 'alert')
        decreased = metrics['商品类目占比', CATEGORIES[0]]
        assert (decreased['delta_pp'], decreased['status']) == (-10, 'alert')
        assert metrics['代蹲 · 必需项改动率', 'B']['delta_pp'] is None
        assert metrics['发生合并或移除的已核对批次占比', 'B']['status'] == 'insufficient'
        assert metrics['商品类目占比', CATEGORIES[2]]['status'] == 'stable'
        assert all(r['status'] == 'insufficient' for r in compare_windows(db, end, 7, 28, 11, 10)['metrics'])


def test_cli_readonly_and_empty_samples(monkeypatch, tmp_path, capsys):
    import json
    import sys

    import pytest
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    from scripts.check_data_drift import main, open_database

    path = tmp_path / '空 库.db'
    engine = create_engine(f'sqlite:///{path}')
    Base.metadata.create_all(engine)
    engine.dispose()
    monkeypatch.setenv('DATABASE_URL', f'sqlite:///{path}')
    monkeypatch.setattr(sys, 'argv', ['check_data_drift.py', '--end-date', '2026-12-01', '--fail-on-alert'])
    assert main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report['recent_start'] == '2026-11-24T00:00:00Z'
    assert report['baseline_start'] == '2026-10-27T00:00:00Z'
    assert all(r['status'] == 'insufficient' and r['delta_pp'] is None for r in report['metrics'])

    writer = create_engine(f'sqlite:///{path}')
    with Session(writer) as db:
        for index, at in enumerate((datetime(2026, 11, 1), datetime(2026, 11, 26))):
            cards = {'initial_cards': [1]}
            completed = dict(cards, operations=[{'kind': 'remove', 'card': 1}] if index else [],
                             saved_cards=[] if index else [1], saved_count=0 if index else 1)
            for event, data in [('generated', {'candidate_count': 1}), ('shown', cards), ('completed', completed)]:
                for seller in ('seller', 'demo-seller'):
                    db.add(TelemetryEvent(actor_id=seller, node='vision_batch', event=event,
                                          attempt_id=str(index), variant='B', created_at=at, data=data))
        db.commit()
    writer.dispose()
    monkeypatch.setattr(sys, 'argv', [*sys.argv, '--min-samples', '1'])
    assert main() == 1
    alert, = [r for r in json.loads(capsys.readouterr().out)['metrics'] if r['status'] == 'alert']
    assert (alert['metric'], alert['group'], alert['delta_pp']) == ('发生合并或移除的已核对批次占比', 'B', 100)
    assert alert['baseline'] == {'n': 0, 'd': 1}
    assert alert['recent'] == {'n': 1, 'd': 1}
    engine = open_database()
    with engine.begin() as conn, pytest.raises(OperationalError, match='readonly'):
        conn.execute(text('DELETE FROM items'))
    engine.dispose()
    missing = tmp_path / 'missing.db'
    monkeypatch.setenv('DATABASE_URL', f'sqlite:///{missing}')
    with pytest.raises(SystemExit) as failure:
        main()
    assert failure.value.code == 2 and not missing.exists()
