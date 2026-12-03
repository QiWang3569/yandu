"""Export one frozen, full-inventory round per randomly sampled task for human review."""
import csv
import io
import json

from sqlalchemy import func, select

from .recall_telemetry import RecallRound, metrics_intent_scope


def audit_csv(db, since, until, tasks, *, include_demo=False):
    scope = (RecallRound.completed_at >= since, RecallRound.completed_at < until,
             RecallRound.scoped_item_id.is_(None))
    task_ids = db.scalars(select(RecallRound.intent_id)
                          .where(*scope, metrics_intent_scope(RecallRound.intent_id, include_demo))
                          .group_by(RecallRound.intent_id).order_by(func.random()).limit(tasks)).all()
    buf = io.StringIO(newline='')
    writer = csv.writer(buf)
    writer.writerow(['任务编号', '条件版本', '轮次编号', '库存时间 UTC', '确认条件（价格单位为分）',
                     '商品编号', '商品标题', '描述', '标签', '类目', '价格（分）', '校区', '成色',
                     '通过程序硬筛', '已提醒过', '线上入选', '关键词入选', '向量入选', '精筛版本',
                     '精筛判定', '人工核对（符合/不符合/资料不足）'])

    def safe(value):
        # Spreadsheet applications may execute formulas even in quoted CSV fields.
        text = str(value or '')
        return "'" + text if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')) else text

    for task_id in task_ids:
        batch = db.scalar(select(RecallRound).where(RecallRound.intent_id == task_id, *scope)
                          .order_by(RecallRound.captured_at, RecallRound.id).limit(1))
        for item in batch.inventory:
            item_id = item['id']
            writer.writerow([task_id, batch.condition_version, batch.id, batch.captured_at.isoformat(),
                             json.dumps(batch.spec, ensure_ascii=False), item_id, safe(item['title']),
                             safe(item['description']), safe('、'.join(item['tags'])), safe(item['category']),
                             item['price_cents'], safe(item['campus']), safe(item['condition_grade']),
                             int(item['eligible']), int(item['previously_notified']), int(item_id in batch.served_ids),
                             int(item_id in batch.keyword_ids),
                             '' if batch.vector_ids is None else int(item_id in batch.vector_ids), batch.review_variant,
                             (batch.review_verdicts or {}).get(item_id, ''), ''])
    return '\ufeff' + buf.getvalue()
