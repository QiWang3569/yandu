"""Regression coverage for the application-backed 2.3 node and sparse judgments."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import concepts, search
from eval import adapters, datasets, recall_adapter, recall_rubric, report, runner


def query(strict=(), possible=(), secondary=(), forbidden=()):
    return {
        'id': 'case', 'rubric': recall_rubric.VERSION,
        'gold': dict(zip(recall_rubric.LABELS, map(list, (strict, possible, secondary, forbidden)))),
    }


def sample(ranked=(), buyer=None, exact=()):
    return {
        'ok': True, 'latency_ms': 2, 'id': 'case',
        'output': {'ranked': list(ranked), 'buyer_ranked': list(ranked[:10] if buyer is None else buyer),
                   'tiers': {i: 'exact' if i in exact else 'related' for i in ranked}},
    }


def test_head_and_full_recall_have_distinct_meanings():
    row = query(['a'], ['p'])
    out = sample(['p', *(str(i) for i in range(9)), 'a'])
    m = runner.summarize_recall([row], [out])
    assert m['recall_at_10'] == m['display_strict_mrr_at_10'] == 0
    assert m['display_strict_recall'] == m['display_possible_recall'] == m['display_answer_recall'] == 1
    assert m['display_missed_count'] == 0
    assert m['buyer_missed_strict_count'] == m['buyer_missed_count'] == 1
    assert m['buyer_possible_recall'] == 1
    assert m['buyer_answer_recall'] == 0.5
    assert report._verdict('2.3', row, out) == (False, ['display_late_strict:a', 'buyer_missed_strict:a'])


def test_sparse_judgments_do_not_reject_secondary_results_or_guess_unknown_labels():
    row = query(['a'], ['p'], ['s'])
    out = sample(['a', 'unk', 'p', 's'], exact=['a', 'unk'])
    m = runner.summarize_recall([row], [out])
    assert m['display_strict_judged_precision_at_3'] == 0.5
    assert m['display_answer_judged_precision_at_3'] == 1
    assert m['display_judged_fraction_at_3'] == pytest.approx(2 / 3)
    assert m['display_weak_as_exact_count'] == 0
    assert m['display_unjudged_count'] == m['display_unjudged_as_exact_count'] == 1
    assert report._verdict('2.3', row, out) == (True, [])
    assert recall_rubric.diagnostics(row['gold'], out['output'])['display_unjudged'] == ['unk']
    blank = query(secondary=['s'])
    assert report._verdict('2.3', blank, sample(['s', 'other'])) == (True, [])
    m = runner.summarize_recall([blank], [sample(['other'])])
    assert m['display_answer_judged_precision_at_3'] is None
    assert m['display_answer_recall'] is None
    assert 'no_match_accuracy' not in m


def test_risk_diagnostics_have_ids():
    row = query(['a'], ['p', 'p2'], ['s'], ['f'])
    out = sample(['p', 's', 'f'], buyer=['a'], exact=['s', 'p'])
    m = runner.summarize_recall([row], [out])
    assert m['display_missed_count'] == 2
    assert m['display_forbidden_count'] == 1
    assert m['display_weak_as_exact_count'] == 2
    assert report._verdict('2.3', row, out)[1] == [
        'display_missed_strict:a', 'display_missed_possible:p2', 'display_forbidden:f',
        'display_weak_as_exact:p,s', 'buyer_missed_possible:p,p2',
    ]


@pytest.mark.parametrize('bad', [
    {'ranked': None}, {'ranked': ['a', 'a']}, {'tiers': {}}, {'tiers': {'a': 'unknown'}},
    {'buyer_ranked': ['a', 'a']}, {'buyer_ranked': [str(n) for n in range(11)]},
])
def test_invalid_path_zeroes_both_recall_scores(bad):
    out = sample(['a'])
    out['output'].update(bad)
    row = query(possible=['a'])
    m = runner.summarize_recall([row], [out])
    assert m['valid_rate'] == m['display_possible_recall'] == m['buyer_possible_recall'] == 0
    assert m['display_missed_count'] == m['buyer_missed_count'] == 1
    assert report._verdict('2.3', row, out)[1] == ['invalid_ranking']


def test_rejects_incomplete_batch():
    row = query(['a'])
    for rows, samples in [([row], []), ([row, row | {'rubric': 'recall-2'}], [sample(), sample()]),
                          ([row], [sample() | {'id': 'other'}])]:
        with pytest.raises(ValueError):
            runner.summarize_recall(rows, samples)


def test_reference_integrity():
    rows = datasets.load_rows('2.3')
    ids = {item['id'] for item in datasets.load_pool()}
    for row in rows:
        assert recall_rubric.validate_reference(row, ids) == []
        assert row['annotator'].startswith('AI-') and row['adjudicator'] is None
    assert recall_rubric.validate_reference(query(['a'], ['a']), {'a'})
    assert recall_rubric.validate_reference(query(possible=['missing']), {'a'})


def test_uses_app_search_pages_and_limited_pre_review_buyer(monkeypatch):
    mouse = next(item for item in datasets.load_pool() if item['id'] == 'm1')
    pool = [mouse | {'id': f'm{i:02}'} for i in range(14)]
    row = next(r for r in datasets.load_rows('2.3') if r['id'] == '2.3-022')
    # The retrieval path must never consult the answer labels.
    row.pop('gold')
    pages, limits = [], []
    actual_search, actual_buyer = search.search_items_by_intent, search.recall_candidates_for_intent

    def search_spy(db, parsed, settings, **kw):
        assert db.bind.url.database == ':memory:'
        pages.append((kw['page'], kw['size']))
        return actual_search(db, parsed, settings, **kw)

    def buyer_spy(db, parsed, settings, **kw):
        assert db.bind.url.database == ':memory:'
        assert settings.ai_mode == 'remote' and settings.embedding_mode == 'local'
        limits.append(kw['limit'])
        return actual_buyer(db, parsed, settings, **kw)

    monkeypatch.setattr(search, 'search_items_by_intent', search_spy)
    monkeypatch.setattr(search, 'recall_candidates_for_intent', buyer_spy)
    sink = []
    out = adapters.run_recall(row, pool, sink)
    assert set(out['ranked']) == {item['id'] for item in pool}
    assert len(out['buyer_ranked']) == 10
    assert set(out['tiers'].values()) == {'exact'}
    assert pages == [(1, 12), (2, 12)] and limits == [10]
    assert sink[0]['model'] == recall_adapter.VERSION


def test_rejects_impossible_page_count(monkeypatch):
    monkeypatch.setattr(search, 'search_items_by_intent', lambda *_, **kw: ([], 1))
    with pytest.raises(ValueError, match='pagination'):
        adapters.run_recall(datasets.load_rows('2.3')[0], datasets.load_pool(), [])


def test_catalog_isolation_is_scoped_and_exceptions_restore_context():
    outer = concepts.Catalog.empty()
    original, orig_legacy = concepts.current(), concepts.legacy_enabled()
    with concepts.scoped_catalog(outer, legacy=False):
        with pytest.raises(RuntimeError), recall_adapter.inventory([]):
            assert concepts.current() is not outer and not concepts.current().concepts
            assert concepts.legacy_enabled()
            with ThreadPoolExecutor(max_workers=1) as workers:
                assert workers.submit(concepts.current).result() is original
                assert workers.submit(concepts.legacy_enabled).result() == orig_legacy
            raise RuntimeError()
        assert concepts.current() is outer
        assert not concepts.legacy_enabled()
    assert concepts.current() is original
    assert concepts.legacy_enabled() == orig_legacy
