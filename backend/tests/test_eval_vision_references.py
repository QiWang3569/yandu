from copy import deepcopy

import pytest

from eval import datasets, report, runner, vision_rubric


def _rows(version=None):
    return {r['id']: r for r in datasets.load_rows('1.2', version=version)}


def _sample(row, **changes):
    return {'id': row['id'], 'ok': True, 'latency_ms': 42,
            'output': runner.fixture_output('1.2', row) | changes}


def test_image_revision_preserves_all_inputs_and_records_open_questions():
    current, previous = _rows(), _rows(datasets.V3)
    assert len(current) == len(previous) == 15
    for key, row in current.items():
        assert previous[key]['input'] == row['input']
        assert previous[key]['split'] == row['split']
        assert row['adjudicator'] is None and 'pending review' in row['annotator']
        assert not vision_rubric.validate_reference(row)
    assert {r['id']: r['disputed_field'] for r in current.values() if r.get('disputed_field')} == {
        '1.2-001': 'category', '1.2-007': 'status', '1.2-009': 'status', '1.2-015': 'category',
    }
    for key in ('1.2-007', '1.2-009'):
        assert current[key]['gold']['status'] == 'multiple_items'
        assert current[key]['gold']['title_keywords'] == []
    assert previous['1.2-007']['gold']['title_keywords'] == ['Linear Algebra']


@pytest.mark.parametrize(('key', 'false_name'), [('1.2-001', '微积分'), ('1.2-015', 'English Grammar')])
def test_plain_covers_accept_generic_titles_and_reject_unsupported_names(key, false_name):
    row = _rows()[key]
    for name in ('书本', '笔记本'):
        sample = _sample(row, title=name)
        assert vision_rubric.title_hit(row, sample['output'])
        assert report._verdict('1.2', row, sample)[0]
    # A title that contains a generic word can still invent the contents.
    sample = _sample(row, title=f'{false_name}书')
    assert vision_rubric.title_hit(row, sample['output'])
    assert not report._verdict('1.2', row, sample)[0]
    assert runner.summarize_vision([row], [sample])['unsupported_attribute_rate'] == 1


def test_title_diagnostic_uses_only_ready_references_and_counts_failures():
    rows = list(_rows().values())
    samples = [_sample(row) for row in rows]
    samples[0].update(ok=False, output=None)
    samples[1]['output'].update(title='黑色键盘', description='鼠标')
    samples[2]['output']['title'] = '红色单车'
    summary = runner.summarize_vision(rows, samples)
    assert summary['title_keyword_samples'] == 11
    assert summary['title_keyword_hit_rate'] == pytest.approx(9/11)
    assert summary['disputed_samples'] == 4
    cases = report.case_rows({'samples': samples, 'node': '1.2'}, rows)
    assert cases[1]['correct'] and not cases[1]['title_keyword_hit']
    assert cases[6]['title_keyword_hit'] is None
    assert '状态待人工确认' in report.render_cases(cases)
    assert '类别待人工确认' in report.render_cases(cases)
    assert runner.summarize_vision(rows[6:7], samples[6:7])['title_keyword_hit_rate'] is None


def test_archive_retains_its_historical_scoring():
    rows = list(_rows(datasets.V3).values())
    samples = [_sample(row) for row in rows]
    assert 'title_keyword_hit_rate' not in runner.summarize_vision(rows, samples)
    cases = report.case_rows({'samples': samples, 'node': '1.2'}, rows)
    assert all('title_keyword_hit' not in case for case in cases)


@pytest.mark.parametrize('changes', [
    {'title_keywords': []}, {'title_keywords': '书'}, {'title_keywords': ['书', ' 书']},
    {'title_keywords': ['']}, {'title_keywords': ['笔记本'], 'forbidden_terms': ['笔记']},
    {'category': '错误类别'}, {'status': 'unclear'}, {'status': 'unknown'}, {'uncertainties_required': 1},
])
def test_invalid_image_reference(changes):
    row = deepcopy(_rows()['1.2-001'])
    row['gold'].update(changes)
    assert vision_rubric.validate_reference(row)
