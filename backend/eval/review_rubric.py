"""Evaluate both review verdicts and the buyer's decision to keep a candidate."""
from . import metrics

VERSION = 'review-2'
KEPT = ('MATCH', 'UNCERTAIN')


def flags(row, result):
    gold = row['gold']['verdict']
    output = (result.get('output') or {}) if result['ok'] else {}
    pred = output.get('verdict')
    keep = pred in KEPT
    unexpected = gold == 'NO_MATCH' and keep
    questions = output.get('questions') or []
    has_question = isinstance(questions, list) and any(isinstance(q, str) and q.strip() for q in questions)
    return {
        'candidate_miss': gold in KEPT and not keep,
        'candidate_rejected': gold in KEPT and pred == 'NO_MATCH',
        'candidate_unavailable': gold in KEPT and not keep and pred != 'NO_MATCH',
        'false_display': unexpected,
        'hard_exclusion_false_display': unexpected and row.get('stratum') == 'exclusion',
        'uncertain_overconfirmation': gold == 'UNCERTAIN' and pred == 'MATCH',
        'uncertain_without_question': pred == 'UNCERTAIN' and not has_question,
    }


def diagnostics(rows, results):
    if not any(row.get('rubric') == VERSION for row in rows):
        return {}
    if len(rows) != len(results) or not all(row.get('rubric') == VERSION for row in rows):
        raise ValueError('review-2 requires aligned rows and results with one rubric')
    counts = {}
    retainable, unknown = [], []
    for row, result in zip(rows, results):
        state = flags(row, result)
        for label, flag in state.items():
            key = label + '_count'
            counts[key] = counts.get(key, 0) + int(flag)
        if row['gold']['verdict'] in KEPT:
            retainable.append(not state['candidate_miss'])
        if row['gold']['verdict'] == 'UNCERTAIN':
            unknown.append(result['ok'] and (result.get('output') or {}).get('verdict') == 'UNCERTAIN')
    return {
        **counts,
        'candidate_count': len(retainable),
        'candidate_retained_count': sum(retainable),
        'candidate_recall': metrics.rate(retainable),
        'uncertain_count': len(unknown),
        'uncertain_recall': metrics.rate(unknown),
    }


def summary_lines(runs, fmt):
    reviews = [r for r in runs if r['node'] == '2.4' and 'candidate_recall' in r.get('metrics', {})]
    if not reviews:
        return []
    fields = (
        ('eligible', 'candidate_count'),
        ('retained', 'candidate_retained_count'),
        ('candidate recall', 'candidate_recall'),
        ('rejected', 'candidate_rejected_count'),
        ('unavailable', 'candidate_unavailable_count'),
        ('false displays', 'false_display_count'),
        ('of which explicit exclusions', 'hard_exclusion_false_display_count'),
        ('overconfirmed', 'uncertain_overconfirmation_count'),
        ('uncertain recall', 'uncertain_recall'),
    )
    lines = [
        '## Candidate review diagnostics',
        '',
        'Candidate recall measures the fraction of reference MATCH and UNCERTAIN items '
        'retained by review. Rejections and failed calls both reduce this figure. '
        'A false display occurs when either retained verdict is assigned to a reference NO_MATCH. '
        'An overconfirmation is a reference UNCERTAIN marked MATCH. '
        'These metrics describe review decisions on supplied candidates. '
        'They do not measure search coverage before review or delivery in the UI.',
        '',
        '| candidate | split | ' + ' | '.join(name for name, _ in fields) + ' |',
        '|---|---|' + '---:|' * len(fields),
    ]
    for run in reviews:
        columns = [run['candidate'], run['split'], *(fmt(run['metrics'].get(key)) for _, key in fields)]
        lines.append('| ' + ' | '.join(map(str, columns)) + ' |')
    return [*lines, '']
