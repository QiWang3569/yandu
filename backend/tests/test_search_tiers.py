"""Observable ranking and recall contracts for market search and buyer candidates."""
from types import SimpleNamespace

import pytest

from app.search import LexicalQuery, recall_candidates_for_intent, search_tier
from conftest import login, publish


def add(client, title, **kw):
    changes = dict(title=title, description='在校闲置物品，功能正常，支持当面交易。', tags=[])
    result = publish(client, **(changes | kw))
    assert result.status_code in (200, 201), result.text
    return result.json()['id']


def search(client, smart, q, **params):
    if smart:
        res = client.post('/api/v1/items/smart-search', json={'query': q, **params})
    else:
        res = client.get('/api/v1/items/', params={'q': q, **params})
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.parametrize('smart', [False, True])
def test_exact_specific_model_then_unknown_then_related_across_pages(client, smart):
    login(client, 'seller')
    precise = add(client, 'AirPodsPro2', price=230)
    unknown = add(client, '苹果无线耳机', price=180)
    different = add(client, 'AirPods Pro 20', price=120)
    accessory = add(client, 'AirPods Pro 2 保护壳', price=30)
    first = search(client, smart, 'AirPods Pro 2', size=1)
    assert first['items'][0]['id'] == precise
    items = [search(client, smart, 'AirPods Pro 2', size=1, page=i)['items'][0]
             for i in range(1, first['total'] + 1)]
    tiers = {i['id']: i['search_tier'] for i in items}
    assert len(tiers) == first['total']
    assert tiers[precise] == 'exact'
    assert tiers[unknown] == 'possible'
    assert tiers[different] == tiers[accessory] == 'related'
    assert list(tiers).index(unknown) < min(list(tiers).index(i) for i in (different, accessory))
    assert precise in {i['id'] for i in search(client, smart, '耳机')['items']}
    prices = [i['price'] for i in search(client, smart, 'AirPods Pro 2', sort='price_asc')['items']]
    assert prices == sorted(prices)


def test_exclusion_conflict_unknown_and_cleared_with_budget(client):
    login(client, 'seller')
    clear = add(client, '头戴式耳机')
    unknown = add(client, '便携耳机')
    conflict = add(client, '入耳式耳机')
    expensive = add(client, '头戴式耳机新版', price=350)
    items = search(client, True, '300以内耳机，不要入耳式')['items']
    tiers = {i['id']: i['search_tier'] for i in items}
    assert tiers[clear] == 'exact' and tiers[unknown] == 'possible'
    assert list(tiers).index(clear) < list(tiers).index(unknown)
    assert not {conflict, expensive}.intersection(tiers)


@pytest.mark.parametrize('smart', [False, True])
def test_joined_and_split_terms_keep_same_possible_answers(client, smart):
    login(client, 'seller')
    category = '课程资料与书籍'
    complete = add(client, '高数新版课本', category=category)
    maybe = add(client, '高数新版资料', category=category)
    accessory = add(client, '高数教材配套笔记', category=category)
    joined = search(client, smart, '高等数学教材')['items']
    split = search(client, smart, '高等数学 教材')['items']
    assert joined == split
    assert {i['id']: i['search_tier'] for i in joined if i['id'] in {complete, maybe, accessory}} == {
        complete: 'exact', maybe: 'possible', accessory: 'related',
    }


def test_plain_sql_shortlist_keeps_unicode_tags_and_literal_punctuation(client):
    login(client, 'seller')
    tagged = add(client, '规则回归商品', tags=['索引_100%'])
    add(client, '索引X100元')
    rows = search(client, False, '索引_100%')['items']
    assert [(i['id'], i['search_tier']) for i in rows] == [(tagged, 'possible')]


def test_accessory_requested_directly_and_included_with_main_product():
    item = SimpleNamespace(id='a', title='显示器支架', description='', tags=[])
    def tier(*terms):
        return search_tier(LexicalQuery(terms).score(item, {}))
    assert tier('显示器') == 'related'
    assert tier('显示器支架') == 'exact'
    assert tier('支架') == 'exact'
    item.title = '显示器带支架'
    assert tier('显示器') == 'exact'


def test_buyer_keeps_possible_but_skips_pure_alternatives_with_bound(client, app):
    login(client, 'seller')
    exact = add(client, 'AirPods Pro 2')
    unknown = add(client, '苹果耳机', price=10)
    other = add(client, 'AirPods Pro 3', price=1)
    accessory = add(client, 'AirPods Pro 2 保护套', price=1)
    for n in range(10):
        add(client, f'便携耳机 {n}')
    settings = SimpleNamespace(embedding_mode='local', ai_mode='remote', demo_mode=True)
    spec = SimpleNamespace(keywords=['AirPods Pro 2'], excluded_keywords=[])
    with app.state.session_factory() as db:
        pairs = recall_candidates_for_intent(db, spec, settings, limit=50)
    ids = [i['id'] for i, _ in pairs]
    assert len(ids) == 10 and ids[0] == exact and unknown in ids
    assert other not in ids and accessory not in ids


def test_requested_accessory_needs_some_evidence_of_accessory():
    plan = LexicalQuery(['MacBook充电器'])
    def score(title):
        return plan.score(SimpleNamespace(id='a', title=title, description='', tags=[]), {})
    assert score('MacBook Air') is None
    assert score('MacBook充电器') > 0
    assert score('电脑充电器') > 0


def test_combined_terms_without_legacy_catalog_and_directional_family(monkeypatch):
    from app import concepts
    monkeypatch.setattr(concepts, 'legacy_enabled', lambda: False)
    def tier(q, title):
        return search_tier(LexicalQuery([q]).score(SimpleNamespace(
            id='a', title=title, description='', tags=[]), {}))
    assert tier('高等数学教材', '高数新版课本') == 'exact'
    assert tier('耳机', 'AirPods Pro 2') == 'exact'
    assert tier('AirPods Pro 2', '耳机') == 'possible'


def test_only_wide_family_alias_and_tag_keep_possible_tier():
    item = SimpleNamespace(id='a', title='阅读灯', description='', tags=['台灯'])
    assert search_tier(LexicalQuery(['台灯']).score(item, {})) == 'possible'


def test_requested_accessory_may_explicitly_omit_host_device():
    query = LexicalQuery(['键盘接收器'])
    receiver = SimpleNamespace(id='1', title='USB键盘接收器', description='单卖接收器，不含键盘。', tags=[])
    bundle = SimpleNamespace(id='2', title='无线键盘', description='含接收器。', tags=[])
    assert query.score(receiver, {}) == 1.0
    assert 0 < query.score(bundle, {}) < query.score(receiver, {})
