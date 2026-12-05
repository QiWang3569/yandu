import pytest

from eval.qiniu_pricing import estimate

QWEN = 'qwen/qwen3.7-flash'
DS = 'deepseek/deepseek-v4.1-flash'


def usage(prompt=1000, output=1000, cached=0):
    return dict(prompt_tokens=prompt, completion_tokens=output, prompt_tokens_details={'cached_tokens': cached})


@pytest.mark.parametrize('model,price', [(QWEN, .001), ('moonshotai/kimi-k3.1-pro', .081),
                                         ('z-ai/glm-5.4', .036), ('minimax/minimax-m4', .025)])
def test_rates_are_yuan_per_thousand(model, price):
    result = estimate(model, usage())
    assert price == result['cost_min'] == result['estimated_cost'] == result['cost_max']
    assert result['price_source'].endswith(model)
    assert result['currency'] == 'CNY'


@pytest.mark.parametrize('size,rate', [(32000, .0002), (32001, .0006), (256000, .0006), (256001, .0012)])
def test_tier_uses_total_input_for_each_request(size, rate):
    assert estimate(QWEN, usage(size, 0))['estimated_cost'] == pytest.approx(size * rate / 1000)


@pytest.mark.parametrize('time,price', [('2026-12-04T01:00:00Z', .01), ('2026-12-04T04:00:00Z', .005),
                                       ('2026-12-04T14:00:00+08:00', .01), ('2026-12-04T10:00:00Z', .005),
                                       ('2026-12-05T14:00:00+08:00', .005)])
def test_deepseek_time_is_in_shanghai(time, price):
    assert estimate(DS, usage(), time)['estimated_cost'] == price


def test_charge_subsets_once():
    u = usage(cached=500)
    u['prompt_tokens_details']['image_tokens'] = 700
    u['completion_tokens_details'] = {'reasoning_tokens': 400}
    assert estimate(QWEN, u)['estimated_cost'] == .00092
    assert estimate(QWEN, {'input_tokens': 1000, 'output_tokens': 1000,
                           'prompt_cache_miss_tokens': 500})['estimated_cost'] == .00092


def test_unknown_cache_or_time_are_not_false_precision():
    data = estimate(DS, usage(cached=None), '2026-12-05T01:00:00')
    assert data['cost_min'] == .00402 and data['cost_max'] == .01
    assert data['estimated_cost'] == .01 and len(data['assumptions']) >= 3


@pytest.mark.parametrize('bad', [{}, usage(-1), usage(1.5), usage(100, cached=200),
                                 {**usage(), 'input_tokens': 1}, {**usage(), 'prompt_cache_miss_tokens': 1200},
                                 {**usage(), 'cache_creation_input_tokens': 1}])
def test_unknown_is_not_free(bad):
    assert estimate('unknown', usage()) is None
    assert estimate(QWEN, bad)['estimated_cost'] is None


def test_kimi_cache_creation_does_not_double_bill_input():
    model = 'moonshotai/kimi-k3.1-pro'
    u = usage(output=0, cached=200)
    details = u['prompt_tokens_details']
    details['cache_creation_tokens'] = 500
    base = 0.01066
    d = estimate(model, u)
    assert d['estimated_cost'] == d['cost_min'] == base
    assert d['cost_max'] == pytest.approx(base + 0.0065)
    details['cache_creation'] = {'ephemeral_5m_input_tokens': 100, 'ephemeral_1h_input_tokens': 400}
    d = estimate(model, u)
    assert d['cost_max'] == d['estimated_cost'] == d['cost_min'] == pytest.approx(base + 0.0052)
    details['cache_creation_tokens'] = 450
    assert estimate(model, u)['estimated_cost'] is None


def test_qwen38_has_its_own_rate_and_cache_creation_charge():
    model = 'qwen/qwen3.8-flash-next'
    u = usage(cached=500)
    assert estimate(model, u)['estimated_cost'] == .00355
    assert estimate(QWEN, u)['estimated_cost'] == .00092
    u['prompt_tokens_details'].update(cache_creation_input_tokens=100)
    d = estimate(model, u)
    assert d['estimated_cost'] == d['cost_min'] == d['cost_max'] == .003575
    assert d['price_source'].endswith(model)
