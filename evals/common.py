"""Small deterministic serialization helpers shared by the evaluation CLI."""
import hashlib
import json
from pathlib import Path


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def _parse_json(text):
    def reject_constant(value):
        raise ValueError(f'Non-finite JSON number: {value}')

    return json.loads(text, object_pairs_hook=reject_duplicate_keys, parse_constant=reject_constant)


def read_json(path):
    return _parse_json(Path(path).read_text(encoding='utf-8-sig'))


def read_records(path):
    """Read one evaluation record per nonblank line, reporting its physical line on error."""
    rows = []
    with Path(path).open(encoding='utf-8-sig') as source:
        for line_number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            try:
                row = _parse_json(line)
                if not isinstance(row, dict):
                    raise ValueError('expected a JSON object')
            except ValueError as exc:
                raise ValueError(f'{path}:{line_number}: {exc}') from exc
            rows.append(row)
    return rows


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
