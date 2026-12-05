"""Per-request token and price accounting. Missing observations stay missing."""
import math

from app.provider_accounting import provider_name
from app.vision import PROVIDER_ATTEMPTS as VISION_ATTEMPTS

VERSION = 'requests-1'
KINDS = frozenset(('chat', 'vision', 'embedding'))
PRICE_FIELDS = ('price_per_1k_input', 'price_per_1k_output', 'currency',
                'price_source', 'price_as_of', 'price_model', 'provider')


def configured(raw, model, url):
    """Public metadata only. Do not persist keys, configuration env values or URL."""
    prices = {k: raw[k] for k in PRICE_FIELDS if raw.get(k) is not None}
    prices.setdefault('price_model', raw.get('model') or model)
    provider = provider_name(url)
    if provider:
        prices.setdefault('provider', provider)
    return prices


def _number(value):
    if type(value) not in (float, int):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _tokens(usage, names):
    for key in names:
        count = usage.get(key)
        if type(count) is int and count >= 0:
            return count
    return None


def tokens(event):
    usage = event.get('usage') or {}
    return (_tokens(usage, ('prompt_tokens', 'input_tokens')),
            _tokens(usage, ('completion_tokens', 'output_tokens')))


def estimate(event, candidate):
    incoming, outgoing = tokens(event)
    if incoming is None or outgoing is None:
        return None
    candidate = candidate or {}
    model = event.get('model') or candidate.get('model')
    price = candidate.get('pricing', candidate)
    rates = [price.get('price_per_1k_' + k) for k in ('input', 'output')]
    bound = price.get('price_model', candidate.get('model'))
    if any(v is not None for v in rates) and (not bound or bound == model):
        rates = [_number(v) for v in rates]
        if None in rates:
            return None
        amount = (incoming * rates[0] + outgoing * rates[1]) / 1000
        return {'estimated_cost': amount, 'cost_min': amount, 'cost_max': amount,
                'currency': price.get('currency') or 'unspecified',
                'price_source': price.get('price_source') or 'configured',
                'price_as_of': price.get('price_as_of'),
                'price_per_1k_input': rates[0], 'price_per_1k_output': rates[1],
                'assumptions': ['flat rates applied to all reported tokens']}
    if price.get('provider', event.get('provider')) == 'qiniu' and model:
        from . import qiniu_pricing
        return qiniu_pricing.estimate(model, event['usage'], event.get('requested_at'))
    return None


def requests(results):
    for result in results:
        for event in result.get('events', []):
            if event.get('node') in KINDS:
                yield event


def price_events(results, candidate):
    for event in requests(results):
        event['cost'] = estimate(event, candidate)


def _known_sum(values):
    if not values:
        return 0
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def _total(values):
    return sum(values) if all(v is not None for v in values) else None


def _fraction(n, denominator):
    return n / denominator if denominator else None


def aggregate_usage(results, candidate=None, correct_samples=None):
    events = list(requests(results))
    n = len(events)
    pairs = [tokens(e) for e in events]
    incoming = [x for x, _ in pairs]
    outgoing = [y for _, y in pairs]
    with_usage = sum(x is not None and y is not None for x, y in pairs)
    quotes = [(e['cost'] if 'cost' in e else estimate(e, candidate)) or {} for e in events]
    amounts = [q.get('estimated_cost') for q in quotes]
    lower = [q.get('cost_min') for q in quotes]
    upper = [q.get('cost_max') for q in quotes]
    bounded = sum(a is not None and b is not None for a, b in zip(lower, upper))
    currencies = {q.get('currency', 'unspecified') for q in quotes if q}
    compatible = len(currencies) < 2
    total = _total(amounts) if compatible else None
    failed = sum(bool(e.get('error')) for e in events)
    priced = sum(value is not None for value in amounts)
    failed_samples = sum(not r['ok'] for r in results)
    return {
        'accounting_version': VERSION,
        'calls': n, 'successful_calls': n - failed, 'failed_calls': failed,
        'retry_calls': sum(e.get('evaluation_attempt', 1) > 1 or e.get('provider_attempt', 1) > 1
                           for e in events),
        'calls_in_failed_attempts': sum(bool(e.get('evaluation_attempt_failed')) for e in events),
        'failures': failed_samples,
        'input_tokens': _total(incoming), 'output_tokens': _total(outgoing),
        'known_input_tokens': _known_sum(incoming), 'known_output_tokens': _known_sum(outgoing),
        'calls_with_usage': with_usage, 'usage_coverage': _fraction(with_usage, n),
        'currency': next(iter(currencies)) if len(currencies) == 1 else None,
        'estimated_cost': total,
        'known_cost': _known_sum(amounts) if compatible else None,
        'cost_min': _total(lower) if compatible else None,
        'cost_max': _total(upper) if compatible else None,
        'priced_calls': priced, 'price_coverage': _fraction(priced, n),
        'bounded_calls': bounded, 'cost_range_coverage': _fraction(bounded, n),
        'correct_samples': correct_samples,
        'cost_per_correct_sample': total / correct_samples if total is not None and correct_samples else None,
    }


def request_plan(rows, slots, kind, attempts, *, fixture=False, expected_tokens=None):
    """Upper bound for the current adapters, including nested vision retries."""
    if attempts < 1:
        raise ValueError('attempts must be positive')
    plan = []
    for node, count in rows.items():
        for slot in slots.get(kind[node], []):
            factor = attempts * (VISION_ATTEMPTS if kind[node] == 'vision' else 1)
            calls = 0 if fixture else count
            budget = {'node': node, 'candidate': slot['id'], 'calls': calls, 'max_calls': calls * factor}
            if expected_tokens:
                x, y = expected_tokens
                pricing = estimate({'model': slot.get('model'), 'usage': {'prompt_tokens': x, 'completion_tokens': y}},
                                   slot) or {}
                budget['assumed_input_tokens_per_call'] = x
                budget['assumed_output_tokens_per_call'] = y
                budget['currency'] = pricing.get('currency')
                for key in ('estimated_cost', 'cost_min', 'cost_max'):
                    rate = pricing.get(key)
                    budget[key + '_no_retries'] = rate * calls if rate is not None else None
                    budget[key + '_all_retries'] = rate * calls * factor if rate is not None else None
            plan.append(budget)
    return {'estimated_model_calls': sum(p['calls'] for p in plan),
            'max_model_calls': sum(p['max_calls'] for p in plan), 'attempts': attempts,
            'internal_vision_attempts': VISION_ATTEMPTS, 'plan': plan}


def by_candidate(runs):
    grouped = {}
    for run in runs:
        if run.get('usage', {}).get('accounting_version') == VERSION:
            grouped.setdefault(run['candidate'], []).append(run)
    totals = {}
    for candidate, group in grouped.items():
        samples = [s for r in group for s in r['samples']]
        correct = _total([r['usage'].get('correct_samples') for r in group])
        totals[candidate] = aggregate_usage(samples, correct_samples=correct)
    return totals


def summary_lines(runs):
    runs = [r for r in runs if r.get('usage', {}).get('accounting_version') == VERSION]
    if not runs:
        return []

    def fmt(v):
        return 'n/a' if v is None else (f'{v:.8g}' if isinstance(v, float) else str(v))
    columns = ('calls', 'failed_calls', 'retry_calls', 'calls_with_usage', 'priced_calls', 'bounded_calls',
               'currency', 'estimated_cost', 'cost_min', 'cost_max', 'known_cost', 'correct_samples',
               'cost_per_correct_sample')
    lines = ['## Provider cost estimates', '',
             'Each HTTP attempt counts once. A failed or retried request with reported tokens contributes '
             'to the estimate. Estimates use reported tokens and configured prices. '
             'Known cost is a subtotal for calls with a point estimate. The total needs one for every call. '
             'A range requires bounds for every call. Cost per correct sample divides the point total '
             'by the number of samples passing the case rubric. See docs/AI_EVAL_COST.md.', '',
             '| candidate | node | ' + ' | '.join(k.replace('_', ' ') for k in columns) + ' |',
             '|---|---|' + '---:|' * len(columns)]
    totals = [{'candidate': k, 'node': 'all', 'usage': v} for k, v in by_candidate(runs).items()]
    for run in [*runs, *totals]:
        cells = [run['candidate'], run['node'], *(fmt(run['usage'].get(k)) for k in columns)]
        lines.append('| ' + ' | '.join(cells) + ' |')
    return [*lines, '']
