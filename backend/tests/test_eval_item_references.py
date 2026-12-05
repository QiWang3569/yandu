from app.schemas import CAMPUSES, CATEGORIES, CONDITIONS
from eval.datasets import V3, load_rows


def test_item_references_fit_publication_domains():
    for row in load_rows('1.1'):
        gold = row['gold']
        for field, choices in (('category', CATEGORIES), ('campus', CAMPUSES), ('condition_grade', CONDITIONS)):
            assert gold[field] is None or gold[field] in choices, row['id']
        price = gold['price']
        assert price is None or (type(price) in (int, float) and 0 <= price <= 999999), row['id']
        tags = gold['tags']
        assert isinstance(tags, list) and len(set(tags)) == len(tags) <= 8, row['id']
        assert all(isinstance(t, str) and t.strip() == t and t for t in tags), row['id']
        assert isinstance(gold['clarification_required'], bool), row['id']


def test_distinguish_corrected_ambiguous_and_free_prices():
    rows = {row['id']: row for row in load_rows('1.1')}
    assert rows['1.1-011']['gold']['price'] is None  # 面议
    assert rows['1.1-012']['gold']['price'] == 0  # 免费送
    assert rows['1.1-015']['gold']['clarification_required'] is True  # 成色冲突
    corrected = rows['1.1-016']
    assert '不对，是 450 元' in corrected['input']['raw']
    assert corrected['gold']['price'] == 450 and not corrected['gold']['clarification_required']
    historical = next(row for row in load_rows('1.1', version=V3) if row['id'] == corrected['id'])
    assert historical['gold']['price'] is None and historical['gold']['clarification_required']
    assert corrected['adjudicator'] is None and 'pending review' in corrected['annotator']
