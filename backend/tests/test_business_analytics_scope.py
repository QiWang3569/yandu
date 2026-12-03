import hashlib
from datetime import timedelta

from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from app.config import Settings
from app.main import create_app
from app.models import (Conversation, Intent, Item, LoginSession, Notification, PageDwellLog,
                        User, now)
from app.services import seed
from conftest import login


def test_demo_dashboard_keeps_sample_inventory(client):
    login(client, 'admin')
    growth = client.get('/api/v1/admin/analytics/user-growth').json()
    overview = client.get('/api/v1/admin/analytics/business-overview').json()
    assert growth['includes_demo_data'] and overview['includes_demo_data']
    assert growth['total_users'] == 3
    assert overview['liquidity']['total_items'] == 10


def test_real_analytics_on_a_mixed_database(tmp_path):
    settings = Settings(database_url=f'sqlite:///{tmp_path / "analytics.db"}', data_dir=tmp_path,
                        demo_mode=False, ai_mode='local')
    app = create_app(settings)
    at = now()
    listed = at - timedelta(days=20)
    with TestClient(app) as client:
        with app.state.session_factory() as db:
            seed(db)
        with app.state.session_factory.begin() as db:
            db.add_all([User(id='seller', role='admin', nickname='卖家', campus='万柳学区',
                             created_at=at - timedelta(days=45)),
                        User(id='buyer', nickname='买家', campus='万柳学区')])
            db.flush()
            db.add_all([
                LoginSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user_id,
                             expires_at=at + timedelta(days=1))
                for token, user_id in [('session', 'seller'), ('demo-session', 'demo-seller')]
            ])
            db.add_all([
                Item(id=item_id, seller_id='seller', title=item_id, category='图书教材',
                     campus='万柳学区', price_cents=5000, status=status, created_at=listed)
                for item_id, status in [('sold', 'SOLD'), ('active', 'ACTIVE')]
            ])
            db.get(Item, 'sample-1').status = 'SOLD'
            db.add(Intent(id='real-intent', buyer_id='buyer', raw_query='图书'))
            db.flush()
            db.add_all([
                Conversation(item_id='sold', seller_id='seller', buyer_id='buyer',
                             deal_status='CONFIRMED', created_at=listed + timedelta(hours=48)),
                Conversation(item_id='active', seller_id='seller', buyer_id='demo-buyer',
                             created_at=listed + timedelta(hours=1)),
            ])
            db.add_all([
                Notification(item_id=item_id, intent_id='real-intent', buyer_id='buyer', score=1, reason='图书')
                for item_id in ('sold', 'active', 'sample-1')
            ])
            db.add_all([
                PageDwellLog(vid='same-browser', page='item', item_id=item_id, user_id=viewer,
                             duration_seconds=duration)
                for viewer, item_id, duration in [(None, 'active', 5), ('buyer', 'active', 10),
                                                  ('demo-seller', 'active', 20), (None, 'sample-1', 40)]
            ])

        client.cookies.set('yandu_session', 'session')
        growth = client.get('/api/v1/admin/analytics/user-growth').json()
        overview = client.get('/api/v1/admin/analytics/business-overview').json()
        assert not growth['includes_demo_data'] and not overview['includes_demo_data']
        assert (growth['base_count'], growth['total_users'], growth['trend'][0]['new_users']) == (1, 2, 1)
        assert overview['realtime']['active_online_users'] == overview['realtime']['active_sessions'] == 1
        assert client.get('/api/v1/meta').json()['active_items'] == 1
        liq = overview['liquidity']
        assert (liq['total_items'], liq['sold_items'], liq['active_items'], liq['active_demands']) == (2, 1, 1, 1)
        assert (liq['total_gmv_yuan'], liq['recent_30d_gmv_yuan']) == (50, 50)
        assert (liq['first_inquiry_rate_72h_pct'], liq['avg_hours_to_first_inquiry']) == (50, 48)
        assert (liq['zombie_items_count'], liq['zombie_rate_pct']) == (1, 100)
        assert [row['total'] for row in liq['categories']] == [2]
        assert overview['friction']['total_conversations'] == 1
        assert (overview['ai_attribution']['chat_conversions'], overview['ai_attribution']['total_notifications']) == (1, 2)
        assert overview['ai_attribution']['attributed_deals'] == 1
        dwell = overview['dwell_insights']
        assert [(d['views'], d['total_seconds']) for d in dwell['page_distribution']] == [(2, 15)]
        assert [(d['id'], d['total_dwell_seconds']) for d in dwell['hesitation_items']] == [('active', 15)]

        samples = [sample for metric in text_string_to_metric_families(client.get('/metrics').text)
                   for sample in metric.samples]

        def values(name):
            return [sample.value for sample in samples if sample.name == name]

        assert values('yandu_active_users') == values('yandu_active_sessions') == [1]
        assert values('yandu_total_registered_users') == [2]
        assert values('yandu_total_gmv_yuan') == [50]
        assert values('yandu_first_inquiry_rate_72h_pct') == [50]
        assert values('yandu_zombie_listing_rate_pct') == [100]
        assert values('yandu_page_dwell_seconds_total') == [15]
