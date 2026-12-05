"""Versioned evaluation rules for item descriptions and buyer intents."""

import re

ITEM_VERSION = 'item-2'
INTENT_VERSION = 'intent-3'


def has_item_fields(output):
    """An empty response cannot claim credit for matching nullable fields."""
    if not isinstance(output, dict):
        return False
    if output.get('price') is not None:  # Includes giveaways at price zero.
        return True
    names = ('title', 'category', 'campus', 'condition_grade', 'clarification')
    tags = output.get('tags')
    values = [output.get(key) for key in names] + (tags if isinstance(tags, list) else [])
    return any(isinstance(value, str) and value.strip() for value in values)


def strict_intent(row):
    return row.get('rubric') in ('intent-2', INTENT_VERSION)


def intent_terms(row, output, field):
    """Expand only whole required phrases documented by this reference."""
    terms = output.get(field) or []
    if field != 'keywords' or row.get('rubric') != INTENT_VERSION:
        return terms
    equivalents = row.get('keyword_equivalents', {})
    return [part for term in terms for part in equivalents.get(term, [term])]


def validate_intent_reference(row):
    if 'keyword_equivalents' not in row:
        return []
    prefix = f"{row.get('id')} keyword_equivalents"
    if row.get('rubric') != INTENT_VERSION:
        return [f'{prefix} requires rubric {INTENT_VERSION}']
    mapping = row['keyword_equivalents']
    if not isinstance(mapping, dict) or not mapping:
        return [f'{prefix} must be a nonempty object']
    query = row['input'].get('query')
    required = row['gold'].get('keywords')
    if not isinstance(query, str) or not isinstance(required, list):
        return [f'{prefix} needs a query string and required keywords']
    errors = []
    for phrase, parts in mapping.items():
        if (not isinstance(phrase, str) or phrase not in query or phrase in required
                or not isinstance(parts, list) or len(parts) < 2
                or not all(isinstance(p, str) and p and p == p.strip() and p in required for p in parts)
                or len(set(parts)) != len(parts)
                or not re.fullmatch(r'能?' + r'\s*的?\s*'.join(map(re.escape, parts)), phrase)):
            errors.append(f'{prefix} must map a verbatim phrase to its distinct required parts')
    return errors
