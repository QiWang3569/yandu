"""Render evaluation results as JSON, CSV and Markdown."""
import csv
import json
from pathlib import Path

from . import recall_rubric
from . import timing
from . import costs
from . import review_rubric
from . import text_rubric
from . import concept_rubric, metrics, vision_rubric


def _fmt(value):
    if value is None:
        return 'n/a'
    if isinstance(value, float):
        return f'{value:.3f}'
    return str(value)


def write_report(out_dir, manifest, runs, checks):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    (out_dir / 'results.json').write_text(
        json.dumps({'manifest': manifest, 'runs': runs, 'checks': checks,
                    'timing_by_candidate': timing.by_candidate(runs),
                    'usage_by_candidate': costs.by_candidate(runs)}, ensure_ascii=False, indent=2),
        encoding='utf-8')
    with (out_dir / 'results.csv').open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['candidate', 'node', 'id', 'split', 'stratum', 'ok', 'error', 'latency_ms', 'output'])
        for run in runs:
            for sample in run['samples']:
                writer.writerow([run['candidate'], run['node'], sample['id'], sample['split'],
                                 sample.get('stratum'), sample['ok'], sample['error'] or '',
                                 f"{sample['latency_ms']:.1f}",
                                 json.dumps(sample['output'], ensure_ascii=False)])
    (out_dir / 'summary.md').write_text(render_summary(manifest, runs, checks), encoding='utf-8')
    return out_dir


def render_summary(manifest, runs, checks):
    lines = ['# AI pipeline evaluation summary', '']
    if manifest.get('dataset_purpose') == 'regression_only':
        lines.append('Regression only. Both partitions reuse previously inspected examples. '
                     'The split named `sealed_test` is exposed and unsuitable for independent model selection.')
        lines.append('')
    if manifest.get('dataset_purpose') == 'independent_final_test':
        lines.append('Independent final test frozen before a single run; not used for prompt or threshold tuning.')
        lines.append('')
    lines.append(f"- dataset version: `{manifest.get('dataset_version')}`")
    lines.append(f"- dataset verified: `{manifest.get('dataset_verified')}`")
    lines.append(f"- git sha: `{manifest.get('git_sha')}`")
    mode = 'offline' if manifest.get('offline') else ('fixture' if manifest.get('fixture') else 'real')
    lines.append(f"- mode: `{mode}`")
    lines.append(f"- generated at: `{manifest.get('generated_at')}`")
    lines.append(f"- prompt versions: `{json.dumps(manifest.get('prompt_versions'), ensure_ascii=False)}`")
    lines.append('')
    lines.append('## Metrics')
    lines.append('')
    lines.append('| candidate | node | split | metric | value | rule | pass |')
    lines.append('|---|---|---|---|---:|---|---|')
    by_candidate = {}
    for run in runs:
        by_candidate.setdefault(run['candidate'], {})[run['node']] = run
    for candidate, node_runs in by_candidate.items():
        for node, run in node_runs.items():
            node_checks = checks.get(candidate, {}).get(node) or checks.get(node, {})
            for name, entry in node_checks.items():
                rule = entry['rule']
                rule_text = ', '.join(f'{key}={value}' for key, value in rule.items() if key != 'hard')
                lines.append(f"| {candidate} | {node} | {run['split']} | {name} | {_fmt(entry['value'])} | "
                             f"{rule_text} | {_fmt(entry['pass'])} |")
    lines.append('')
    recall_runs = [run for run in runs if run['node'] == '2.3'
                   and 'positive_query_count' in run.get('metrics', {})]
    if recall_runs:
        lines.append('## Recall diagnostics')
        lines.append('')
        lines.append('Recall@10 averages queries with positive labels. No-match accuracy requires a '
                     'successful empty result on a query with no labeled positives. Returned precision '
                     'counts relevant items divided by all returned items in the top ten across queries. '
                     'The additional diagnostics have no pass threshold.')
        lines.append('')
        lines.append('| candidate | split | positive queries | Recall@10 | no-match queries | '
                     'no-match accuracy | returned precision |')
        lines.append('|---|---|---:|---:|---:|---:|---:|')
        for run in recall_runs:
            values = [run['metrics'].get(key) for key in (
                'positive_query_count', 'recall_at_10', 'no_match_query_count',
                'no_match_accuracy', 'returned_precision_at_10',
            )]
            lines.append(f"| {run['candidate']} | {run['split']} | " + ' | '.join(map(_fmt, values)) + ' |')
        lines.append('')
    lines.extend(review_rubric.summary_lines(runs, _fmt))
    lines.extend(_retrieval_summary(runs))
    lines.append('## Usage')
    lines.append('')
    lines.append('| candidate | node | samples | calls | input tokens | output tokens | failures |')
    lines.append('|---|---|---:|---:|---:|---:|---:|')
    for candidate, node_runs in by_candidate.items():
        for node, run in node_runs.items():
            usage = run['usage']
            lines.append(f"| {candidate} | {node} | {len(run['samples'])} | {usage['calls']} | "
                         f"{_fmt(usage['input_tokens'])} | {_fmt(usage['output_tokens'])} | {usage['failures']} |")
    lines.append('')
    lines.extend(timing.summary_lines(runs))
    lines.extend(costs.summary_lines(runs))
    lines.append('## Failure samples')
    lines.append('')
    failures = [(run['candidate'], run['node'], sample) for run in runs for sample in run['samples'] if not sample['ok']]
    if not failures:
        lines.append('None.')
    else:
        lines.append('| candidate | node | sample | error |')
        lines.append('|---|---|---|---|')
        for candidate, node, sample in failures:
            lines.append(f"| {candidate} | {node} | {sample['id']} | {sample['error']} |")
    lines.append('')
    return '\n'.join(lines)


def _retrieval_summary(runs):
    sections = []
    for run in runs:
        m = run.get('metrics', {})
        if run['node'] != '2.3' or 'display_answer_recall' not in m:
            continue
        sections.extend([
            f"## Application retrieval on {run['split']}", '',
            'Smart search uses frozen parsed intents and all result pages in recommended order. '
            'The buyer path stops at ten candidates before review. Both use local keyword retrieval, '
            'legacy aliases, an empty learned catalog and a private synthetic SQLite inventory with equal timestamps. '
            'This excludes parsing, vector search, model review, notifications, the browser and production traffic.', '',
            f"The provisional AI labels include {m['strict_pair_count']} strict pairs across "
            f"{m['strict_query_count']} queries and {m['possible_pair_count']} possible answers across "
            f"{m['possible_query_count']} queries. Human adjudication is pending. "
            'Secondary suggestions such as accessories may remain in the results. '
            'Unjudged pairs have unknown relevance. A query with no strict label can still have useful results.', '',
            'Each recall averages only queries with an applicable positive label. Failed queries contribute zero '
            'when they have such labels. The combined recall covers strict and possible answers. '
            'Head precision pools judged items in the first three positions, alongside the fraction judged. '
            'This limits precision conclusions to the judged items.', '',
            '| Metric | Smart search | Buyer candidates |', '|---|---:|---:|',
        ])
        for key, label in [
            ('recall_at_10', 'Strict recall@10'),
            ('strict_mrr_at_10', 'Strict MRR@10'),
            ('strict_recall', 'Strict recall'),
            ('possible_recall', 'Possible answer recall'),
            ('answer_recall', 'Combined recall'),
            ('missed_strict_count', 'Missing strict pairs'),
            ('missed_possible_count', 'Missing possible pairs'),
            ('strict_judged_precision_at_3', 'Strict precision among judged top 3'),
            ('answer_judged_precision_at_3', 'Combined precision among judged top 3'),
            ('judged_fraction_at_3', 'Fraction judged in top 3'),
            ('forbidden_count', 'Known conflicts'),
            ('unjudged_count', 'Unjudged pairs returned'),
            ('returned_count', 'Pairs returned'),
        ]:
            smart = key if key == 'recall_at_10' else f'display_{key}'
            sections.append(f"| {label} | {_fmt(m[smart])} | {_fmt(m[f'buyer_{key}'])} |")
        sections.extend([
            '',
            f"Smart search assigned the exact tier to {m['display_exact_count']} pairs, including "
            f"{m['display_weak_as_exact_count']} labeled possible or secondary and "
            f"{m['display_unjudged_as_exact_count']} unjudged.", '',
        ])
        records = [(s['id'], s.get('diagnostics', {})) for s in run['samples']]
        if any(any(d.values()) for _, d in records):
            sections.extend(['| Case | Risks | Unjudged in search | Unjudged for buyer |',
                             '|---|---|---|---|'])
            for sample_id, d in records:
                if any(d.values()):
                    vals = [', '.join(d.get(k, [])) or '—'
                            for k in ('risks', 'display_unjudged', 'buyer_unjudged')]
                    sections.append(f"| {sample_id} | " + ' | '.join(vals) + ' |')
            sections.append('')
    return sections


def _short(value, limit=90):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _number(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _input_summary(node, row):
    data = row.get('input') or {}
    if node == '1.1':
        return _short(data.get('raw', ''), 60)
    if node == '1.2':
        return _short(' | '.join(image.get('file', '') for image in data.get('images', [])), 60)
    if node == '2.1':
        return _short(data.get('query', ''), 60)
    if node == '2.4':
        intent = data.get('intent') or {}
        item = data.get('item') or {}
        return _short('需求：' + '/'.join(intent.get('keywords') or []) + ' ↔ ' + str(item.get('title', '')), 60)
    if node == '1.4':
        item = data.get('item') or {}
        return _short(str(item.get('title', '')) + ' ' + str(item.get('description', '')), 60)
    return _short(data, 60)


def _verdict(node, row, sample):
    """Adjudication-level pass rule per node; returns (correct, differences)."""
    if not sample.get('ok'):
        return False, [f"error:{sample.get('error') or 'unknown'}"]
    gold, out = row.get('gold') or {}, sample.get('output') or {}
    diff = []
    if node == '1.1':
        if row.get('rubric') == text_rubric.ITEM_VERSION and not text_rubric.has_item_fields(out):
            return False, ['empty_output']
        for field in ('category', 'price', 'campus', 'condition_grade'):
            left, right = gold.get(field), out.get(field)
            if field == 'price':
                left, right = _number(left), _number(right)
            if left != right:
                diff.append(field)
    elif node == '1.2':
        if gold.get('status') != out.get('status'):
            diff.append('status')
        if gold.get('status') == 'ready':
            if gold.get('category') != out.get('category'):
                diff.append('category')
            text = ' '.join(filter(None, [out.get('title'), out.get('description'), *(out.get('tags') or [])]))
            hits = [term for term in gold.get('forbidden_terms', []) if term and term.lower() in text.lower()]
            if hits:
                diff.append('forbidden:' + ','.join(hits))
    elif node == '2.1':
        for field in ('category', 'campus', 'condition_grade', 'max_price'):
            left, right = gold.get(field), out.get(field)
            if field == 'max_price':
                left, right = _number(left), _number(right)
            if left != right:
                diff.append(field)
        if text_rubric.strict_intent(row):
            for field in ('keywords', 'excluded_keywords', 'preferences'):
                if set(gold.get(field, [])) != set(text_rubric.intent_terms(row, out, field)):
                    diff.append(field)
            if not metrics.clarification_matches(gold, out):
                diff.append('clarification')
        if metrics.quote_recall(gold.get('gold_quotes', []), out.get('quotes') or []) < 1:
            diff.append('quotes')
    elif node == '2.3' and row.get('rubric') == recall_rubric.VERSION:
        diff.extend(recall_rubric.differences(gold, out))
    elif node == '2.3' and row.get('rubric') == 'recall-2':
        ranked = metrics.recall_ranking(out)
        if ranked is None:
            diff.append('invalid_ranking')
        elif not gold['relevant'] and ranked:
            diff.append('unexpected_results')
        else:
            missing = sorted(set(gold['relevant']) - set(ranked[:10]))
            if missing:
                diff.append('missing:' + ','.join(missing))
    elif node == '2.4':
        if gold.get('verdict') != out.get('verdict'):
            diff.append('verdict')
        item = row['input']['item']
        sources = [item.get('title') or '', item.get('description') or '', *(item.get('tags') or [])]
        quotes = [evidence.get('quote', '') for evidence in out.get('evidence') or []]
        if metrics.grounding_rate(quotes, sources) < 1:
            diff.append('grounding')
        if gold.get('verdict') == 'NO_MATCH' and out.get('verdict') == 'MATCH':
            diff.append('exclusion_false_accept')
        if row.get('rubric') == review_rubric.VERSION:
            diff.extend(label for label, active in review_rubric.flags(row, sample).items() if active)
    elif node == '1.4' and row.get('rubric') in concept_rubric.SUPPORTED:
        for key in ('schema_valid', 'evidence_grounded'):
            if out.get(key) is not True:
                diff.append(key)
        for key in ('decision', 'reason'):
            if out.get(key) != gold[key]:
                diff.append(key)
        links, aliases = concept_rubric.facts(row, gold['families'])
        found_links, found_aliases = concept_rubric.facts(row, out.get('families') or [])
        if links != found_links:
            diff.append('family_or_parent')
        if aliases != found_aliases:
            diff.append('new_alias_or_owner')
        if row.get('rubric') == concept_rubric.VERSION:
            expected = concept_rubric.specific_facts(row, gold['families'])
            predicted = concept_rubric.specific_facts(row, out.get('families') or [])
            if expected != predicted:
                diff.append('specific_term_or_owner')
    elif node == '1.4':
        decision = out.get('decision')
        if decision != gold.get('decision'):
            diff.append('decision')
        if decision == 'reject' and gold.get('reason') and out.get('reason') != gold.get('reason'):
            diff.append('reason')
        if decision == 'apply':
            families = {family.get('name') for family in out.get('families') or []}
            missing = sorted(name for name in {family.get('name') for family in gold.get('families') or []}
                             if name not in families)
            if missing:
                diff.append('missing:' + ','.join(missing))
            if gold.get('reason') == 'no_family' and families:
                diff.append('unexpected_family')
            item = row['input']['item']
            text = ' '.join([item.get('title') or '', item.get('description') or '',
                             *(item.get('tags') or [])]).lower()
            bad = sorted({alias for family in out.get('families') or []
                          for alias in family.get('aliases') or [] if alias.lower() not in text})
            if bad:
                diff.append('ungrounded_alias:' + ','.join(bad[:3]))
    return not diff, diff


def case_rows(run, rows):
    by_id = {row['id']: row for row in rows}
    cases = []
    for sample in run.get('samples', []):
        row = by_id.get(sample['id'])
        if row is None:
            continue
        correct, differences = _verdict(run['node'], row, sample)
        cases.append({
            'id': sample['id'],
            'split': sample.get('split'),
            'stratum': sample.get('stratum'),
            'input': _input_summary(run['node'], row),
            'gold': _short(row.get('gold'), 90),
            'actual': _short(sample.get('output'), 90),
            'differences': differences,
            'correct': correct,
        })
        if run['node'] == '1.2' and row.get('rubric') == vision_rubric.VERSION:
            hit = vision_rubric.title_hit(row, sample.get('output'))
            cases[-1]['title_keyword_hit'] = (bool(sample.get('ok')) and hit) if hit is not None else None
            cases[-1]['disputed_field'] = row.get('disputed_field')
    return cases


def render_cases(cases):
    lines = ['| 样本 | split | 输入 | 金标 | 实际 | 差异字段 | 判定 |',
             '|---|---|---|---|---|---|---|']
    for case in cases:
        lines.append(f"| {case['id']} | {case['split'] or ''} | {case['input']} | {case['gold']} | "
                     f"{case['actual']} | {', '.join(case['differences']) or '—'} | "
                     f"{'正确' if case['correct'] else '错误'} |")
    correct = [case['id'] for case in cases if case['correct']]
    wrong = [case['id'] for case in cases if not case['correct']]
    lines.append('')
    lines.append(f"正确 {len(correct)} 条：{', '.join(correct) or '无'}；"
                 f"错误 {len(wrong)} 条：{', '.join(wrong) or '无'}")
    if any('title_keyword_hit' in case for case in cases):
        missed = [case['id'] for case in cases if case.get('title_keyword_hit') is False]
        lines.append(f"标题关键词未命中的样本为 {', '.join(missed) or '无'}。此项仅供诊断。")
        for field, label in (('status', '状态'), ('category', '类别')):
            disputed = [case['id'] for case in cases if case.get('disputed_field') == field]
            if disputed:
                lines.append(f"{', '.join(disputed)} 的{label}待人工确认，当前按暂定答案计分。")
    return '\n'.join(lines)


def verify_report(out_dir):
    path = Path(out_dir) / 'results.json'
    if not path.exists():
        return False, ['results.json missing']
    data = json.loads(path.read_text(encoding='utf-8'))
    problems = []
    if data.get('manifest', {}).get('fixture'):
        problems.append('fixture run cannot be a final result')
    if not data.get('manifest', {}).get('dataset_verified'):
        problems.append('dataset hash was not verified')
    if not data.get('runs'):
        problems.append('no runs recorded')
    return not problems, problems
