import asyncio
import json

import httpx
import pytest
from fastapi import HTTPException

from app import buyer_agent, vision
from app.config import Settings
from eval import adapters, cli, costs, datasets, runner

CUSTOM = {'id': 'test', 'model': 'test-model', 'currency': 'CNY',
          'price_per_1k_input': 0.25, 'price_per_1k_output': 1}
USAGE = {'prompt_tokens': 4, 'completion_tokens': 3,
         'prompt_tokens_details': {'cached_tokens': 2}}


def event(**overrides):
    return {'model': 'test-model', 'node': 'chat', 'usage': USAGE, **overrides}


def test_partial_tokens_are_neither_zero_nor_full_cost():
    events = [event(), event(usage={'input_tokens': 0}), event(error='transport', usage=None)]
    usage = runner.aggregate_usage([{'ok': False, 'events': events}], CUSTOM)
    assert usage['calls'] == 3
    assert usage['input_tokens'] is usage['output_tokens'] is None
    assert usage['known_input_tokens'] == 4 and usage['known_output_tokens'] == 3
    assert usage['usage_coverage'] == usage['price_coverage'] == 1 / 3
    assert usage['estimated_cost'] is usage['cost_min'] is usage['cost_max'] is None
    assert usage['known_cost'] == .004
    assert usage['failed_calls'] == 1 and usage['failures'] == 1


def test_unavailable_prices_and_model_mismatch():
    samples = [{'ok': True, 'events': [event()]}]
    for price in (None, {}, {**CUSTOM, 'price_per_1k_output': -1},
                  {**CUSTOM, 'price_per_1k_output': None}, {**CUSTOM, 'price_model': 'other'}):
        totals = costs.aggregate_usage(samples, price)
        assert totals['known_cost'] is totals['estimated_cost'] is None
        assert totals['usage_coverage'] == 1 and totals['price_coverage'] == 0
    samples[0]['events'][0]['usage'] = {'input_tokens': 0, 'output_tokens': 0}
    totals = costs.aggregate_usage(samples, CUSTOM)
    assert totals['estimated_cost'] == 0 and totals['price_coverage'] == 1


def test_qiniu_only_applies_to_qiniu_gateway_or_explicit_opt_in(monkeypatch):
    model = 'qwen/qwen3.7-flash'
    raw = {'id': 'test', 'model': model, 'base_url_env': 'PRICE_TEST_HOST'}
    monkeypatch.setenv('PRICE_TEST_HOST', 'https://api.qnaigc.com.fake.invalid')
    assert costs.estimate(event(model=model), cli.resolve_candidate(raw)) is None
    monkeypatch.setenv('PRICE_TEST_HOST', 'https://api.qnaigc.com/v1')
    candidate = cli.resolve_candidate(raw)
    value = costs.estimate(event(model=model), candidate)
    assert value['currency'] == 'CNY' and 'qiniu.com' in value['price_source']
    assert value['cost_min'] <= value['estimated_cost'] <= value['cost_max']
    override = cli.resolve_candidate({**CUSTOM, **raw})
    assert costs.estimate(event(model=model), override)['estimated_cost'] == .004
    assert costs.estimate(event(model='unlisted-model'), override) is None


def test_no_provider_call_has_zero_external_cost():
    u = costs.aggregate_usage([{'ok': True, 'events': [{'node': 'program'}]}])
    assert u['calls'] == 0 and u['estimated_cost'] == u['input_tokens'] == 0
    assert u['usage_coverage'] is u['cost_per_correct_sample'] is None


def test_invalid_text_then_success_records_one_event_each(monkeypatch):
    replies = iter(('bad json', '{"ok":true}'))

    def handler(request):
        return httpx.Response(200, json={
            'choices': [{'message': {'content': next(replies)}}],
            'usage': {**USAGE, 'message': 'sensitive'}})

    cls = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kw: cls(transport=httpx.MockTransport(handler), **kw))

    def dispatch(node, row, settings, sink):
        return buyer_agent.chat_json('system', {}, settings, observer=sink.append)

    monkeypatch.setattr(runner, 'dispatch', dispatch)
    settings = adapters.text_settings(Settings(), 'test-model', 'https://test.invalid', 'placeholder')
    rows = [{'id': 'a', 'split': 'dev'}]
    samples = runner._samples('1.1', rows, settings, False, 2, lambda _: None, None)
    events = samples[0]['events']
    assert len(events) == 2 and samples[0]['ok']
    assert 'sensitive' not in json.dumps(events)
    assert [e['evaluation_attempt_failed'] for e in events] == [True, False]
    assert all(e['usage'] == USAGE and e['requested_at'].endswith('+00:00') for e in events)
    costs.price_events(samples, CUSTOM)
    totals = costs.aggregate_usage(samples, correct_samples=1)
    assert totals['input_tokens'] == 8 and totals['output_tokens'] == 6
    assert totals['successful_calls'] == totals['failed_calls'] == totals['retry_calls'] == 1
    assert totals['estimated_cost'] == totals['cost_per_correct_sample'] == .008
    assert totals['failures'] == 0


def test_vision_inner_retries_are_counted_and_invalid_response_counted_once(monkeypatch):
    responses = iter([httpx.Response(429, json={'usage': USAGE}),
                      httpx.Response(200, json={'usage': USAGE, 'choices': []})])
    cls = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: cls(
        transport=httpx.MockTransport(lambda request: next(responses)), **kw))
    events = []
    settings = adapters.vision_settings(Settings(), 'test-model', 'https://test.invalid', 'placeholder')
    service = vision.VisionService(settings, observer=events.append)
    with pytest.raises(HTTPException):
        asyncio.run(service._complete([b'example'], '', 'system', vision.VisionDraft, 1))
    assert [e['http_status'] for e in events] == [429, 200]
    totals = costs.aggregate_usage([{'ok': False, 'events': events}], CUSTOM)
    assert totals['calls'] == totals['failed_calls'] == 2 and totals['retry_calls'] == 1
    assert totals['estimated_cost'] == .008 and totals['cost_per_correct_sample'] is None


def test_dry_budget_includes_candidate_multiplicity_and_nested_retries(tmp_path, monkeypatch, capsys):
    config = {'text': [CUSTOM, {**CUSTOM, 'id': 'text2'}], 'vision': [{**CUSTOM, 'id': 'vision'}]}
    file = tmp_path / 'models.json'
    file.write_text(json.dumps(config))
    monkeypatch.setattr(datasets, 'verify_manifest', lambda: (True, {}))
    args = ['dry-run', '--config', str(file), '--node', '1.1,1.2,2.3,1.1', '--attempts', '3',
            '--expected-input-tokens', '4', '--expected-output-tokens', '3']
    assert cli.main(args) == 0
    plan = json.loads(capsys.readouterr().out)
    t, v = plan['rows']['1.1'], plan['rows']['1.2']
    assert plan['estimated_model_calls'] == t * 2 + v
    assert plan['max_model_calls'] == 3 * (t * 2 + 2 * v)
    assert plan['available_model_calls'] == 0
    assert plan['plan'][0]['estimated_cost_no_retries'] == .004 * t
    assert cli.main(args + ['--candidate', 'vision', '--max-calls', str(v)]) == 2
    augmented = json.loads(capsys.readouterr().out)
    assert augmented['estimated_model_calls'] == v and augmented['max_model_calls'] == 6 * v


def test_refuse_before_first_request_or_write(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, 'available', lambda _: True)
    monkeypatch.setattr(datasets, 'verify_manifest', lambda: (True, {}))
    monkeypatch.setattr(runner, 'run_node', lambda *a, **kw: pytest.fail('request attempted'))
    folder = tmp_path / 'output'
    assert cli.main(['run', '--node', '2.4', '--real', '--max-calls', '0', '--out', str(folder)]) == 2
    assert 'exceeds --max-calls' in capsys.readouterr().err
    assert not folder.exists()


def test_fixture_reports_zero_cost_without_credentials(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, 'available', lambda _: False)
    monkeypatch.setattr(datasets, 'verify_manifest', lambda: (True, {}))
    assert cli.main(['run', '--node', '2.4', '--fixture', '--candidate', 'text-primary',
                     '--max-calls', '0', '--out', str(tmp_path)]) == 0
    saved = cli.load_json(tmp_path / 'results.json')
    assert saved['usage_by_candidate']['text-primary']['calls'] == 0
    assert saved['usage_by_candidate']['text-primary']['correct_samples'] == 20
    assert saved['manifest']['request_plan']['max_model_calls'] == 0
    assert 'Provider cost estimates' in (tmp_path / 'summary.md').read_text()


@pytest.mark.parametrize('field', ['prompt_tokens_details', 'input_tokens_details'])
def test_usage_keeps_supported_cache_creation_counters(field):
    from app.provider_accounting import sanitized_usage

    counts = {'ephemeral_5m_input_tokens': 2, 'ephemeral_1h_input_tokens': 0}
    safe = {field: {'cache_creation': counts}}
    assert sanitized_usage({field: {'cache_creation': {**counts, 'extra': 'private'}}}) == safe
    bad = {'ephemeral_5m_input_tokens': -1, 'ephemeral_1h_input_tokens': False}
    assert sanitized_usage({field: {'cache_creation': bad}}) == {field: {'cache_creation': {}}}


def test_aggregate_can_price_direct_adapter_events_without_cli():
    samples = [{'ok': True, 'events': [event(model='qwen/qwen3.7-flash', provider='qiniu')]}]
    usage = costs.aggregate_usage(samples)
    assert usage['currency'] == 'CNY' and usage['estimated_cost'] > 0
    runs = [{'candidate': 'model', 'node': '1.1', 'usage': usage, 'samples': samples}]
    total = costs.by_candidate(runs)['model']
    assert total['estimated_cost'] == usage['estimated_cost']
    assert total['correct_samples'] is None


def test_timing_interpolates_pooled_samples_and_includes_failures():
    from eval import timing

    a = [{'ok': True, 'latency_ms': 30, 'events': [event(http_elapsed_ms=10, elapsed_ms=11)]}]
    b = [{'ok': False, 'latency_ms': 100,
          'events': [event(error='transport', http_elapsed_ms=20), event(http_elapsed_ms=30)]}]
    runs = [{'candidate': 'm', 'samples': items, 'timing': timing.aggregate(items)} for items in (a, b)]
    total = timing.by_candidate(runs)['m']
    assert total['latency_ms']['p50'] == 65 and total['latency_ms']['p95'] == 96.5
    assert total['http_elapsed_ms']['count'] == 3 and total['http_elapsed_ms']['p95'] == 29
    assert total['elapsed_ms']['count'] == 1 and timing.summary([])['p50'] is None
