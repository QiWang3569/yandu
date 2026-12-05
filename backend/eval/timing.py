"""Distributions over all samples and requests, including failures."""
import math

from . import costs, metrics

VERSION = 'timing-1'


def summary(values):
    values = [n for n in values if type(n) in (int, float) and math.isfinite(n) and n >= 0]
    return {'count': len(values), 'mean': metrics.mean(values), 'p50': metrics.percentile(values, 50),
            'p95': metrics.percentile(values, 95), 'sum': sum(values) if values else None}


def aggregate(samples):
    events = list(costs.requests(samples))
    return {
        'version': VERSION,
        'latency_ms': summary([s.get('latency_ms') for s in samples]),
        'elapsed_ms': summary([e.get('elapsed_ms') for e in events]),
        'http_elapsed_ms': summary([e.get('http_elapsed_ms') for e in events]),
    }


def by_candidate(runs):
    groups = {}
    for run in runs:
        if run.get('timing', {}).get('version') == VERSION:
            groups.setdefault(run['candidate'], []).extend(run['samples'])
    return {candidate: aggregate(samples) for candidate, samples in groups.items()}


def summary_lines(runs):
    groups = [r for r in runs if r.get('timing', {}).get('version') == VERSION]
    if not groups:
        return []
    lines = [
        '## Duration distributions',
        '',
        'Each sample includes application processing, requests, retries and retry delays. '
        'Each HTTP attempt measures client-observed time to a buffered response or transport failure. '
        'Failed attempts and failed samples are included. P50 and P95 use linear interpolation. '
        'Concurrency and network conditions affect these measurements.',
        '',
        '| candidate | node | samples | sample P50 ms | sample P95 ms | attempts | HTTP P50 ms | HTTP P95 ms |',
        '|---|---|---:|---:|---:|---:|---:|---:|',
    ]
    total = [{'candidate': x, 'node': 'all', 'timing': y} for x, y in by_candidate(groups).items()]
    for run in [*groups, *total]:
        cells = [run['candidate'], run['node']]
        for metric in ('latency_ms', 'http_elapsed_ms'):
            value = run['timing'][metric]
            cells.append(str(value['count']))
            cells.extend('n/a' if value[k] is None else f'{value[k]:.2f}' for k in ('p50', 'p95'))
        lines.append('| ' + ' | '.join(cells) + ' |')
    return [*lines, '']
