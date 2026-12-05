"""One observer event per attempted provider request."""
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import urlsplit
import time

# Keep token measurements, including cache detail. Never forward response text.
_COUNTS = frozenset({
    'prompt_tokens', 'completion_tokens', 'total_tokens', 'input_tokens', 'output_tokens',
    'cached_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens',
    'prompt_cache_hit_tokens', 'prompt_cache_miss_tokens', 'cache_hit_tokens',
    'explicit_cached_tokens', 'cache_creation_tokens', 'cache_write_tokens',
    'reasoning_tokens', 'audio_tokens', 'image_tokens', 'text_tokens',
})
_DETAILS = frozenset({'prompt_tokens_details', 'input_tokens_details',
                      'completion_tokens_details', 'output_tokens_details'})


def _counts(counts):
    clean = {k: v for k, v in counts.items() if k in _COUNTS and type(v) is int and v >= 0}
    durations = counts.get('cache_creation')
    if isinstance(durations, dict):
        names = {'ephemeral_5m_input_tokens', 'ephemeral_1h_input_tokens'}
        clean['cache_creation'] = {k: v for k, v in durations.items()
                                   if k in names and type(v) is int and v >= 0}
    return clean


def sanitized_usage(raw):
    if not isinstance(raw, dict):
        return None
    fields = _counts(raw)
    for key in _DETAILS:
        if isinstance(raw.get(key), dict):
            fields[key] = _counts(raw[key])
    return fields or None


def observe_response(response, event):
    if event is None:
        return
    event['http_elapsed_ms'] = (time.monotonic() - event['_started']) * 1000
    event['http_status'] = response.status_code
    try:
        body = response.json()
        event['usage'] = sanitized_usage(body.get('usage')) if isinstance(body, dict) else None
    except (ValueError, TypeError):
        pass


def provider_name(url):
    try:
        host = (urlsplit(url).hostname or '').lower()
    except ValueError:
        return None
    if host == 'qnaigc.com' or host.endswith('.qnaigc.com') or host == 'api.qiniu.com':
        return 'qiniu'
    return None


@contextmanager
def provider_request(observer, node, model, *, attempt=1, url=''):
    if observer is None:
        yield None
        return
    started = time.monotonic()
    event = {'_started': started, 'node': node, 'model': model, 'provider': provider_name(url), 'provider_attempt': attempt, 'usage': None,
             'requested_at': datetime.now(timezone.utc).isoformat()}
    try:
        yield event
    except BaseException:
        event['error'] = 'model_unavailable'
        raise
    finally:
        event['elapsed_ms'] = (time.monotonic() - started) * 1000
        event.pop('_started')
        event.setdefault('http_elapsed_ms', event['elapsed_ms'])
        if event.get('http_status', 0) >= 400:
            event['error'] = 'model_unavailable'
        try:
            observer(event)
        except Exception:
            pass
