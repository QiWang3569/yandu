"""Validation and title diagnostics for the revised image references."""
import unicodedata

from app.schemas import CATEGORIES

VERSION = 'vision-2'


def _norm(term):
    return ''.join(unicodedata.normalize('NFKC', term).casefold().split())


def title_hit(row, output):
    """Return None if the reference does not call for this diagnostic."""
    if row.get('rubric') != VERSION or row['gold']['status'] != 'ready':
        return None
    title = (output or {}).get('title')
    if not isinstance(title, str):
        return False
    return any(_norm(term) in _norm(title) for term in row['gold']['title_keywords'])


def validate_reference(row):
    """Validate a current reference before freezing the dataset."""
    errors = []
    if row.get('rubric') != VERSION:
        errors.append('unknown vision rubric')
    if not isinstance(row.get('rationale'), str) or not row['rationale'].strip():
        errors.append('missing rationale')
    if row.get('disputed_field') not in (None, 'status', 'category'):
        errors.append('unknown disputed field')
    gold = row.get('gold')
    if not isinstance(gold, dict):
        return [f"{row.get('id')} invalid vision gold"]
    ready = gold.get('status') == 'ready'
    if gold.get('status') not in ('ready', 'unclear', 'multiple_items'):
        errors.append('invalid status')
    if 'category' not in gold or (gold['category'] is not None and gold['category'] not in CATEGORIES):
        errors.append('invalid category')
    if not isinstance(gold.get('uncertainties_required'), bool):
        errors.append('invalid uncertainties flag')
    if not ready and (gold.get('category') is not None or gold.get('tags')
                      or not gold.get('uncertainties_required')):
        errors.append('non-ready reference requires empty fields and uncertainty')
    if bool(gold.get('title_keywords')) != ready:
        errors.append('title keywords required only for ready references')
    for field in ('title_keywords', 'tags', 'forbidden_terms'):
        values = gold.get(field)
        if (not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values)
                or len({_norm(v) for v in values}) != len(values)):
            errors.append(f'invalid {field}')
    if not errors and any(_norm(bad) in _norm(term) for term in gold['title_keywords']
                          for bad in gold['forbidden_terms']):
        errors.append('title keyword contains forbidden term')
    return [f"{row.get('id')} {error}" for error in errors]
