"""Contracts shared by the search catalog, model configs and evaluation cases."""
from pathlib import Path

from evals.common import read_json
from scripts.build_search_benchmark import main as build_search_benchmark
from scripts.run_model_eval import main


def test_search_benchmark_rebuild_matches_checked_in_files(tmp_path):
    source = Path(__file__).resolve().parents[1] / 'search_benchmark'
    build_search_benchmark(['--output', str(tmp_path)])

    def contents(root):
        return {p.relative_to(root): p.read_text(encoding='utf-8')
                for p in root.rglob('*.json')}

    assert contents(tmp_path) == contents(source)


def test_catalog_cli_rejects_repeated_nested_price(tmp_path, capsys):
    catalog = tmp_path / 'catalog.json'
    catalog.write_text('{"items":[{"price_cents":900,"price_cents":90}]}', encoding='utf-8')
    benchmark = Path(__file__).resolve().parents[1] / 'search_benchmark'

    code = main(['validate', '--cases', str(benchmark / 'cases' / 'search-price-02.json'),
                 '--catalog', str(catalog)])

    assert code == 2
    assert 'duplicate JSON key: price_cents' in capsys.readouterr().err


def test_shared_reader_keeps_utf8_bom_and_distinct_objects(tmp_path):
    catalog = tmp_path / 'catalog.json'
    catalog.write_text('[{"id": "甲"}, {"id": "乙"}]', encoding='utf-8-sig')

    assert read_json(catalog) == [{'id': '甲'}, {'id': '乙'}]


def test_compare_rejects_repeated_manifest_and_record_keys(tmp_path, capsys):
    args = ['compare', '--baseline', str(tmp_path), '--current', str(tmp_path),
            '--output', str(tmp_path / 'comparison')]
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('{"complete":false,"complete":true}', encoding='utf-8')

    assert main(args) == 2
    assert 'duplicate JSON key: complete' in capsys.readouterr().err

    manifest.write_text('{}', encoding='utf-8')
    (tmp_path / 'records.jsonl').write_text('{}\n\n{"score":{"passed":false,"passed":true}}\n',
                                           encoding='utf-8-sig')

    assert main(args) == 2
    assert 'records.jsonl:3: duplicate JSON key: passed' in capsys.readouterr().err
    assert not (tmp_path / 'comparison').exists()
