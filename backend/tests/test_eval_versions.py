import json
import socket

import pytest

from eval import cli, datasets


def test_v4_retains_original_rubrics_and_answers():
    ok, details = datasets.verify_manifest(datasets.V4)
    assert ok, details
    assert len(datasets.load_pool(version=datasets.V4)) == 60
    for node in datasets.NODE_FILES:
        before = datasets.load_rows(node, version=datasets.V4)
        after = datasets.load_rows(node)
        assert [(r['id'], r['input'], r['split']) for r in before] == [
            (r['id'], r['input'], r['split']) for r in after]
    row = next(r for r in datasets.load_rows('2.4', version=datasets.V4) if r['id'] == '2.4-024')
    assert row['gold']['verdict'] == 'MATCH'
    assert all(r['rubric'] == 'recall-2' for r in datasets.load_rows('2.3', version=datasets.V4))
    with pytest.raises(ValueError, match='archived'):
        datasets.build_manifest(datasets.V4, 'now', 'test')


@pytest.mark.parametrize('flags', [[], ['--node', '2.4'], ['--node', '2.3', '--real'],
                                   ['--node', '2.3', '--fixture']])
def test_offline_rejects_model_and_fixture_runs(flags, tmp_path):
    assert cli.main(['run', '--offline', '--out', str(tmp_path), *flags]) == 2
    assert not (tmp_path / 'results.json').exists()


def test_offline_retrieval_uses_no_provider_and_does_not_swallow_failed_check(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        pytest.fail('Offline mode must not contact or resolve providers')

    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(cli, 'load_models', forbidden)
    thresholds = tmp_path / 'thresholds.json'
    thresholds.write_text(json.dumps({'2.3': {'valid_rate': {'min': 2, 'hard': True}}}), encoding='utf-8')
    args = ['run', '--offline', '--node', '2.3', '--split', 'all', '--out', str(tmp_path)]
    assert cli.main([*args, '--thresholds', str(thresholds)]) == 1
    report = cli.load_json(tmp_path / 'results.json')
    assert not report['manifest']['fixture'] and report['manifest']['offline']
    assert len(report['runs']) == 1
    run = report['runs'][0]
    assert run['node'] == '2.3' and len(run['samples']) == 30
    assert all(s['ok'] for s in run['samples'])
    assert cli.check_recorded_dataset(report)[0]
