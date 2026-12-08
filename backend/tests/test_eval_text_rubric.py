"""Regression tests for failed item parses and explicit required phrase equivalents."""
import pytest

from app import services
from app.config import Settings
from eval import adapters, datasets, report, runner, text_rubric


def sample(output, ok=True):
    return {'ok': ok, 'output': output, 'latency_ms': 35}


def textbook(version=None):
    return next(row for row in datasets.load_rows('2.1', version=version) if row['id'] == '2.1-002')


@pytest.mark.parametrize('keywords', [['高等数学教材'], ['高等数学', '教材'], ['教材', '高等数学']])
def test_two_required_parts_and_exact_phrase_are_equivalent(keywords):
    row = textbook()
    assert row['rubric'] == text_rubric.INTENT_VERSION
    assert row['gold']['keywords'] == ['高等数学', '教材']
    assert text_rubric.validate_intent_reference(row) == []
    out = runner.fixture_output('2.1', row) | {
        'keywords': keywords, 'quotes': ['高等数学教材', '50', '燕园', '九成新'],
    }
    assert report._verdict('2.1', row, sample(out)) == (True, [])
    m = runner.summarize_intent([row], [sample(out)])
    assert m['field_macro_f1'] == m['keywords_f1'] == m['quote_recall'] == 1


@pytest.mark.parametrize(('fields', 'offender'), [
    ({'keywords': ['教材']}, 'keywords'),
    ({'keywords': ['高等数学']}, 'keywords'),
    ({'keywords': ['高等数学'], 'preferences': ['教材']}, 'keywords'),
    ({'keywords': ['高数教材']}, 'keywords'),
    ({'keywords': ['高等数学教材', '第六版']}, 'keywords'),
    ({'keywords': [], 'excluded_keywords': ['高等数学教材']}, 'keywords'),
    ({'max_price': 80}, 'max_price'),
    ({'quotes': ['高等数学', '50', '燕园', '九成新']}, 'quotes'),
])
def test_phrase_rule_does_not_relax_other_requirements(fields, offender):
    row = textbook()
    out = runner.fixture_output('2.1', row) | {'keywords': ['高等数学教材']} | fields
    passed, errors = report._verdict('2.1', row, sample(out))
    assert not passed and offender in errors
    if offender == 'keywords':
        assert runner.summarize_intent([row], [sample(out)])['keywords_f1'] < 1


def test_declaration_is_scoped_to_one_reference_and_keyword_role():
    row = textbook()
    for field in ('excluded_keywords', 'preferences'):
        out = {field: ['高等数学教材']}
        assert text_rubric.intent_terms(row, out, field) == ['高等数学教材']
    row.pop('keyword_equivalents')
    out = runner.fixture_output('2.1', row) | {'keywords': ['高等数学教材']}
    assert runner.summarize_intent([row], [sample(out)])['keywords_f1'] == 0
    assert report._verdict('2.1', row, sample(out)) == (False, ['keywords'])


@pytest.mark.parametrize('mapping', [
    {}, [], {'高数教材': ['高等数学', '教材']}, {'高等数学教材': ['教材']},
    {'高等数学教材': ['高等', '数学教材']}, {'高等数学教材': ['教材', '教材']},
    {'教材高等数学': ['教材', '高等数学']}, {'高等数学教材': [['高等数学'], '教材']},
])
def test_invalid_reference_equivalence_rejected(mapping):
    row = textbook() | {'keyword_equivalents': mapping}
    assert text_rubric.validate_intent_reference(row)
    assert any('keyword_equivalents' in msg for msg in datasets.validate_rows('2.1', [row]))


@pytest.mark.parametrize('bad', [
    sample(None, False), sample({'price': 0}, False), sample(None), sample({}),
    sample({'title': '  ', 'price': None, 'tags': []}),
])
def test_failed_or_empty_item_gets_zero_in_every_field_and_stays_in_denominator(bad):
    row = {'rubric': text_rubric.ITEM_VERSION, 'gold': {'price': 0}}
    assert report._verdict('1.1', row, bad)[0] is False
    good = sample({'price': 0})
    assert report._verdict('1.1', row, good)[0] is True
    m = runner.summarize_item([row, row], [good, bad])
    assert m.pop('p95_latency_ms') == 35
    assert all(v == 0.5 for v in m.values())


def test_v4_archived_text_references_keep_previous_scores():
    row = textbook(datasets.V4)
    assert row['rubric'] == 'intent-2'
    out = runner.fixture_output('2.1', row) | {'keywords': ['高等数学教材']}
    assert runner.summarize_intent([row], [sample(out)])['keywords_f1'] == 0
    assert report._verdict('2.1', row, sample(out)) == (False, ['keywords'])
    old = next(r for r in datasets.load_rows('1.1', version=datasets.V4) if r['id'] == '1.1-011')
    active = next(r for r in datasets.load_rows('1.1') if r['id'] == old['id'])
    assert old['gold'] == active['gold']
    assert active['rubric'] == text_rubric.ITEM_VERSION
    bad = sample(None, False)
    assert runner.summarize_item([old], [bad])['price_accuracy'] == 1
    assert runner.summarize_item([active], [bad])['price_accuracy'] == 0


@pytest.mark.parametrize('response', [None, {}, {'title': '', 'tags': []}, {'price': -1}])
def test_remote_item_eval_does_not_count_fallback_or_empty_response(monkeypatch, response):
    def remote(*args, **kwargs):
        if response is None:
            raise services.ModelUnavailable('unavailable')
        return response

    monkeypatch.setattr(services, 'chat_json', remote)
    settings = Settings(ai_mode='remote', deepseek_key='test-key', embedding_mode='local')
    local_calls = []
    monkeypatch.setattr(services, 'parse_item_local', local_calls.append)
    with pytest.raises((services.ModelUnavailable, ValueError)):
        adapters.run_item('鼠标 80 元', settings, [])
    assert local_calls == []
    if response is None:
        services.parse_item('鼠标 80 元', settings)
        assert local_calls == ['鼠标 80 元']


def test_each_equivalent_retains_all_required_terms_and_other_roles():
    terms = {}
    for row in datasets.load_rows('2.1'):
        mapping = row.get('keyword_equivalents', {})
        if not mapping:
            continue
        terms[row['id']] = mapping
        assert text_rubric.validate_intent_reference(row) == []
        for phrase, parts in mapping.items():
            out = runner.fixture_output('2.1', row)
            remaining = sorted(set(out['keywords']) - set(parts))
            out['keywords'] = [phrase, *remaining]
            assert report._verdict('2.1', row, sample(out)) == (True, [])
            assert runner.summarize_intent([row], [sample(out)])['keywords_f1'] == 1
            out['keywords'] = [*parts[1:], *remaining]
            assert report._verdict('2.1', row, sample(out)) == (False, ['keywords'])
    assert set(terms) == {f'2.1-{n:03d}' for n in (1, 2, 5, 6, 7, 11, 14, 18)}
