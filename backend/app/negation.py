"""Explicit negation shared by search and candidate review."""
import re


EXCLUSION_NEGATION_PREFIX = r'(?:不是|并非|不属于|不含|没有|非|无)'


def without_negated_term(text: str, term: str, prefix: str = EXCLUSION_NEGATION_PREFIX) -> str:
    tokens = r'\s+'.join(re.escape(part) for part in term.split())
    return re.sub(prefix + r'\s*' + tokens, ' ', text) if tokens else text
