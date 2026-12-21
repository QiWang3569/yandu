"""Extract one JSON object from model text that may contain fences or prose."""
import json
import re

_FENCE = re.compile(r'```(?:json)?\s*(.*?)```', re.DOTALL | re.IGNORECASE)


def extract_json_object(content):
    if not isinstance(content, str):
        raise ValueError('Expected JSON content')
    text = content.lstrip('\ufeff').strip()
    if not text:
        raise ValueError('Empty JSON content')

    def parse(candidate):
        value = json.loads(candidate)
        if not isinstance(value, dict):
            raise ValueError('Expected JSON object')
        return value

    try:
        return parse(text)
    except (json.JSONDecodeError, ValueError):
        pass
    for match in _FENCE.finditer(text):
        try:
            return parse(match.group(1).strip())
        except (json.JSONDecodeError, ValueError):
            continue
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != '{':
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError('No JSON object found')
