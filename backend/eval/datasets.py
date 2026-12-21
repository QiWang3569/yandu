"""Dataset loading, splitting and SHA-256 freezing."""
import hashlib
import json
import math
import subprocess
import unicodedata
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

DATASET_DIR = Path(__file__).resolve().parent / 'datasets'
MANIFEST_PATH = DATASET_DIR / 'manifest.json'

NODE_FILES = {
    '1.1': 'item_text_1_1.jsonl',
    '1.2': 'vision_1_2.jsonl',
    '2.1': 'intent_2_1.jsonl',
    '2.3': 'recall_2_3.jsonl',
    '2.4': 'review_2_4.jsonl',
    '1.4': 'concepts_1_4.jsonl',
}
POOL_FILE = 'items_pool_2_3.jsonl'
IMAGES_DIR = DATASET_DIR / 'images'
SPLITS = ('dev', 'sealed_test')
V3 = '2026-11-23-v3'
V4 = '2026-12-05-v4'
FINAL = '2026-12-21-final-v1'
ARCHIVES = {V3: 'v3', V4: 'v4'}
FINAL_DIR = 'final-v1'
VERSIONED = {**ARCHIVES, FINAL: FINAL_DIR}
PURPOSE = 'regression_only'
FINAL_PURPOSE = 'independent_final_test'


def file_sha256(path, version=None):
    content = path.read_bytes()
    if path.suffix == '.jsonl':
        content = content.replace(b'\r\n', b'\n')
        if version == V3 and path.name == NODE_FILES['1.2']:
            # Reconstruct the Windows bytes used by the frozen v3 vision digest.
            content = content.replace(b'\n', b'\r\n')
    return hashlib.sha256(content).hexdigest()


def manifest_path(version=None):
    if version in VERSIONED:
        return DATASET_DIR / VERSIONED[version] / 'manifest.json'
    return MANIFEST_PATH


def data_path(name, version=None):
    if version in VERSIONED and name.endswith('.jsonl'):
        return DATASET_DIR / VERSIONED[version] / name
    return DATASET_DIR / name


def manifest_hashes(manifest):
    return {name: meta['sha256'] for name, meta in manifest['files'].items()}


def git_sha():
    try:
        return subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def git_dirty():
    try:
        result = subprocess.run(['git', 'status', '--porcelain'], capture_output=True, text=True,
                                check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return bool(result)


def _distinct_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate field {key!r}')
        result[key] = value
    return result


def _finite_number(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f'non-finite number {value}')
    return result


def read_rows(path):
    rows = []
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line, object_pairs_hook=_distinct_fields, parse_constant=_finite_number,
                             parse_float=_finite_number)
            if not isinstance(row, dict):
                raise ValueError('expected a JSON object')
        except ValueError as exc:
            raise ValueError(f'{path.name}:{number}: {exc}') from exc
        row['_line'] = number
        rows.append(row)
    return rows


def load_rows(node, split='all', version=None):
    if node not in NODE_FILES:
        raise KeyError(f'unknown node {node}')
    rows = read_rows(data_path(NODE_FILES[node], version))
    if split in (None, 'all'):
        return rows
    if split not in SPLITS:
        raise ValueError(f'unknown split {split}')
    return [row for row in rows if row.get('split') == split]


def validate_pool(rows):
    from .pool_schema import PoolItem

    errors = []
    seen = set()
    if not rows:
        errors.append(f'{POOL_FILE} has no items')
    for row in rows:
        try:
            item = PoolItem.from_row(row)
            if item.id in seen:
                raise ValueError(f'duplicate id {item.id}')
            seen.add(item.id)
        except ValueError as exc:
            errors.append(f"{POOL_FILE}:{row.get('_line', '?')} ({row.get('id', '?')}): {exc}")
    return errors


def load_pool(version=None):
    rows = read_rows(data_path(POOL_FILE, version))
    errors = validate_pool(rows)
    if errors:
        raise ValueError('\n'.join(errors))
    return rows


def normalized_text(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def intent_key(intent):
    """Ordering and spelling variants must not split one demand across partitions."""
    price = intent.get('max_price')
    groups = tuple(
        frozenset(normalized_text(term) for term in intent.get(field) or [])
        for field in ('keywords', 'excluded_keywords', 'preferences')
    )
    return (normalized_text(intent.get('category') or ''),
            normalized_text(intent.get('campus') or '不限校区'),
            normalized_text(intent.get('condition_grade') or ''),
            Decimal(str(price)) if price is not None else None, *groups)


def partition_errors(rows):
    """Compare complete files before filtering a split, including shared queries in 2.1/2.3."""
    groups = {}
    errors = []
    for row in rows:
        data = row.get('input', {})
        node = row.get('node')
        keys = []
        try:
            if node in ('2.1', '2.3'):
                keys.append(('query', normalized_text(data['query'])))
            if node == '2.1':
                keys.append(('intent', intent_key(row['gold'])))
            if node == '2.3':
                keys.append(('intent', intent_key(row['parsed'])))
            if node == '2.4':
                keys.append(('intent', intent_key(data['intent'])))
        except (KeyError, TypeError, AttributeError, InvalidOperation) as exc:
            errors.append(f"{row.get('id')} invalid grouping fields: {exc}")
            continue
        for key in keys:
            first = groups.setdefault(key, row)
            if row['split'] != first['split']:
                errors.append(f"{key[0]} crosses splits: {first['id']} / {row['id']}")
    return errors


def validate_rows(node, rows):
    """Structural checks that must hold before any paid call is made."""
    errors = []
    seen = set()
    for row in rows:
        for key in ('id', 'node', 'split', 'input', 'gold'):
            if key not in row:
                errors.append(f'{node}:{row.get("id") or row.get("_line", "?")} missing {key}')
        if row.get('node') != node:
            errors.append(f'{node}:{row.get("id")} node mismatch {row.get("node")}')
        if row.get('split') not in SPLITS:
            errors.append(f'{node}:{row.get("id")} bad split {row.get("split")}')
        if not isinstance(row.get('id'), str) or not row['id'].strip():
            errors.append(f'{node} missing or invalid id')
            continue
        if not isinstance(row.get('input'), dict) or not isinstance(row.get('gold'), dict):
            errors.append(f'{node}:{row["id"]} input and gold must be objects')
            continue
        if row.get('id') in seen:
            errors.append(f'{node}:{row.get("id")} duplicate id')
        seen.add(row.get('id'))
        if node == '2.1':
            from .text_rubric import validate_intent_reference
            errors.extend(validate_intent_reference(row))
        if node == '1.4':
            from .concept_rubric import validate_reference
            errors.extend(validate_reference(row))
        if node == '1.2':
            for image in row.get('input', {}).get('images', []):
                name = image.get('file')
                if name and not (DATASET_DIR / name).is_file():
                    errors.append(f'{node}:{row.get("id")} missing image {name}')
    return errors


def dataset_errors(rows_by_file):
    from . import concept_rubric, recall_rubric, text_rubric, vision_rubric

    errors = []
    samples = []
    for node, name in NODE_FILES.items():
        rows = rows_by_file[name]
        if not rows:
            errors.append(f'{name} has no samples')
        errors.extend(validate_rows(node, rows))
        samples.extend(rows)
    if errors:
        return errors
    errors.extend(partition_errors(samples))
    rubrics = {'1.1': text_rubric.ITEM_VERSION, '1.4': concept_rubric.VERSION,
               '2.1': text_rubric.INTENT_VERSION, '2.3': recall_rubric.VERSION, '2.4': 'review-2'}
    for node, version in rubrics.items():
        for row in rows_by_file[NODE_FILES[node]]:
            if row.get('rubric') != version:
                errors.append(f"{row['id']} requires rubric {version}")
    for row in rows_by_file[NODE_FILES['1.2']]:
        errors.extend(vision_rubric.validate_reference(row))
    for row in samples:
        if 'pending review' in str(row.get('annotator')) and row.get('adjudicator'):
            errors.append(f"{row['id']} pending review but has an adjudicator")
        if str(row.get('annotator')).startswith('AI-'):
            if not isinstance(row.get('rationale'), str) or not row['rationale'].strip():
                errors.append(f"{row['id']} missing rationale")
    pool = rows_by_file[POOL_FILE]
    pool_errors = validate_pool(pool)
    if pool_errors:
        errors.extend(pool_errors)
    else:
        ids = {item['id'] for item in pool}
        for row in rows_by_file[NODE_FILES['2.3']]:
            errors.extend(recall_rubric.validate_reference(row, ids))
    for row in rows_by_file[NODE_FILES['2.4']]:
        gold = row['gold']
        if (gold.get('verdict') not in ('MATCH', 'UNCERTAIN', 'NO_MATCH')
                or not isinstance(gold.get('preference_missing'), bool)
                or (gold.get('preference_missing') and gold['verdict'] == 'NO_MATCH')):
            errors.append(f"{row['id']} inconsistent review gold")
    return errors


def build_manifest(version, frozen_at, annotator):
    if version in ARCHIVES:
        raise ValueError(f'{version} is archived')
    files = {}
    rows_by_file = {}
    samples = []
    for name in (*NODE_FILES.values(), POOL_FILE):
        path = DATASET_DIR / name
        if not path.exists():
            raise FileNotFoundError(path)
        rows = rows_by_file[name] = read_rows(path)
        annotators = sorted({row.get('annotator') for row in rows if row.get('annotator')})
        files[name] = {'sha256': file_sha256(path), 'rows': len(rows), 'annotators': annotators}
        if name != POOL_FILE:
            files[name]['splits'] = dict(Counter(row.get('split') for row in rows))
            samples.extend(rows)
    problems = dataset_errors(rows_by_file)
    if problems:
        raise ValueError('; '.join(problems))
    for path in sorted(IMAGES_DIR.glob('*.jpg')):
        files[f'images/{path.name}'] = {'sha256': file_sha256(path), 'bytes': path.stat().st_size}
    return {
        'schema': 2,
        'version': version,
        'frozen_at': frozen_at,
        'git_sha_at_freeze': git_sha(),
        'frozen_by': annotator,
        'purpose': PURPOSE,
        'source_version': V4,
        'hash_format': 'sha256; LF for JSONL, raw bytes for images',
        'splits': dict(Counter(row.get('split') for row in samples)),
        'files': files,
    }


def build_version_manifest(version, frozen_at, annotator):
    if version != FINAL:
        raise ValueError(f'{version} is not the final test dataset')
    base = DATASET_DIR / VERSIONED[version]
    files = {}
    rows_by_file = {}
    samples = []
    for name in (*NODE_FILES.values(), POOL_FILE):
        path = base / name
        if not path.exists():
            raise FileNotFoundError(path)
        rows = rows_by_file[name] = read_rows(path)
        annotators = sorted({row.get('annotator') for row in rows if row.get('annotator')})
        files[name] = {'sha256': file_sha256(path), 'rows': len(rows), 'annotators': annotators}
        if name != POOL_FILE:
            files[name]['splits'] = dict(Counter(row.get('split') for row in rows))
            samples.extend(rows)
    problems = dataset_errors(rows_by_file)
    if problems:
        raise ValueError('; '.join(problems))
    for path in sorted((base / 'images').glob('*.jpg')):
        key = f'{VERSIONED[version]}/images/{path.name}'
        files[key] = {'sha256': file_sha256(path), 'bytes': path.stat().st_size}
    return {
        'schema': 2,
        'version': version,
        'frozen_at': frozen_at,
        'git_sha_at_freeze': git_sha(),
        'frozen_by': annotator,
        'purpose': FINAL_PURPOSE,
        'source_version': 'independent synthetic set authored and frozen before a single run',
        'hash_format': 'sha256; LF for JSONL, raw bytes for images',
        'splits': dict(Counter(row.get('split') for row in samples)),
        'files': files,
    }


def verify_manifest(version=None, report_hashes=None):
    """Return (ok, details). Any mismatch invalidates a real run."""
    path = manifest_path(version)
    if not path.exists():
        return False, {'manifest': 'missing'}
    manifest = json.loads(path.read_text(encoding='utf-8'))
    if version is not None and version != manifest.get('version'):
        return False, {'unknown_version': version}
    names = set(NODE_FILES.values()) | {POOL_FILE}
    if version in ARCHIVES:
        # Both archived datasets share the same 15 JPEGs. Ignore later additions.
        names.update(f'images/1.2-{n:03}.jpg' for n in range(1, 16))
    elif version == FINAL:
        names.update(f'{FINAL_DIR}/images/{image.name}'
                     for image in (DATASET_DIR / FINAL_DIR / 'images').glob('*.jpg'))
    else:
        names.update(f'images/{image.name}' for image in IMAGES_DIR.glob('*.jpg'))
    if names != set(manifest.get('files', {})):
        return False, {'file_list_difference': sorted(names ^ set(manifest.get('files', {})))}
    if report_hashes is not None and report_hashes != manifest_hashes(manifest):
        return False, {'report_hash_mismatch': version}
    details = {'version': manifest.get('version'), 'purpose': manifest.get('purpose', 'historical'),
               'mismatches': [], 'missing': []}
    for name, expected in manifest.get('files', {}).items():
        path = data_path(name, version)
        if not path.exists():
            details['missing'].append(name)
            continue
        actual = file_sha256(path, version)
        if actual != expected['sha256']:
            details['mismatches'].append({'file': name, 'expected': expected['sha256'], 'actual': actual})
    if details['mismatches'] or details['missing']:
        return False, details
    if version not in ARCHIVES:
        rows_by_file = {name: read_rows(data_path(name, version))
                        for name in (*NODE_FILES.values(), POOL_FILE)}
        problems = dataset_errors(rows_by_file)
        expected_purpose = FINAL_PURPOSE if version == FINAL else PURPOSE
        if manifest.get('purpose') != expected_purpose:
            problems.append('missing required purpose')
        if problems:
            return False, {**details, 'dataset_errors': problems}
    return True, details
