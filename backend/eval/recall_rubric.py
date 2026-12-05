"""Sparse judgments for smart search and pre-review buyer retrieval (2.3)."""
from . import metrics

VERSION = 'recall-3'
LABELS = ('relevant', 'possible', 'secondary', 'forbidden')
TIERS = ('exact', 'possible', 'related')


def validate_reference(row, ids):
    errors, seen = [], set()
    for key in LABELS:
        values = row['gold'].get(key)
        if (not isinstance(values, list) or any(not isinstance(i, str) or i not in ids for i in values)
                or len(set(values)) != len(values)):
            errors.append(f"{row['id']} invalid {key} ids")
        elif seen.intersection(values):
            errors.append(f"{row['id']} overlapping {key} ids")
        else:
            seen.update(values)
    return errors


def _valid(out):
    ranked = metrics.recall_ranking(out)
    if ranked is None:
        return False
    buyer = metrics.recall_ranking({'ranked': out.get('buyer_ranked')})
    tiers = out.get('tiers')
    return (buyer is not None and len(buyer) <= 10
            and isinstance(tiers, dict) and set(tiers) == set(ranked)
            and all(value in TIERS for value in tiers.values()))


def _judgments(gold):
    return tuple(set(gold[k]) for k in LABELS)


def differences(gold, out):
    if not _valid(out):
        return ['invalid_ranking']
    strict, possible, secondary, forbidden = _judgments(gold)
    displayed, buyer = set(out['ranked']), set(out['buyer_ranked'])
    exact = {i for i, tier in out['tiers'].items() if tier == 'exact'}
    problems = {
        'display_missed_strict': strict - displayed,
        'display_missed_possible': possible - displayed,
        'display_late_strict': (strict & displayed) - set(out['ranked'][:10]),
        'display_forbidden': forbidden & displayed,
        'display_weak_as_exact': (possible | secondary) & exact,
        'buyer_missed_strict': strict - buyer,
        'buyer_missed_possible': possible - buyer,
    }
    return [f"{key}:{','.join(sorted(ids))}" for key, ids in problems.items() if ids]


def _ratio(n, d):
    return n / d if d else None


def _path_metrics(samples, field):
    strict10, strict_recalls, possible_recalls, combined_recalls, reciprocal = [], [], [], [], []
    missed_strict = missed_possible = conflicts = unjudged = count = 0
    first_strict = first_answers = first_judged = first_total = 0
    for (strict, possible, secondary, forbidden), out in samples:
        answers = strict | possible
        judged = answers | secondary | forbidden
        ranked = out.get(field, [])
        found, front = set(ranked), set(ranked[:3])
        strict10.append(metrics.recall_at_k(strict, ranked))
        strict_recalls.append(_ratio(len(strict & found), len(strict)))
        possible_recalls.append(_ratio(len(possible & found), len(possible)))
        combined_recalls.append(_ratio(len(answers & found), len(answers)))
        if strict:
            reciprocal.append(next((1 / n for n, i in enumerate(ranked[:10], 1) if i in strict), 0))
        missed_strict += len(strict - found)
        missed_possible += len(possible - found)
        conflicts += len(forbidden & found)
        unjudged += len(found - judged)
        count += len(found)
        first_total += len(front)
        first_strict += len(front & strict)
        first_answers += len(front & answers)
        first_judged += len(front & judged)
    return {
        'recall_at_10': metrics.mean(strict10),
        'strict_mrr_at_10': metrics.mean(reciprocal),
        'strict_recall': metrics.mean(strict_recalls),
        'possible_recall': metrics.mean(possible_recalls),
        'answer_recall': metrics.mean(combined_recalls),
        'missed_strict_count': missed_strict, 'missed_possible_count': missed_possible,
        'missed_count': missed_strict + missed_possible,
        'forbidden_count': conflicts, 'unjudged_count': unjudged, 'returned_count': count,
        'strict_judged_precision_at_3': _ratio(first_strict, first_judged),
        'answer_judged_precision_at_3': _ratio(first_answers, first_judged),
        'judged_fraction_at_3': _ratio(first_judged, first_total),
    }


def summarize(rows, results):
    if len(rows) != len(results) or any(row.get('rubric') != VERSION for row in rows):
        raise ValueError('Incomplete or mixed 2.3 evaluation batch')
    samples = []
    exact_count = weak_exact = unjudged_exact = strict_exact = 0
    valid = []
    for row, result in zip(rows, results):
        if 'id' in result and result['id'] != row['id']:
            raise ValueError('Mismatched 2.3 result ID')
        judgment = _judgments(row['gold'])
        strict, possible, secondary, forbidden = judgment
        ok = result.get('ok') and _valid(result.get('output'))
        out = result['output'] if ok else {}
        samples.append((judgment, out))
        valid.append(ok)
        exact = {i for i, tier in out.get('tiers', {}).items() if tier == 'exact'}
        exact_count += len(exact)
        strict_exact += len(exact & strict)
        weak_exact += len(exact & (possible | secondary))
        unjudged_exact += len(exact - (strict | possible | secondary | forbidden))
    display = _path_metrics(samples, 'ranked')
    buyer = _path_metrics(samples, 'buyer_ranked')
    return {
        'valid_rate': metrics.rate(valid),
        'strict_query_count': sum(bool(r['gold']['relevant']) for r in rows),
        'possible_query_count': sum(bool(r['gold']['possible']) for r in rows),
        'strict_pair_count': sum(len(r['gold']['relevant']) for r in rows),
        'possible_pair_count': sum(len(r['gold']['possible']) for r in rows),
        'recall_at_10': display.pop('recall_at_10'),
        **{f'display_{k}': v for k, v in display.items()},
        'display_exact_count': exact_count, 'display_weak_as_exact_count': weak_exact,
        'display_strict_as_exact_count': strict_exact, 'display_unjudged_as_exact_count': unjudged_exact,
        **{f'buyer_{k}': v for k, v in buyer.items()},
    }


def diagnostics(gold, out):
    record = {'risks': differences(gold, out)}
    if _valid(out):
        judged = set().union(*_judgments(gold))
        record['display_unjudged'] = [i for i in out['ranked'] if i not in judged]
        record['buyer_unjudged'] = [i for i in out['buyer_ranked'] if i not in judged]
    return record
