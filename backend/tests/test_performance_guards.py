from types import SimpleNamespace

from conftest import intent, login, publish
from app.main import VisitorEventWriter, client_ip


def test_visitor_event_writer_drops_when_queue_full(tmp_path):
    writer = VisitorEventWriter(session_factory=lambda: None, maxsize=2)
    assert writer.enqueue('vid-1', 'BROWSE') is True
    # Dedup within 3600s skips duplicate BROWSE without hitting queue capacity
    assert writer.enqueue('vid-1', 'BROWSE') is False
    assert writer.enqueue('vid-2', 'HIT_LOGIN_PROMPT') is True
    # Queue is now full (size=2); next event must shed immediately and increment counter
    assert writer.enqueue('vid-3', 'BROWSE') is False
    assert writer.dropped_total == 1


def test_client_ip_trusts_forwarded_only_from_private_proxy():
    proxy_req = SimpleNamespace(
        client=SimpleNamespace(host='172.18.0.5'),
        headers={'x-forwarded-for': '203.0.113.10, 172.18.0.5'},
    )
    assert client_ip(proxy_req) == '203.0.113.10'

    direct_req = SimpleNamespace(
        client=SimpleNamespace(host='198.51.100.20'),
        headers={'x-forwarded-for': '1.2.3.4'},
    )
    assert client_ip(direct_req) == '198.51.100.20'


def test_batched_conversations_and_notifications_preserve_fields(client):
    seller = login(client, 'seller')
    created = publish(client, title='批量查询测试显示器', price=450)
    assert created.status_code == 201
    item_id = created.json()['id']

    buyer = login(client, 'buyer')
    intent_res = intent(client, '求购 500 元以内显示器')
    assert intent_res.status_code in (200, 201)

    chat_res = client.post(
        f'/api/v1/items/{item_id}/conversations',
        json={'body': '请问显示器还在吗？', 'images': []},
    )
    assert chat_res.status_code == 201
    conv_id = chat_res.json()['conversation']['id']

    # Seller replies -> buyer should see unread_count == 1 and last_message from seller
    login(client, 'seller')
    reply = client.post(
        f'/api/v1/conversations/{conv_id}/messages',
        json={'body': '在的，今天可自提', 'images': []},
    )
    assert reply.status_code == 201

    login(client, 'buyer')
    convs_res = client.get('/api/v1/conversations')
    assert convs_res.status_code == 200
    convs = convs_res.json()
    matched = [c for c in convs if c['id'] == conv_id]
    assert len(matched) == 1
    c = matched[0]
    assert c['item_id'] == item_id
    assert c['counterpart']['id'] == seller['id']
    assert c['unread_count'] == 1
    assert c['last_message']['body'] == '在的，今天可自提'
    assert c['blocked'] is False
    assert c['blocked_by_me'] is False

    msgs_res = client.get(f'/api/v1/conversations/{conv_id}/messages')
    assert msgs_res.status_code == 200
    assert len(msgs_res.json()['messages']) == 2

    notif_res = client.get('/api/v1/notifications/')
    assert notif_res.status_code == 200
    for n in notif_res.json():
        assert 'item' in n and 'seller' in n['item']
        assert n['score_kind'] in ('embedding_similarity', 'keyword_coverage')


def test_overload_guard_soft_warning_and_friendly_503(client):
    guard = client.app.state.overload_guard
    orig_soft, orig_hard, orig_in_flight = guard.soft_limit, guard.hard_limit, guard.in_flight
    try:
        # Soft threshold reached -> normal 200 carries proactive high-load warning headers
        guard.soft_limit = 0
        guard.hard_limit = 100
        soft_res = client.get('/api/v1/meta')
        assert soft_res.status_code == 200
        assert soft_res.headers.get('X-Yandu-Load-Notice') == 'high'
        assert soft_res.headers.get('Retry-After') == '5'

        # Hard threshold reached -> 503 with friendly Chinese JSON (no raw HTTP jargon)
        guard.in_flight = guard.hard_limit
        shed_res = client.get('/api/v1/items/')
        assert shed_res.status_code == 503
        body = shed_res.json()
        assert body['code'] == 'SERVICE_BUSY'
        assert '当前访问人数较多' in body['detail']
        assert 'Service Unavailable' not in body['detail']
        assert shed_res.headers.get('X-Yandu-Load-Notice') == 'busy'
        assert shed_res.headers.get('Retry-After') == '3'

        # Healthcheck and /metrics must remain reachable even when overloaded
        assert client.get('/api/v1/health').status_code == 200
        metrics_res = client.get('/metrics')
        assert metrics_res.status_code == 200
        assert 'yandu_overload_shed_total 1.0' in metrics_res.text
    finally:
        guard.soft_limit = orig_soft
        guard.hard_limit = orig_hard
        guard.in_flight = orig_in_flight
