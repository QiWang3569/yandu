"""Command line entry point: ``python -m eval.cli <command>``.

Real model calls require an explicit --real flag. Fixture runs exist only to test
the harness and are rejected by ``verify`` as final evidence.
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from app import buyer_agent, concept_learning, services
from app.config import Settings
from app.vision import SYSTEM_PROMPT, VisionDraft, VisionService

from . import adapters, datasets, report, runner

HERE = Path(__file__).resolve().parent
NODES = ('1.1', '1.2', '2.1', '2.3', '2.4', '1.4')
KIND = {'1.1': 'text', '2.1': 'text', '2.4': 'text', '1.4': 'text',
        '1.2': 'vision', '2.3': 'program'}


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def load_models(path):
    return load_json(path)


def load_thresholds(path):
    return load_json(path)


def resolve_candidate(candidate):
    return {
        'id': candidate['id'],
        # An env var (when set) overrides the ID committed in the config.
        'model': os.getenv(candidate.get('model_env', ''), '') or candidate.get('model', ''),
        'url': os.getenv(candidate.get('base_url_env', ''), ''),
        'key': os.getenv(candidate.get('key_env', ''), ''),
        'label': candidate.get('label', candidate['id']),
    }


def available(candidate):
    return bool(candidate['model'] and candidate['url'] and candidate['key'])


def settings_for(kind, base, candidate):
    if kind == 'text':
        return adapters.text_settings(base, candidate['model'], candidate['url'], candidate['key'])
    if kind == 'vision':
        return adapters.vision_settings(base, candidate['model'], candidate['url'], candidate['key'])
    return adapters.embedding_settings(base, candidate['model'], candidate['url'], candidate['key'])


def selected_nodes(value):
    if value in (None, 'all'):
        return list(NODES)
    nodes = [item.strip() for item in value.split(',') if item.strip()]
    unknown = [node for node in nodes if node not in NODES]
    if unknown:
        raise SystemExit(f'unknown nodes: {unknown}')
    return nodes


def cmd_freeze(args):
    manifest = datasets.build_manifest(args.version, args.frozen_at, args.annotator)
    datasets.MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


def cmd_check_models(args):
    config = load_models(args.config)
    base = Settings()
    results = {}
    for kind in ('text', 'vision', 'embedding'):
        for raw in config.get(kind, []):
            candidate = resolve_candidate(raw)
            if not available(candidate):
                missing = [raw.get(name) for name in ('model_env', 'base_url_env', 'key_env')
                           if name != 'model_env' or not raw.get('model')]
                missing = [name for name in missing if not os.getenv(name or '', '')]
                results[candidate['id']] = {'status': 'UNAVAILABLE', 'missing_env': missing}
                continue
            settings = settings_for(kind, base, candidate)
            try:
                if kind == 'text':
                    buyer_agent.chat_json('只返回 JSON {"ok": true}', {'ping': '1'}, settings, max_tokens=256)
                elif kind == 'vision':
                    image = adapters.render_image({'shape': 'lamp', 'label': 'Lamp'})
                    asyncio.run(VisionService(settings)._complete([image], '', SYSTEM_PROMPT, VisionDraft, 300))
                else:
                    vector = services.embed('ping', settings)
                    if not vector or len(vector) != 1536:
                        raise ValueError('bad embedding')
                results[candidate['id']] = {'status': 'OK', 'model': candidate['model']}
            except Exception as exc:
                results[candidate['id']] = {'status': 'FAIL', 'model': candidate['model'],
                                            'error': type(exc).__name__}
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def cmd_dry_run(args):
    nodes = selected_nodes(args.node)
    counts = {}
    for node in nodes:
        rows = datasets.load_rows(node, args.split)
        problems = datasets.validate_rows(node, rows)
        if problems:
            print('\n'.join(problems), file=sys.stderr)
            return 2
        counts[node] = len(rows)
    ok, details = datasets.verify_manifest()
    calls = sum(count for node, count in counts.items() if KIND[node] != 'program')
    print(json.dumps({'split': args.split, 'rows': counts, 'estimated_model_calls': calls,
                      'dataset_manifest_ok': ok, 'dataset_manifest': details}, ensure_ascii=False, indent=2))
    return 0 if ok else 2


def cmd_real(args):
    if not args.real and not args.fixture:
        print('refusing to run: pass --real for provider calls or --fixture for harness plumbing', file=sys.stderr)
        return 2
    nodes = selected_nodes(args.node)
    config = load_models(args.config)
    thresholds = load_thresholds(args.thresholds)
    ok, details = datasets.verify_manifest()
    if not ok:
        print(f'refusing run: dataset manifest mismatch {details}', file=sys.stderr)
        return 2
    manifest = load_json(datasets.MANIFEST_PATH)
    previous = Path(args.out) / 'results.json'
    if previous.is_file() and load_json(previous).get('manifest', {}).get('dataset_version') != manifest['version']:
        print('refusing to overwrite a report for another dataset version, choose a new --out', file=sys.stderr)
        return 2
    base = Settings()
    model_rows = {'text': [], 'vision': []}
    unavailable = []
    runs = []
    prompt_versions = {
        '1.1': services.ITEM_PROMPT_VERSION,
        '1.2': __import__('app.vision', fromlist=['PROMPT_VERSION']).PROMPT_VERSION,
        '2.1': services.INTENT_PROMPT_VERSION,
        '2.3': 'lexical-alias-1',
        '2.4': buyer_agent.REVIEW_PROMPT_VERSION,
        '1.4': concept_learning.PROMPT_VERSION,
    }
    for kind in ('text', 'vision'):
        for raw in config.get(kind, []):
            if args.candidate and raw['id'] not in args.candidate:
                continue
            candidate = resolve_candidate(raw)
            if not available(candidate):
                unavailable.append(candidate['id'])
                missing = [raw.get(name) for name in ('model_env', 'base_url_env', 'key_env')
                           if name != 'model_env' or not raw.get('model')]
                missing = [name for name in missing if not os.getenv(name or '', '')]
                print(f"UNAVAILABLE {candidate['id']}: missing {missing}")
                continue
            model_rows[kind].append({'id': candidate['id'], 'model': candidate['model']})
            settings = settings_for(kind, base, candidate)
            for node in nodes:
                if KIND[node] != kind:
                    continue
                print(f'running {node} on {candidate["id"]} ({candidate["model"]})', file=sys.stderr)
                runs.append(runner.run_node(node, args.split, settings, candidate,
                                            fixture=args.fixture, attempts=args.attempts))
    if '2.3' in nodes:
        print('running 2.3 (programmatic lexical recall)', file=sys.stderr)
        runs.append(runner.run_node('2.3', args.split, base, None,
                                    fixture=args.fixture, attempts=1))
    checks = {}
    for run in runs:
        node_checks = runner.evaluate_checks({run['node']: run['metrics']}, thresholds)
        checks.setdefault(run['candidate'], {})[run['node']] = node_checks[run['node']]
    eval_manifest = {
        'dataset_version': manifest.get('version'),
        'dataset_sha': datasets.manifest_hashes(manifest),
        'dataset_purpose': manifest.get('purpose'),
        'dataset_verified': ok,
        'git_sha': datasets.git_sha(),
        'git_dirty': datasets.git_dirty(),
        'prompt_versions': prompt_versions,
        'models': model_rows,
        'unavailable': unavailable,
        'fixture': bool(args.fixture),
        'split': args.split,
        'generated_at': runner.now_iso(),
        'thresholds': thresholds,
    }
    report.write_report(args.out, eval_manifest, runs, checks)
    print(json.dumps({'out': str(args.out), 'runs': len(runs), 'unavailable': unavailable,
                      'checks': checks}, ensure_ascii=False, indent=2))
    return 0


def check_recorded_dataset(data):
    manifest = data.get('manifest', {})
    version, hashes = manifest.get('dataset_version'), manifest.get('dataset_sha')
    if not version or not hashes:
        return False, {'report': 'missing dataset version or hashes'}
    ok, details = datasets.verify_manifest(version, hashes)
    if not ok:
        return ok, details
    for run in data.get('runs', []):
        node, split = run.get('node'), run.get('split')
        if node not in NODES or split not in (*datasets.SPLITS, 'all') or split != manifest.get('split'):
            return False, {'unexpected_run': [node, split]}
        rows = datasets.load_rows(node, split, version)
        wanted = {(r['id'], r['split']) for r in rows}
        found = [(r.get('id'), r.get('split')) for r in run.get('samples', [])]
        if set(found) != wanted or len(found) != len(wanted):
            return False, {'sample_list_mismatch': [node, split]}
    return ok, details


def cmd_cases(args):
    path = Path(args.report) / 'results.json'
    if not path.exists():
        print(f'missing results.json under {args.report}', file=sys.stderr)
        return 2
    data = json.loads(path.read_text(encoding='utf-8'))
    ok, details = check_recorded_dataset(data)
    if not ok:
        print(f'refusing case comparison: {details}', file=sys.stderr)
        return 2
    rows = datasets.load_rows(args.node, version=details['version'])
    runs = [run for run in data.get('runs', [])
            if run['node'] == args.node and (not args.candidate or run['candidate'] in args.candidate)]
    if not runs:
        print(f'no runs for node {args.node}', file=sys.stderr)
        return 1
    for run in runs:
        cases = report.case_rows(run, rows)
        print(f"## {run['node']} / {run['candidate']} / {run['model']} / {run['split']}")
        print(report.render_cases(cases))
        print(json.dumps({'node': run['node'], 'candidate': run['candidate'], 'split': run['split'],
                          'correct': [case['id'] for case in cases if case['correct']],
                          'wrong': [case['id'] for case in cases if not case['correct']]},
                         ensure_ascii=False))
        print()
    return 0


def cmd_verify(args):
    ok, problems = report.verify_report(args.path)
    path = Path(args.path) / 'results.json'
    dataset_ok, details = check_recorded_dataset(load_json(path) if path.exists() else {})
    print(json.dumps({'report_ok': ok, 'problems': problems,
                      'dataset_manifest_ok': dataset_ok, 'dataset': details}, ensure_ascii=False, indent=2))
    return 0 if ok and dataset_ok else 1


def build_parser():
    parser = argparse.ArgumentParser(prog='eval')
    sub = parser.add_subparsers(dest='command', required=True)

    freeze = sub.add_parser('freeze-datasets')
    freeze.add_argument('--version', required=True)
    freeze.add_argument('--frozen-at', required=True)
    freeze.add_argument('--annotator', required=True)
    freeze.set_defaults(func=cmd_freeze)

    check = sub.add_parser('check-models')
    check.add_argument('--config', default=str(HERE / 'models.json'))
    check.set_defaults(func=cmd_check_models)

    dry = sub.add_parser('dry-run')
    dry.add_argument('--node', default='all')
    dry.add_argument('--split', default='sealed_test', choices=['all', 'dev', 'sealed_test'])
    dry.set_defaults(func=cmd_dry_run)

    real = sub.add_parser('run')
    real.add_argument('--node', default='all')
    real.add_argument('--split', default='sealed_test', choices=['all', 'dev', 'sealed_test'])
    real.add_argument('--config', default=str(HERE / 'models.json'))
    real.add_argument('--thresholds', default=str(HERE / 'thresholds.json'))
    real.add_argument('--candidate', action='append', default=[])
    real.add_argument('--out', required=True)
    real.add_argument('--attempts', type=int, default=3)
    real.add_argument('--real', action='store_true')
    real.add_argument('--fixture', action='store_true')
    real.set_defaults(func=cmd_real)

    cases = sub.add_parser('cases')
    cases.add_argument('--report', required=True)
    cases.add_argument('--node', required=True, choices=list(NODES))
    cases.add_argument('--candidate', action='append', default=[])
    cases.set_defaults(func=cmd_cases)

    verify = sub.add_parser('verify')
    verify.add_argument('path')
    verify.set_defaults(func=cmd_verify)
    return parser


def sanitize_proxy_env():
    """httpx mis-parses the bracketed IPv6 form ``[::1]`` as a port in NO_PROXY."""
    value = os.environ.get('NO_PROXY') or os.environ.get('no_proxy')
    if value and '[::1]' in value:
        os.environ['NO_PROXY'] = ','.join(part for part in value.split(',') if part.strip() != '[::1]')
        os.environ.pop('no_proxy', None)


def main(argv=None):
    sanitize_proxy_env()
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
