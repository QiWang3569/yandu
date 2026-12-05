"""The synthetic inventory must preserve the fields and units used for scoring."""
import json

import pytest

from eval import datasets, recall_adapter


@pytest.fixture
def pool_row():
    return next(row for row in datasets.load_pool() if row['id'] == 'm1')


@pytest.mark.parametrize(('field', 'bad_value'), [
    ('price', 39.999), ('price', -1), ('price', '39.90'), ('price', True),
    ('category', '未知品类'), ('campus', '不存在的校区'), ('condition_grade', '九成半'),
    ('tags', ['鼠标', '鼠标']), ('tags', '鼠标'), ('id', ' m1 '), ('id', []),
])
def test_pool_file_rejects_bad_fields_with_source_location(tmp_path, monkeypatch, pool_row, field, bad_value):
    row = pool_row | {field: bad_value}
    source = tmp_path / datasets.POOL_FILE
    source.write_text('\n' + json.dumps(row, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(datasets, 'DATASET_DIR', tmp_path)
    with pytest.raises(ValueError, match=r'items_pool_2_3\.jsonl:2') as error:
        datasets.load_pool()
    assert field in str(error.value)


def test_pool_requires_a_complete_snapshot_and_unique_ids(pool_row):
    for key in ('title', 'description', 'tags', 'condition_grade', 'category', 'price', 'campus', 'id'):
        incomplete = {field: value for field, value in pool_row.items() if field != key}
        assert key in datasets.validate_pool([incomplete])[0]
    assert 'duplicate id' in datasets.validate_pool([pool_row, pool_row])[0]
    assert datasets.validate_pool([])


def test_freeze_and_replay_both_reject_fractional_cents(tmp_path, monkeypatch, pool_row):
    from shutil import copytree

    target = tmp_path / 'datasets'
    copytree(datasets.DATASET_DIR, target)
    rows = (target / datasets.POOL_FILE).read_text(encoding='utf-8').splitlines()
    row = pool_row | {'price': 39.999}
    rows[0] = json.dumps(row, ensure_ascii=False)
    (target / datasets.POOL_FILE).write_text('\n'.join(rows) + '\n', encoding='utf-8')
    monkeypatch.setattr(datasets, 'DATASET_DIR', target)
    with pytest.raises(ValueError, match=r'items_pool_2_3\.jsonl:1'):
        datasets.build_manifest('fixture', '2026-12-05', 'test')
    with pytest.raises(ValueError, match='price'):
        with recall_adapter.inventory([row]):
            pytest.fail('invalid inventory reached the retrieval function')


@pytest.mark.parametrize(('price', 'cents'), [(0, 0), (0.29, 29), (39.9, 3990)])
def test_legal_prices_preserve_cents_and_short_snapshot_descriptions(pool_row, price, cents):
    result = recall_adapter._item(pool_row | {'price': price, 'description': '蓝牙耳机'})
    assert result.price_cents == cents
    assert result.description == '蓝牙耳机'
