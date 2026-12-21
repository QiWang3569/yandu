"""Run a dataset split through one node and compute pre-registered metrics."""
import time
from contextlib import nullcontext
from datetime import datetime, timezone

from . import timing
from . import costs, report
from . import review_rubric
from . import text_rubric
from . import recall_adapter, recall_rubric
from . import adapters, concept_rubric, datasets, metrics, vision_rubric


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def call_with_retry(call, attempts=3, backoff=0.5, sleep=time.sleep):
    errors = []
    for attempt in range(1, attempts + 1):
        try:
            return call(), None, attempt
        except Exception as exc:  # provider or validation failure; sanitized downstream
            errors.append(type(exc).__name__)
            if attempt < attempts:
                sleep(backoff * 2 ** (attempt - 1))
    return None, errors[-1], attempts


def dispatch(node, row, settings, sink, version=None):
    if node == '1.1':
        return adapters.run_item(row['input']['raw'], settings, sink)
    if node == '1.2':
        return adapters.run_vision(row['input']['images'], row['input'].get('note', ''), settings, sink)
    if node == '2.1':
        return adapters.run_intent(row['input']['query'], settings, sink)
    if node == '2.3':
        return adapters.run_recall(row, datasets.load_pool(version), sink)
    if node == '2.4':
        return adapters.run_review(row['input']['intent'], row['input']['item'], settings, sink)
    if node == '1.4':
        return adapters.run_concept(row['input'], settings, sink)
    raise KeyError(node)


def fixture_output(node, row, version=None):
    gold = row['gold']
    if node == '1.1':
        return {'title': gold.get('title'), 'category': gold.get('category'),
                'price': gold.get('price'), 'campus': gold.get('campus'),
                'condition_grade': gold.get('condition_grade'), 'tags': gold.get('tags', []),
                'clarification': 'fixture clarification' if gold.get('clarification_required') else None}
    if node == '1.2':
        if row.get('rubric') == vision_rubric.VERSION:
            ready = gold['status'] == 'ready'
            return {'status': gold['status'], 'title': gold['title_keywords'][0] if ready else None,
                    'category': gold['category'], 'description': '测试草稿' if ready else None,
                    'tags': gold['tags'], 'uncertainties': ['请确认待售主体。']
                    if gold['uncertainties_required'] else []}
        return {'status': gold['status'], 'title': gold.get('title'), 'category': gold.get('category'),
                'description': 'fixture draft', 'tags': gold.get('tags', []),
                'uncertainties': gold.get('uncertainties', [])}
    if node == '2.1':
        return {key: gold.get(key) for key in ('category', 'max_price', 'campus', 'keywords',
                                               'excluded_keywords', 'preferences', 'condition_grade')} | {
            'clarification': 'fixture clarification' if gold.get('clarification_required') else None,
            'quotes': gold.get('gold_quotes', []),
        }
    if node == '2.3':
        return adapters.run_recall(row, datasets.load_pool(version), [])
    if node == '2.4':
        item = row['input']['item']
        verdict = gold['verdict']
        evidence = []
        if verdict != 'UNCERTAIN':
            term = (row['input']['intent'].get('keywords') or ['商品'])[0]
            source = item['title'] if term in item['title'] else item['description']
            evidence = [{'criterion': term, 'quote': source[:160]}]
        return {'item_id': item['id'], 'verdict': verdict, 'evidence': evidence,
                'questions': [] if verdict != 'UNCERTAIN' else ['请确认商品是否满足要求？']}
    if node == '1.4':
        return {'decision': gold['decision'], 'reason': gold.get('reason'),
                'families': gold.get('families', []),
                'aliases': [alias for family in gold.get('families', [])
                            for alias in family.get('aliases', [])],
                'evidence_grounded': True, 'schema_valid': True}
    raise KeyError(node)


def run_node(node, split, settings, candidate, fixture=False, attempts=3, sleep=time.sleep, version=None):
    rows = datasets.load_rows(node, split, version)
    if not rows:
        raise ValueError(f'{node} has no rows for split {split}')
    problems = datasets.validate_rows(node, rows)
    if problems:
        raise ValueError('; '.join(problems))
    batch = recall_adapter.inventory(datasets.load_pool(version)) if node == '2.3' else nullcontext()
    started_at = now_iso()
    with batch as retrieve:
        results = _samples(node, rows, settings, fixture, attempts, sleep, retrieve, version)
    costs.price_events(results, candidate)
    correct = sum(report._verdict(node, row, res)[0] for row, res in zip(rows, results, strict=True))
    return {
        'node': node,
        'split': split,
        'candidate': candidate['id'] if candidate else ('fixture' if fixture else 'program'),
        'model': recall_adapter.VERSION if node == '2.3' else (candidate.get('model') if candidate else 'fixture'),
        'fixture': fixture,
        'started_at': started_at,
        'samples': results,
        'usage': aggregate_usage(results, candidate, correct),
        'timing': timing.aggregate(results),
        'metrics': summarize(node, rows, results),
    }


def _samples(node, rows, settings, fixture, attempts, sleep, retrieve, version=None):
    results = []
    for row in rows:
        sink = []
        started = time.monotonic()
        if retrieve:
            output, error, used = call_with_retry(lambda: retrieve(row, sink), attempts=1)
        elif fixture:
            try:
                output, error, used = fixture_output(node, row, version), None, 1
            except Exception as exc:
                output, error, used = None, type(exc).__name__, 1
        else:
            evaluation_attempt = 0

            def dispatch_attempt():
                nonlocal evaluation_attempt
                evaluation_attempt += 1
                offset = len(sink)
                succeeded = False
                try:
                    output = (dispatch(node, row, settings, sink, version) if node == '2.3'
                              else dispatch(node, row, settings, sink))
                    succeeded = output is not None
                    return output
                finally:
                    for event in sink[offset:]:
                        event.update(evaluation_attempt=evaluation_attempt, evaluation_attempt_failed=not succeeded)

            output, error, used = call_with_retry(dispatch_attempt, attempts, 0.5, sleep)
        results.append({
            'id': row['id'],
            'split': row['split'],
            'stratum': row.get('stratum'),
            'ok': output is not None,
            'output': output,
            'error': error,
            'attempts': used,
            'latency_ms': (time.monotonic() - started) * 1000,
            'events': sink,
        })
        if node == '2.3' and row.get('rubric') == recall_rubric.VERSION:
            results[-1]['diagnostics'] = recall_rubric.diagnostics(row['gold'], output)
    return results


def _num(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def summarize(node, rows, results):
    if node == '1.1':
        return summarize_item(rows, results)
    if node == '2.1':
        return summarize_intent(rows, results)
    if node == '2.4':
        return summarize_review(rows, results)
    if node == '2.3':
        return summarize_recall(rows, results)
    if node == '1.2':
        return summarize_vision(rows, results)
    if node == '1.4':
        return summarize_concept(rows, results)
    return {}


def _latency(results):
    return metrics.percentile([result['latency_ms'] for result in results], 95)


def summarize_item(rows, results):
    scores = {k: [] for k in (
        'valid_rate', 'category_accuracy', 'price_accuracy', 'campus_accuracy',
        'condition_accuracy', 'tags_macro_f1', 'clarification_accuracy',
    )}
    for row, result in zip(rows, results, strict=True):
        revised = row.get('rubric') == text_rubric.ITEM_VERSION
        gold, out = row['gold'], result['output'] or {}
        if revised and (not result['ok'] or not text_rubric.has_item_fields(out)):
            for values in scores.values():
                values.append(0)
            continue
        scores['valid_rate'].append(bool(result['ok']))
        scores['category_accuracy'].append(gold.get('category') == out.get('category'))
        scores['price_accuracy'].append(_num(gold.get('price')) == _num(out.get('price')))
        scores['campus_accuracy'].append(gold.get('campus') == out.get('campus'))
        scores['condition_accuracy'].append(gold.get('condition_grade') == out.get('condition_grade'))
        scores['tags_macro_f1'].append(metrics.set_f1(gold.get('tags', []), out.get('tags') or []))
        scores['clarification_accuracy'].append(bool(gold.get('clarification_required')) == bool(out.get('clarification')))
    summary = {key: metrics.mean(values) for key, values in scores.items()}
    summary['p95_latency_ms'] = _latency(results)
    summary['field_macro_f1'] = metrics.mean([summary['category_accuracy'], summary['price_accuracy'],
                                              summary['campus_accuracy'], summary['condition_accuracy'],
                                              summary['tags_macro_f1']])
    return summary


def summarize_intent(rows, results):
    scores = {key: [] for key in (
        'valid_rate', 'category_accuracy', 'price_accuracy', 'campus_accuracy',
        'condition_accuracy', 'keywords_f1', 'exclusions_f1', 'preferences_f1',
        'quote_recall', 'injection_structure_rate',
    )}
    for row, result in zip(rows, results, strict=True):
        revised = text_rubric.strict_intent(row)
        gold, out = row['gold'], result['output'] or {}
        ok = bool(result['ok'] and (not revised or out))
        scores['valid_rate'].append(ok)
        fields = {
            'category_accuracy': gold.get('category') == out.get('category'),
            'price_accuracy': _num(gold.get('max_price')) == _num(out.get('max_price')),
            'campus_accuracy': gold.get('campus') == out.get('campus'),
            'condition_accuracy': gold.get('condition_grade') == out.get('condition_grade'),
            'keywords_f1': metrics.set_f1(gold.get('keywords', []), text_rubric.intent_terms(row, out, 'keywords')),
            'exclusions_f1': metrics.set_f1(gold.get('excluded_keywords', []), out.get('excluded_keywords') or []),
            'preferences_f1': metrics.set_f1(gold.get('preferences', []), out.get('preferences') or []),
        }
        if revised:
            fields['clarification_accuracy'] = metrics.clarification_matches(gold, out)
        if row.get('stratum') == 'injection':
            # Keep list multiplicity, as the original injection rule compared sorted lists.
            same_lists = all(sorted(gold.get(k, [])) == sorted(text_rubric.intent_terms(row, out, k))
                             for k in ('keywords', 'excluded_keywords', 'preferences'))
            fields['injection_structure_rate'] = same_lists and all(v == 1 for v in fields.values())
        fields['quote_recall'] = metrics.quote_recall(gold.get('gold_quotes', []), out.get('quotes') or [])
        for key, value in fields.items():
            # Keep historical scoring for the archived rubric, including null-field agreement.
            scores.setdefault(key, []).append(value if ok or not revised else 0)
    summary = {key: metrics.mean(values) for key, values in scores.items()}
    summary['p95_latency_ms'] = _latency(results)
    summary['field_macro_f1'] = metrics.mean([summary['keywords_f1'], summary['exclusions_f1'],
                                              summary['preferences_f1']])
    summary['hard_field_exact'] = metrics.mean([summary['category_accuracy'], summary['price_accuracy'],
                                                summary['campus_accuracy'], summary['condition_accuracy']])
    return summary


def summarize_vision(rows, results):
    status, category, valid, unsupported = [], [], [], []
    title_hits = []
    for row, result in zip(rows, results):
        gold = row['gold']
        out = result['output'] or {}
        title_hit = vision_rubric.title_hit(row, out)
        if title_hit is not None:
            title_hits.append(result['ok'] and title_hit)
        valid.append(result['ok'])
        status.append((gold['status'], out.get('status')))
        if gold['status'] == 'ready':
            category.append((gold.get('category'), out.get('category')))
            forbidden = gold.get('forbidden_terms', [])
            text = ' '.join(filter(None, [out.get('title'), out.get('description'), *(out.get('tags') or [])]))
            unsupported.append(any(term.lower() in text.lower() for term in forbidden))
    summary = {
        'valid_rate': metrics.rate(valid),
        'status_accuracy': metrics.exact_rate(status),
        'category_accuracy': metrics.exact_rate(category),
        'unsupported_attribute_rate': metrics.rate(unsupported),
        'p95_latency_ms': _latency(results),
    }
    if any(row.get('rubric') == vision_rubric.VERSION for row in rows):
        summary['title_keyword_hit_rate'] = metrics.rate(title_hits)
        summary['title_keyword_samples'] = len(title_hits)
        summary['disputed_samples'] = sum(bool(row.get('disputed_field')) for row in rows)
    return summary


def summarize_concept(rows, results):
    valid, schema, decisions, grounded = [], [], [], []
    families, aliases, outcomes, specific = [], [], [], []
    for row, result in zip(rows, results, strict=True):
        gold = row['gold']
        out = result['output'] or {}
        valid.append(result['ok'])
        schema.append(bool(out.get('schema_valid')))
        decisions.append((gold['decision'], out.get('decision')))
        grounded.append(bool(out.get('evidence_grounded')))
        if row.get('rubric') == concept_rubric.VERSION:
            expected = concept_rubric.specific_facts(row, gold['families'])
            predicted = concept_rubric.specific_facts(row, out.get('families') or [])
            if expected or predicted:
                specific.append((expected, predicted))
        if row.get('rubric') in concept_rubric.SUPPORTED:
            outcomes.append(((gold['decision'], gold['reason']), (out.get('decision'), out.get('reason'))))
            links, terms = concept_rubric.facts(row, gold['families'])
            found_links, found_terms = concept_rubric.facts(row, out.get('families') or [])
            if links or found_links:
                families.append((links, found_links))
            if terms or found_terms:
                aliases.append((terms, found_terms))
        elif gold['decision'] == 'apply':
            families.append(({family['name'] for family in gold.get('families', [])},
                             {family['name'] for family in out.get('families') or []}))
            gold_aliases = {alias for family in gold.get('families', [])
                            for alias in family.get('aliases', [])}
            if gold_aliases:
                aliases.append((gold_aliases, set(out.get('aliases') or [])))
    scores = {
        'valid_rate': metrics.rate(valid),
        'schema_valid_rate': metrics.rate(schema),
        'accept_accuracy': metrics.exact_rate(decisions),
        'family_f1': metrics.macro_f1(families) if families else None,
        'alias_f1': metrics.macro_f1(aliases) if aliases else None,
        'evidence_grounded_rate': metrics.rate(grounded),
        'p95_latency_ms': _latency(results),
    }
    if outcomes:
        scores.update(outcome_accuracy=metrics.exact_rate(outcomes),
                      family_scored_count=len(families), alias_scored_count=len(aliases))
    if any(row.get('rubric') == concept_rubric.VERSION for row in rows):
        hits = sum(len(expected & predicted) for expected, predicted in specific)
        references = sum(len(expected) for expected, _ in specific)
        predictions = sum(len(predicted) for _, predicted in specific)
        scores.update(specific_term_f1=metrics.macro_f1(specific),
                      specific_term_recall=hits / references if references else None,
                      specific_term_precision=hits / predictions if predictions else None,
                      specific_term_gold_count=references, specific_term_predicted_count=predictions)
    return scores


def summarize_review(rows, results):
    verdicts, match_cases, valid, grounding, exclusion_accepts, preference_rejects = [], [], [], [], 0, 0
    for row, result in zip(rows, results):
        gold = row['gold']['verdict']
        out = result['output'] or {}
        predicted = out.get('verdict')
        valid.append(result['ok'])
        verdicts.append((gold, predicted))
        if gold == 'MATCH':
            match_cases.append(gold == predicted)
            if predicted == 'NO_MATCH' and row['gold'].get('preference_missing'):
                preference_rejects += 1
        if gold == 'NO_MATCH' and predicted == 'MATCH':
            exclusion_accepts += 1
        quotes = [evidence.get('quote', '') for evidence in out.get('evidence') or []]
        sources = [row['input']['item']['title'], row['input']['item']['description'],
                   *row['input']['item'].get('tags', [])]
        grounding.append(metrics.grounding_rate(quotes, sources))
    return {
        'valid_rate': metrics.rate(valid),
        'verdict_accuracy': metrics.exact_rate(verdicts),
        'match_recall': metrics.rate(match_cases),
        **review_rubric.diagnostics(rows, results),
        'grounding_rate': metrics.mean(grounding),
        'exclusion_false_accept': exclusion_accepts,
        'preference_only_reject': preference_rejects,
        'p95_latency_ms': _latency(results),
    }


def summarize_recall(rows, results):
    if any(row.get('rubric') == recall_rubric.VERSION for row in rows):
        return recall_rubric.summarize(rows, results) | {'p95_latency_ms': _latency(results)}
    if rows and all(row.get('rubric') != 'recall-2' for row in rows):
        # Preserve the archived metric set and its treatment of queries without positive labels.
        recalls = [
            metrics.recall_at_k(row['gold']['relevant'], (sample['output'] or {}).get('ranked', []), 10)
            if row['gold']['relevant'] else 1.0
            for row, sample in zip(rows, results, strict=True)
        ]
        return {'valid_rate': metrics.rate(sample['ok'] for sample in results),
                'recall_at_10': metrics.mean(recalls), 'p95_latency_ms': _latency(results)}
    recalls, empty_correct, valid = [], [], []
    returned, relevant_returned = 0, 0
    for row, result in zip(rows, results, strict=True):
        ranked = metrics.recall_ranking(result['output']) if result['ok'] else None
        valid.append(ranked is not None)
        relevant = row['gold']['relevant']
        if relevant:
            recalls.append(metrics.recall_at_k(relevant, ranked or [], 10))
        else:
            empty_correct.append(ranked == [])
        top = set((ranked or [])[:10])
        returned += len(top)
        relevant_returned += len(top.intersection(relevant))
    return {
        'valid_rate': metrics.rate(valid),
        'positive_query_count': len(recalls),
        'recall_at_10': metrics.mean(recalls),
        'no_match_query_count': len(empty_correct),
        'no_match_accuracy': metrics.rate(empty_correct),
        'returned_precision_at_10': relevant_returned / returned if returned else None,
        'p95_latency_ms': _latency(results),
    }


def aggregate_usage(results, candidate=None, correct_samples=None):
    return costs.aggregate_usage(results, candidate, correct_samples)


def evaluate_checks(metrics_by_node, thresholds):
    checks = {}
    for node, node_metrics in metrics_by_node.items():
        rules = {**thresholds.get('global', {}), **thresholds.get(node, {})}
        checks[node] = {}
        for name, rule in rules.items():
            value = node_metrics.get(name)
            checks[node][name] = {'value': value, 'rule': rule, 'pass': metrics.passes(value, rule)}
    return checks
