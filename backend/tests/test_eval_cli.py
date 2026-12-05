import json
import shutil

import pytest

from app import concept_learning
from app.config import Settings
from eval import adapters, cli, datasets, report, runner


def test_validate_rows_reports_structural_errors():
    rows = [
        {'id': 'x1', 'node': '1.1', 'split': 'dev', 'input': {}, 'gold': {}},
        {'id': 'x1', 'node': '2.1', 'split': 'test', 'input': {}, 'gold': {}},
        {'id': 'x2', 'node': '1.1', 'input': {}, 'gold': {}},
    ]
    problems = datasets.validate_rows('1.1', rows)
    assert any('node mismatch' in problem for problem in problems)
    assert any('bad split' in problem for problem in problems)
    assert any('missing split' in problem for problem in problems)
    assert any('duplicate id' in problem for problem in problems)


def test_validate_rows_requires_vision_files(tmp_path, monkeypatch):
    monkeypatch.setattr(datasets, 'DATASET_DIR', tmp_path)
    row = {'id': 'v1', 'node': '1.2', 'split': 'dev', 'gold': {},
           'input': {'images': [{'file': 'images/missing.jpg'}]}}
    problems = datasets.validate_rows('1.2', [row])
    assert any('missing image' in problem for problem in problems)


def test_manifest_freeze_detects_tampering(tmp_path, monkeypatch):
    data_dir = tmp_path / 'datasets'
    shutil.copytree(datasets.DATASET_DIR, data_dir)
    (data_dir / 'images' / 'one.jpg').write_bytes(b'image-bytes')
    monkeypatch.setattr(datasets, 'DATASET_DIR', data_dir)
    monkeypatch.setattr(datasets, 'MANIFEST_PATH', data_dir / 'manifest.json')
    monkeypatch.setattr(datasets, 'IMAGES_DIR', data_dir / 'images')

    manifest = datasets.build_manifest('test-v1', '2026-01-01T00:00:00Z', 'A')
    assert manifest['files']['images/one.jpg']['sha256']
    datasets.MANIFEST_PATH.write_text(json.dumps(manifest), encoding='utf-8')
    assert datasets.verify_manifest()[0] is True

    (data_dir / 'images' / 'one.jpg').write_bytes(b'tampered')
    ok, details = datasets.verify_manifest()
    assert ok is False
    assert details['mismatches'][0]['file'] == 'images/one.jpg'


def test_real_run_requires_explicit_flag(tmp_path, capsys):
    code = cli.main(['run', '--node', '1.1', '--out', str(tmp_path)])
    assert code == 2
    assert 'refusing' in capsys.readouterr().err


def test_real_run_refuses_when_manifest_does_not_match(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(datasets, 'verify_manifest', lambda: (False, {'mismatches': ['x']}))
    code = cli.main(['run', '--node', '1.1', '--out', str(tmp_path), '--real'])
    assert code == 2
    assert 'manifest mismatch' in capsys.readouterr().err


def test_check_models_marks_missing_credentials_unavailable(capsys):
    # conftest clears provider variables, so no network call is attempted.
    assert cli.main(['check-models']) == 0
    results = json.loads(capsys.readouterr().out)
    assert results
    assert {entry['status'] for entry in results.values()} == {'UNAVAILABLE'}


def test_models_config_contains_no_literal_secrets():
    config = json.loads((cli.HERE / 'models.json').read_text(encoding='utf-8'))
    for kind in ('text', 'vision', 'embedding'):
        for candidate in config[kind]:
            assert candidate['key_env'].endswith('_KEY') or candidate['key_env'].endswith('_KEY_B')
            assert set(candidate) <= {'id', 'label', 'model', 'model_env', 'base_url_env', 'key_env',
                                      'price_per_1k_input', 'price_per_1k_output'}


def test_git_state_is_recorded_for_traceability():
    assert isinstance(datasets.git_sha(), (str, type(None)))
    assert isinstance(datasets.git_dirty(), (bool, type(None)))


DUMMY_RUN = {'node': '1.1', 'candidate': 'c', 'split': 'dev', 'samples': [],
             'usage': {'calls': 0, 'input_tokens': 0, 'output_tokens': 0, 'failures': 0}}


def test_fixture_report_cannot_be_verified_as_final(tmp_path):
    report.write_report(tmp_path, {'fixture': True, 'dataset_verified': True}, [DUMMY_RUN], {})
    ok, problems = report.verify_report(tmp_path)
    assert ok is False
    assert 'fixture run cannot be a final result' in problems


def test_unverified_report_rejected(tmp_path):
    report.write_report(tmp_path, {'fixture': False, 'dataset_verified': False}, [DUMMY_RUN], {})
    ok, problems = report.verify_report(tmp_path)
    assert ok is False
    assert 'dataset hash was not verified' in problems


def test_summary_reads_checks_per_candidate():
    runs = [dict(DUMMY_RUN, candidate='a'), dict(DUMMY_RUN, candidate='b')]
    checks = {'a': {'1.1': {'valid_rate': {'value': 1.0, 'rule': {'min': 0.98}, 'pass': True}}},
              'b': {'1.1': {'valid_rate': {'value': 0.5, 'rule': {'min': 0.98}, 'pass': False}}}}
    text = report.render_summary({}, runs, checks)
    assert '| a | 1.1 | dev | valid_rate | 1.000 |' in text
    assert '| b | 1.1 | dev | valid_rate | 0.500 |' in text


def test_case_rows_counts_correct_and_wrong_examples():
    rows = [
        {'id': 'c1', 'node': '1.1', 'split': 'dev', 'input': {'raw': 'x'},
         'gold': {'category': '数码', 'price': 100, 'campus': '主校区', 'condition_grade': '95新'}},
        {'id': 'c2', 'node': '1.1', 'split': 'dev', 'input': {'raw': 'y'},
         'gold': {'category': '书籍', 'price': 20, 'campus': '主校区', 'condition_grade': '95新'}},
    ]
    run = {'node': '1.1', 'candidate': 'c', 'split': 'dev', 'samples': [
        {'id': 'c1', 'split': 'dev', 'ok': True,
         'output': {'category': '数码', 'price': 100.0, 'campus': '主校区', 'condition_grade': '95新'}},
        {'id': 'c2', 'split': 'dev', 'ok': True,
         'output': {'category': '数码', 'price': 20.0, 'campus': '主校区', 'condition_grade': '95新'}},
    ]}
    cases = report.case_rows(run, rows)
    assert [case['id'] for case in cases if case['correct']] == ['c1']
    assert [case['id'] for case in cases if not case['correct']] == ['c2']
    rendered = report.render_cases(cases)
    assert '正确 1 条：c1' in rendered
    assert '错误 1 条：c2' in rendered


def test_concept_adapter_validates_without_writing(monkeypatch):
    def proposal(item, catalog, settings, observer=None):
        return {'assignments': [{'name': '手账本', 'definition': '记录用手册',
                                 'aliases': ['笔记本'], 'evidence': '笔记本'}]}

    monkeypatch.setattr(concept_learning, 'propose', proposal)
    data = {'item': {'title': '笔记本内页 网格', 'description': '手账用', 'tags': ['笔记本']},
            'catalog': [{'name': '笔记本电脑', 'definition': '便携式计算机',
                         'category': '数码与影音', 'aliases': ['笔记本']}]}
    output = adapters.run_concept(data, Settings(), [])
    assert output['decision'] == 'reject'
    assert output['reason'] == 'alias_conflict'
    assert output['schema_valid'] is True


def test_all_current_concept_references_are_reachable_by_production_validator(monkeypatch):
    rows = datasets.load_rows('1.4')
    assert rows
    for row in rows:
        assert row['rubric'] == 'concept-3'
        assignments = [{'name': family['name'], 'parent': family['parent'], 'aliases': family['aliases'],
                        'specific_terms': family['specific_terms'],
                        'definition': '用于回归检查的商品族', 'evidence': row['input']['item']['title']}
                       for family in row['gold']['families']]
        payload = {'assignments': assignments}
        monkeypatch.setattr(concept_learning, 'propose', lambda *args, **kwargs: payload)
        output = adapters.run_concept(row['input'], Settings(), [])
        assert report._verdict('1.4', row, {'ok': True, 'output': output}) == (True, []), row['id']


@pytest.mark.parametrize('links,link_f1,alias_f1', [
    ([{'name': '耳机', 'aliases': ['AIRPODS PRO 2', '耳麦']}], 1, 1),
    ([{'name': '耳机', 'parent': '其他', 'aliases': ['AirPods']}], 0, 1),
    ([{'name': '耳机', 'aliases': ['AirPods', '其他']}], 1, 2 / 3),
    ([{'name': '耳机', 'aliases': []}, {'name': '其他', 'aliases': ['AirPods']}], 2 / 3, 0),
    ([{'name': '耳机', 'aliases': []}], 1, 0),
])
def test_v4_concept_scores_parent_and_new_alias_ownership(links, link_f1, alias_f1):
    row = next(row for row in datasets.load_rows('1.4', version=datasets.V4) if row['id'] == '1.4-009')
    sample = {'ok': True, 'output': {**runner.fixture_output('1.4', row), 'families': links},
              'latency_ms': 1}
    scores = runner.summarize_concept([row], [sample])
    assert scores['family_f1'] == pytest.approx(link_f1)
    assert scores['alias_f1'] == pytest.approx(alias_f1)
    assert report._verdict('1.4', row, sample)[0] == (link_f1 == alias_f1 == 1)


def test_always_predicting_empty_proposals_is_visible_in_concept_scores():
    rows = datasets.load_rows('1.4')
    results = [{'ok': True, 'latency_ms': 1,
                'output': {'decision': 'apply', 'reason': 'no_family', 'families': [],
                           'schema_valid': True, 'evidence_grounded': True}} for _ in rows]
    scores = runner.summarize_concept(rows, results)
    assert scores['accept_accuracy'] == 1
    assert scores['outcome_accuracy'] < 1
    assert scores['family_f1'] == scores['alias_f1'] == 0
    assert scores['family_scored_count'] == sum(bool(r['gold']['families']) for r in rows)
    assert scores['alias_scored_count'] == sum(any(f['aliases'] for f in r['gold']['families']) for r in rows)


def test_spurious_alias_counts_even_when_expected_alias_set_empty():
    row = next(row for row in datasets.load_rows('1.4') if row['id'] == '1.4-001')
    sample = {'ok': True, 'output': {**runner.fixture_output('1.4', row),
                                     'families': [{'name': '裙子', 'aliases': ['雪纺']}]},
              'latency_ms': 1}
    assert runner.summarize_concept([row], [sample])['alias_f1'] == 0
    assert report._verdict('1.4', row, sample)[0] is False


def test_concept_reference_rejects_unsupported_or_previously_known_aliases():
    row = next(row for row in datasets.load_rows('1.4') if row['id'] == '1.4-001')
    for alias in ('半身裙', '书籍', '九成新'):
        row['gold']['families'][0]['aliases'] = [alias]
        assert any('invalid reference' in problem for problem in datasets.validate_rows('1.4', [row]))


def test_case_rows_flags_ungrounded_concept_alias():
    rows = [{'id': 'k1', 'node': '1.4', 'split': 'dev',
             'input': {'item': {'title': '雪纺半身裙', 'description': '', 'tags': []}},
             'gold': {'decision': 'apply', 'reason': None,
                      'families': [{'name': '半身裙', 'parent': '裙子', 'aliases': []}]}}]
    run = {'node': '1.4', 'candidate': 'c', 'split': 'dev', 'samples': [
        {'id': 'k1', 'split': 'dev', 'ok': True,
         'output': {'decision': 'apply', 'reason': 'learned',
                    'families': [{'name': '半身裙', 'parent': '裙子', 'aliases': ['连衣裙']}],
                    'aliases': ['连衣裙'], 'evidence_grounded': True}}]}
    cases = report.case_rows(run, rows)
    assert cases[0]['correct'] is False
    assert any(problem.startswith('ungrounded_alias') for problem in cases[0]['differences'])


@pytest.mark.parametrize('record', [
    '{"input":{"price":1,"price":2}}',
    '{"input":{"price":NaN}}',
    '{"input":{"price":Infinity}}',
    '{"input":{"price":-Infinity}}',
    '{"input":{"price":1e999}}',
    '[]',
])
def test_invalid_jsonl_has_precise_location(tmp_path, record):
    path = tmp_path / 'sample.jsonl'
    path.write_text('{}\n' + record, encoding='utf-8')
    with pytest.raises(ValueError, match='sample.jsonl:2:'):
        datasets.read_rows(path)


def test_dry_run_fails_if_manifest_does_not_match(monkeypatch):
    monkeypatch.setattr(datasets, 'verify_manifest', lambda: (False, {}))
    assert cli.main(['dry-run', '--split', 'all']) == 2


def test_manifest_normalizes_jsonl_line_endings(tmp_path):
    path = tmp_path / 'vision_1_2.jsonl'
    path.write_bytes(b'{}\n{}\n')
    current = datasets.file_sha256(path)
    legacy = datasets.file_sha256(path, datasets.V3)
    path.write_bytes(b'{}\r\n{}\r\n')
    assert datasets.file_sha256(path) == current
    assert datasets.file_sha256(path, datasets.V3) == legacy
    assert current != legacy
    assert datasets.verify_manifest(datasets.V3)[0]


def test_same_intent_cannot_cross_partitions_with_formatting_variations():
    a = {'keywords': ['USB', '灯'], 'max_price': 120}
    b = {'keywords': [' 灯 ', 'ｕｓｂ'], 'max_price': 120.0}
    rows = [
        {'id': 'a', 'node': '2.4', 'split': 'dev', 'input': {'intent': a}},
        {'id': 'b', 'node': '2.4', 'split': 'sealed_test', 'input': {'intent': b}},
    ]
    assert datasets.partition_errors(rows) == ['intent crosses splits: a / b']


def test_current_review_groups_and_reference_changes():
    rows = datasets.load_rows('2.4')
    old = datasets.load_rows('2.4', version=datasets.V3)
    assert [r['id'] for r in rows] == [r['id'] for r in old]
    assert datasets.partition_errors(old)
    assert datasets.partition_errors(rows) == []
    assert len(datasets.load_rows('2.4', 'dev')) == 10
    assert len(datasets.load_rows('2.4', 'sealed_test')) == 20
    by_id = {row['id']: row for row in rows}
    for suffix in ('008', '015', '018', '025', '030'):
        assert by_id[f'2.4-{suffix}']['gold']['verdict'] == 'NO_MATCH'
    assert by_id['2.4-013']['gold']['preference_missing'] is False


def test_active_dataset_verified_for_regression_only():
    ok, details = datasets.verify_manifest()
    assert ok, details
    assert details['purpose'] == 'regression_only'
    assert 'previously inspected' in report.render_summary({'dataset_purpose': details['purpose']}, [], {})


def test_freeze_rejects_existing_intent_reintroduced_across_splits(monkeypatch):
    original = datasets.read_rows

    def changed_rows(path):
        rows = original(path)
        if path.name == 'review_2_4.jsonl':
            rows[0]['split'] = 'dev'
        return rows

    monkeypatch.setattr(datasets, 'read_rows', changed_rows)
    with pytest.raises(ValueError, match='intent crosses splits'):
        datasets.build_manifest('proposed', 'today', 'test')


def test_archived_report_is_compared_to_its_own_references(tmp_path, capsys):
    directory = cli.HERE.parents[1] / 'reports/eval/2026-11-23-selected-sealed-text-primary'
    assert cli.main(['verify', str(directory)]) == 0
    assert cli.main(['cases', '--report', str(directory), '--node', '2.4']) == 0
    verdicts = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert verdicts['wrong'] == ['2.4-015', '2.4-024', '2.4-025', '2.4-030']

    record = cli.load_json(directory / 'results.json')
    record['runs'][0]['samples'].pop()
    ok, details = cli.check_recorded_dataset(record)
    assert not ok and 'sample_list_mismatch' in details

    record = cli.load_json(directory / 'results.json')
    record['manifest']['dataset_sha']['review_2_4.jsonl'] = 'wrong'
    (tmp_path / 'results.json').write_text(json.dumps(record), encoding='utf-8')
    assert cli.main(['verify', str(tmp_path)]) == 1
    assert cli.main(['cases', '--report', str(tmp_path), '--node', '2.4']) == 2


def test_run_cannot_overwrite_another_dataset_version(tmp_path):
    previous = tmp_path / 'results.json'
    original = json.dumps({'manifest': {'dataset_version': datasets.V3}})
    previous.write_text(original, encoding='utf-8')
    assert cli.main(['run', '--node', '2.3', '--fixture', '--out', str(tmp_path)]) == 2
    assert previous.read_text(encoding='utf-8') == original


@pytest.mark.parametrize('family,passes,recall', [
    ({'name': '耳机', 'specific_terms': ['AIRPODS PRO 2']}, True, 1),
    ({'name': '耳机', 'aliases': ['AirPods Pro 2']}, False, 0),
    ({'name': '耳机', 'specific_terms': ['AirPods']}, False, 0),
    ({'name': '耳机', 'specific_terms': ['AirPods Pro 3']}, False, 0),
    ({'name': '音箱', 'specific_terms': ['AirPods Pro 2']}, False, 0),
    ({'name': '耳机', 'specific_terms': ['AirPods Pro 2'], 'aliases': ['AirPods']}, False, 1),
])
def test_v5_concept_requires_specific_model_and_family(family, passes, recall):
    row = next(row for row in datasets.load_rows('1.4') if row['id'] == '1.4-009')
    sample = {'ok': True, 'output': {**runner.fixture_output('1.4', row), 'families': [family]},
              'latency_ms': 1}
    scores = runner.summarize_concept([row], [sample])
    assert scores['specific_term_gold_count'] == 1
    assert scores['specific_term_recall'] == recall
    assert report._verdict('1.4', row, sample)[0] is passes


def test_specific_term_scores_preserve_manufacturer_and_model_variants_only():
    row = next(row for row in datasets.load_rows('1.4') if row['id'] == '1.4-011')
    gold = runner.fixture_output('1.4', row)
    for name, passes in [('米家台灯 Pro', True), ('小米米家台灯 Pro', True), ('米家台灯', False)]:
        out = {**gold, 'families': [{'name': '台灯', 'specific_terms': [name]}]}
        assert report._verdict('1.4', row, {'ok': True, 'output': out})[0] is passes
