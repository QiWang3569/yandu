"""The observation unit is one displayed set of candidate cards."""
from collections import Counter
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import and_, select
from sqlalchemy.orm import aliased

from .models import TelemetryEvent
from .schemas import StrictModel
from .telemetry import metrics_actor_scope


Card = Annotated[int, Field(strict=True, ge=1, le=19)]  # 10 originals plus at most 9 merges.


class BatchShown(StrictModel):
    initial_cards: list[Card] = Field(min_length=1, max_length=10)

    @model_validator(mode='after')
    def check_initial(self):
        if self.initial_cards != list(range(1, len(self.initial_cards) + 1)):
            raise ValueError('初始卡号须按展示顺序连续编号')
        return self


class Merge(StrictModel):
    kind: Literal['merge']
    cards: list[Card] = Field(min_length=2, max_length=10)
    result: Card


class Remove(StrictModel):
    kind: Literal['remove']
    card: Card


class BatchProgress(BatchShown):
    operations: list[Annotated[Merge | Remove, Field(discriminator='kind')]] = Field(max_length=10)
    saved_cards: list[Card] = Field(max_length=10)
    saved_count: int = Field(strict=True, ge=0, le=10)

    def remaining(self):
        available = set(self.initial_cards)
        next_card = len(available) + 1
        for operation in self.operations:
            if isinstance(operation, Merge):
                inputs = set(operation.cards)
                if len(inputs) != len(operation.cards) or not inputs <= available or operation.result != next_card:
                    raise ValueError('合并卡号和展示记录不一致')
                available.difference_update(inputs)
                available.add(next_card)
                next_card += 1
            else:
                if operation.card not in available:
                    raise ValueError('移除卡号和展示记录不一致')
                available.remove(operation.card)
        saved = set(self.saved_cards)
        if len(saved) != self.saved_count or len(saved) != len(self.saved_cards) or not saved <= available:
            raise ValueError('保存卡号与数量不一致')
        return available - saved


class BatchCompleted(BatchProgress):
    @model_validator(mode='after')
    def check_completed(self):
        if self.remaining():
            raise ValueError('仍有候选卡尚未核对')
        return self


class BatchCanceled(BatchProgress):
    reason: Literal['regenerated', 'input_changed', 'left']

    @model_validator(mode='after')
    def check_progress(self):
        self.remaining()
        return self


class ImportCompletion(BatchCompleted):
    attempt_id: UUID


CLIENT_EVENTS = {('vision_batch', 'shown'): BatchShown, ('vision_batch', 'completed'): BatchCompleted,
                 ('vision_batch', 'canceled'): BatchCanceled}


def summary(db, since, until, *, include_demo=False):
    shown, generated, completed, canceled = (aliased(TelemetryEvent) for _ in range(4))

    def same_attempt(record, event):
        return and_(record.node == shown.node, record.event == event, record.attempt_id == shown.attempt_id,
                    record.actor_id == shown.actor_id, record.created_at < until)

    rows = db.execute(select(generated.variant, generated.data, shown.data, completed.data, canceled.data)
                      .select_from(shown).join(generated, same_attempt(generated, 'generated'))
                      .outerjoin(completed, same_attempt(completed, 'completed'))
                      .outerjoin(canceled, same_attempt(canceled, 'canceled'))
                      .where(metrics_actor_scope(shown.actor_id, include_demo),
                             shown.node == 'vision_batch', shown.event == 'shown',
                             shown.created_at >= since, shown.created_at < until))
    buckets = {'A': Counter(), 'B': Counter()}
    for variant, generation, exposure, completion, cancel in rows:
        cards = exposure['initial_cards']
        if len(cards) != generation['candidate_count']:
            continue
        counts = buckets[variant]
        counts['shown'] += 1
        if completion and completion['initial_cards'] == cards:
            counts['complete'] += 1
            counts['saved' if completion['saved_count'] else 'zero'] += 1
            actions = completion['operations']
            counts['adjusted'] += bool(actions)
            for action in actions:
                counts[action['kind']] += 1
        elif cancel and cancel['initial_cards'] == cards:
            counts['canceled'] += 1
        else:
            counts['open'] += 1

    result = []
    for variant, counts in buckets.items():
        denominator = counts['complete']
        for key, label, unit in (
            ('adjusted', '发生合并或移除的已核对批次占比', '%'),
            ('merge', '每个已核对批次的平均合并操作次数', '次/批'),
            ('remove', '每个已核对批次的平均移除卡数', '张/批'),
        ):
            numerator = counts[key]
            scale = 100 if unit == '%' else 1
            value = round(numerator * scale / denominator, 2) if denominator else None
            result.append(dict(module='批量识图', metric=label, variant=variant, numerator=numerator,
                               denominator=denominator, value=value, unit=unit))
        for key, label in (('shown', '已展示批次'), ('saved', '完成核对且有保存的批次'),
                           ('zero', '明确核对后保存 0 件的批次'), ('canceled', '明确中途退出的批次'),
                           ('open', '尚未观测到结束的批次')):
            result.append(dict(module='批量识图', metric=label, variant=variant, numerator=counts[key],
                               denominator=None, value=counts[key], unit='批'))
    return result
