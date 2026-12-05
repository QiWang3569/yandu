"""Offline estimate for standard Qiniu chat usage (including automatic cache hits)."""
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

CARD = json.loads(Path(__file__).with_name('prices.qiniu.json').read_text(encoding='utf-8'),
                  parse_float=Decimal)


def _counts(objects, keys):
    counts = [obj[k] for obj in objects if isinstance(obj, dict) for k in keys if obj.get(k) is not None]
    if counts and not all(type(x) is int and x >= 0 and x == counts[0] for x in counts):
        raise ValueError('Inconsistent or invalid token counts')
    return counts[0] if counts else None


def _time_factors(card, requested_at, notes):
    low = card.get('off_peak_factor')
    if low is None:
        return 1, 1
    try:
        dt = datetime.fromisoformat(requested_at.replace('Z', '+00:00'))
        if dt.utcoffset() is None:
            raise ValueError
        dt = dt.astimezone(ZoneInfo('Asia/Shanghai'))
    except (ValueError, OverflowError, AttributeError, TypeError):
        notes.append('请求时间缺失或不含时区，按闲时至高峰估算')
        return low, 1
    if dt.weekday() < 5 and (9 <= dt.hour < 12 or 14 <= dt.hour < 18):
        notes.append('北京时间处于工作日高峰窗口，未校验法定节假日，按高峰估算并保留闲时情景')
        return low, 1
    notes.append('按北京时间闲时单价估算')
    return low, low


def estimate(model: str, usage: dict, requested_at: str | None = None) -> dict | None:
    card = CARD['models'].get(model)
    if card is None:
        return None
    notes = ['按公开单价快照估算普通推理及自动缓存，未计套餐、折扣或额外工具费用']
    result = dict(estimated_cost=None, cost_min=None, cost_max=None, currency=CARD['currency'],
                  price_source=card['source'], price_as_of=CARD['as_of'], assumptions=notes)
    if 'schedule_source' in card:
        result['schedule_source'] = card['schedule_source']
    usage = usage if isinstance(usage, dict) else {}
    details = [usage, usage.get('prompt_tokens_details'), usage.get('input_tokens_details')]
    try:
        prompt = _counts([usage], ('prompt_tokens', 'input_tokens'))
        output = _counts([usage], ('completion_tokens', 'output_tokens'))
        if prompt is None or output is None:
            notes.append('缺少输入或输出用量，无法估价')
            return result
        cached = _counts(details, ('cached_tokens', 'prompt_cache_hit_tokens', 'cache_hit_tokens'))
        missed = _counts([usage], ('prompt_cache_miss_tokens',))
        if missed is not None:
            if cached is not None and cached + missed != prompt:
                raise ValueError
            cached = prompt - missed
        if cached is not None and not (0 <= cached <= prompt):
            raise ValueError
        total = _counts([usage], ('total_tokens',))
        if total is not None and total != prompt + output:
            raise ValueError
        created = _counts(details, ('cache_creation_input_tokens', 'cache_creation_tokens', 'cache_write_tokens'))
        lifetimes = [part.get('cache_creation') for part in details if isinstance(part, dict)]
        short = _counts(lifetimes, ('ephemeral_5m_input_tokens',)) or 0
        long = _counts(lifetimes, ('ephemeral_1h_input_tokens',)) or 0
        if created is None:
            created = short + long
        if short + long > created or created + (cached or 0) > prompt:
            raise ValueError
        if ((created and ('create' not in card['tiers'][0] or 'prompt_tokens' not in usage))
                or any(_counts(details, (k,)) for k in ('cache_read_input_tokens', 'explicit_cached_tokens'))):
            notes.append('存在未覆盖的缓存计价方式，需按对应接口另行计价')
            return result
    except ValueError:
        notes.append('token 计数无效或冲突，无法估价')
        return result
    tier = next(t for t in card['tiers'] if t['through'] is None or prompt <= t['through'])
    low, high = _time_factors(card, requested_at, notes)
    if cached is None:
        notes.append('未报告自动缓存命中数，点估计按无缓存，范围覆盖全部命中至零命中')

    if long and 'create_1h' not in tier:
        notes.append('单价快照缺少一小时缓存创建单价')
        return result
    remaining = created - short - long if 'create_1h' in tier else 0
    if remaining:
        notes.append('缓存创建未注明有效期，按默认价估算，范围上限按一小时单价')
    result['rates_per_1k_before_time_adjustment'] = {k: float(v) for k, v in tier.items() if k != 'through'}
    result['time_factor'] = float(high)

    def charge(hits, factor, hour=long):
        fee = ((prompt - hits - created) * tier['input'] + hits * tier['cache'] + output * tier['output']
               + (created - hour) * tier.get('create', 0) + hour * tier.get('create_1h', 0))
        return float(fee * factor / CARD['unit_tokens'])

    minimum = charge(prompt - created if cached is None else cached, low)
    maximum = charge(cached or 0, high, long + remaining)
    result.update(estimated_cost=charge(cached or 0, high), cost_min=minimum, cost_max=maximum)
    return result
