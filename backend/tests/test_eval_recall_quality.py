"""Reference integrity and recall scoring for the offline 2.3 regression data."""

import pytest

from eval import datasets, report, runner


def query(*relevant):
    return {'rubric': 'recall-2', 'gold': {'relevant': list(relevant)}}


def sample(ranked=(), ok=True):
    return {'ok': ok, 'output': {'ranked': list(ranked)}, 'latency_ms': 0}


def test_positive_recall_and_no_match_use_distinct_denominators():
    rows = [query('a', 'b'), query('a'), query(), query(), query()]
    results = [sample(['a', 'other']), sample(ok=False), sample(), sample(['other']), sample(ok=False)]
    m = runner.summarize_recall(rows, results)
    assert m['positive_query_count'] == 2
    assert m['recall_at_10'] == 0.25
    assert m['no_match_query_count'] == 3
    assert m['no_match_accuracy'] == pytest.approx(1 / 3)
    assert m['returned_precision_at_10'] == pytest.approx(1 / 3)
    assert m['valid_rate'] == 0.6


@pytest.mark.parametrize('bad_output', [None, {}, {'ranked': ''}, {'ranked': [1]},
                                        {'ranked': ['a', 'a']}])
def test_invalid_output_is_not_a_successful_empty_ranking(bad_output):
    result = sample() | {'output': bad_output}
    m = runner.summarize_recall([query()], [result])
    assert m['no_match_accuracy'] == 0
    assert m['valid_rate'] == 0
    assert m['recall_at_10'] is None
    assert m['returned_precision_at_10'] is None
    assert report._verdict('2.3', query(), result) == (False, ['invalid_ranking'])


def test_per_case_verdict_checks_top_ten_and_empty_cases():
    assert report._verdict('2.3', query(), sample()) == (True, [])
    assert report._verdict('2.3', query(), sample(['wrong'])) == (False, ['unexpected_results'])
    ranked = [str(i) for i in range(11)]
    m = runner.summarize_recall([query('9', '10')], [sample(ranked)])
    assert m['recall_at_10'] == 0.5
    assert m['returned_precision_at_10'] == 0.1
    assert m['no_match_accuracy'] is None
    assert report._verdict('2.3', query('9', '10'), sample(ranked)) == (False, ['missing:10'])


def test_intent_and_recall_agree_on_shared_queries():
    intents = {r['input']['query']: r for r in datasets.load_rows('2.1')}
    fields = ('keywords', 'excluded_keywords', 'category', 'campus', 'max_price', 'condition_grade')
    shared = 0
    for row in datasets.load_rows('2.3'):
        intent = intents.get(row['input']['query'])
        if intent is not None:
            shared += 1
            assert row['split'] == intent['split'], row['id']
            for key in fields:
                assert row['parsed'][key] == intent['gold'][key], (row['id'], key)
    assert shared > 0


def test_corrected_recall_references():
    rows = {r['id']: r for r in datasets.load_rows('2.3')}
    assert 'l3' not in rows['2.3-004']['gold']['relevant']
    assert rows['2.3-006']['gold']['relevant'] == ['b4']
    assert 'GRE' in rows['2.3-006']['parsed']['keywords']
    assert '索尼' in rows['2.3-007']['parsed']['keywords']
    assert rows['2.3-007']['gold']['relevant'] == []
    assert rows['2.3-021']['parsed']['condition_grade'] == '全新'
    assert rows['2.3-021']['gold']['relevant'] == []


@pytest.mark.parametrize('node', ['2.1', '2.3'])
def test_approximate_prices_never_become_hard_limits(node):
    # Only these cases contain an approximate amount and no explicit second ceiling.
    rows = {r['id']: r for r in datasets.load_rows(node)}
    for suffix in ('007', '014'):
        row = rows[f'{node}-{suffix}']
        parsed = row.get('parsed', row['gold'])
        assert parsed['max_price'] is None, row['id']
        if node == '2.1':
            soft_quotes = [t for t in parsed['preferences'] if '左右' in t]
            assert soft_quotes and set(soft_quotes) <= set(parsed['gold_quotes']), row['id']


def test_intent_term_roles_and_clarification_evidence():
    rows = {r['id']: r for r in datasets.load_rows('2.1')}
    for row in rows.values():
        terms = sum((row['gold'][k] for k in ('keywords', 'excluded_keywords', 'preferences')), [])
        assert len(terms) == len(set(terms)), row['id']
        assert all(term in row['input']['query'] for term in terms), row['id']
    assert rows['2.1-013']['gold']['preferences'] == []
    grade = rows['2.1-014']['gold']
    assert '九成新' in grade['preferences'] and grade['condition_grade'] is None
    assert rows['2.1-015']['gold']['condition_grade'] == '95新'
    for id_, phrase in [('2.1-023', '不存在的东西'), ('2.1-030', '那个东西')]:
        assert rows[id_]['gold']['clarification_required']
        assert phrase in rows[id_]['gold']['gold_quotes']
    explicit_correction = rows['2.1-022']['gold']
    assert explicit_correction['max_price'] == 500
    assert not explicit_correction['clarification_required']


def test_failed_intent_output_gets_no_credit_on_nullable_fields():
    row = {'rubric': 'intent-2', 'gold': {'clarification_required': False}}
    bad = {'ok': False, 'output': None, 'latency_ms': 0}
    m = runner.summarize_intent([row], [bad])
    assert m['hard_field_exact'] == 0
    assert m['field_macro_f1'] == 0
    assert m['quote_recall'] == 0
    assert m['clarification_accuracy'] == 0


def test_revised_intent_verdict_checks_roles_and_clarification():
    row = {'rubric': 'intent-2', 'gold': {'preferences': ['静音'], 'clarification_required': True}}
    out = {'keywords': ['静音'], 'clarification': '   '}
    result = {'ok': True, 'output': out, 'latency_ms': 0}
    assert runner.summarize_intent([row], [result])['clarification_accuracy'] == 0
    ok, diff = report._verdict('2.1', row, result)
    assert not ok and set(diff) == {'keywords', 'preferences', 'clarification'}
    out.update(keywords=[], preferences=['静音'], clarification='需要哪种物品？')
    assert runner.summarize_intent([row], [result])['clarification_accuracy'] == 1
    assert report._verdict('2.1', row, result) == (True, [])


def test_legacy_rows_keep_original_rubric():
    old_intent = {'gold': {'preferences': ['静音'], 'clarification_required': True}}
    bad = {'ok': False, 'output': None, 'latency_ms': 0}
    m = runner.summarize_intent([old_intent], [bad])
    assert 'clarification_accuracy' not in m
    assert m['price_accuracy'] == 1.0
    assert report._verdict('2.1', old_intent, sample()) == (True, [])
    old_recall = {'gold': {'relevant': ['a']}}
    m = runner.summarize_recall([old_recall], [sample(['b'])])
    assert m['recall_at_10'] == 0
    assert 'no_match_accuracy' not in m
    assert report._verdict('2.3', old_recall, sample(['b'])) == (True, [])
