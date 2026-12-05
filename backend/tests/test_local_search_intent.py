import pytest

from app import concepts
from app.schemas import ParsedIntent
from app.services import parse_local, understand_intent


@pytest.fixture(autouse=True)
def local_synonyms():
    with concepts.scoped_catalog(concepts.Catalog.empty(), legacy=True):
        yield


@pytest.mark.parametrize(('query', 'expected'), [
    ('同学你好，想收一个MacBook充电器，谢谢', 'MacBook充电器'),
    ('笔记本支架', '笔记本支架'),
    ('键盘接收器', '键盘接收器'),
    ('想买 iPad Pro 保护壳', 'iPad Pro保护壳'),
    ('求购鼠标垫', '鼠标垫'),
    ('有没有平板专用转接线', '平板转接线'),
])
def test_accessory_remains_requested_item(query, expected):
    assert parse_local(query).keywords == [expected]


def test_learned_device_followed_by_accessory():
    catalog = concepts.Catalog.build({'reader': {'name': '阅读器'}}, {'墨池云舟': 'reader'})
    with concepts.scoped_catalog(catalog, legacy=False):
        assert parse_local('墨池云舟的保护套').keywords == ['墨池云舟保护套']


def test_included_optional_and_excluded_accessories_keep_their_roles():
    assert parse_local('求购电脑带充电器').keywords == ['电脑']
    parsed = parse_local('求购台灯，最好有笔记本支架，不要MacBook充电器')
    assert parsed.keywords == ['台灯']
    assert parsed.preferences == ['有笔记本支架']
    assert parsed.excluded_keywords == ['MacBook充电器']
    assert set(parse_local('笔记本支架和键盘').keywords) == {'笔记本支架', '键盘'}


@pytest.mark.parametrize(('model', 'price'), [
    ('石头G20扫地机器人', 1000), ('零刻SER8迷你主机', 2000), ('CX-42显微镜', 350),
])
def test_budget_removed_without_discarding_model_digits_or_repeating_model(model, price):
    parsed = parse_local(f'{price}以内{model}')
    assert parsed.keywords == [model]
    assert parsed.max_price == price


def test_custom_parser_can_preserve_model_in_a_longer_term():
    def custom(query, settings):
        return ParsedIntent(keywords=['MacBook充电器'])

    parsed = understand_intent('MacBook充电器', None, parser=custom)
    assert parsed.keywords == ['MacBook充电器']
