"""Compare adjacent UTC windows of listing mix and AI quality observations."""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from fractions import Fraction
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from app import batch_metrics, draft_metrics, recall_telemetry
from app.models import Item
from app.schemas import CATEGORIES


def observations(db, start, end):
    rows = db.execute(select(Item.category, func.count()).where(
        Item.created_at >= start, Item.created_at < end, ~Item.seller_id.like('demo-%')
    ).group_by(Item.category))
    counts = Counter()
    for category, count in rows:
        counts[category if category in CATEGORIES else '其他或历史类目'] += count
    total = sum(counts.values())
    result = {('商品类目占比', category): (counts[category], total)
              for category in [*CATEGORIES, '其他或历史类目']}
    for row in draft_metrics.summary(db, start, end, include_demo=False):
        if row['metric'] == '代蹲 · 必需项改动率':
            result[(row['metric'], row['variant'])] = (row['numerator'], row['denominator'])
    for row in batch_metrics.summary(db, start, end, include_demo=False):
        if row['unit'] == '%':
            result[(row['metric'], row['variant'])] = (row['numerator'], row['denominator'])
    for row in recall_telemetry.summary(db, start, end, include_demo=False):
        if row['metric'] == '已选商品中未进入候选的占比' and row['variant'] == '线上全部可核配对':
            result[(row['metric'], row['variant'])] = (row['numerator'], row['denominator'])
    return result


def compare_windows(db, end, recent_days, baseline_days, min_samples, threshold_pp):
    if min(recent_days, baseline_days, min_samples, threshold_pp) < 1 or threshold_pp > 100:
        raise ValueError('窗口天数、样本下限须为正整数，百分点阈值须为 1–100。')
    split = end - timedelta(days=recent_days)
    start = split - timedelta(days=baseline_days)
    baseline = observations(db, start, split)
    recent = observations(db, split, end)
    metrics = []
    for metric, group in baseline:
        old_n, old_d = baseline[(metric, group)]
        new_n, new_d = recent[(metric, group)]
        delta = (Fraction(new_n * 100, new_d) - Fraction(old_n * 100, old_d)
                 if old_d and new_d else None)
        if min(old_d, new_d) < min_samples:
            status = 'insufficient'
        else:
            change = abs(delta) if metric == '商品类目占比' else delta
            status = 'alert' if change >= threshold_pp else 'stable'
        metrics.append(dict(metric=metric, group=group, baseline=dict(n=old_n, d=old_d),
                            recent=dict(n=new_n, d=new_d), delta_pp=round(float(delta), 3) if delta is not None else None,
                            status=status))
    return dict(baseline_start=start.isoformat() + 'Z', recent_start=split.isoformat() + 'Z',
                end_exclusive=end.isoformat() + 'Z', min_samples=min_samples, threshold_pp=threshold_pp,
                metrics=metrics)


def open_database():
    load_dotenv(ROOT / '.env')
    url = make_url(os.environ.get('DATABASE_URL') or f'sqlite:///{ROOT / "data/yandu.db"}')
    if url.get_backend_name() == 'sqlite':
        if not url.database or not Path(url.database).is_file():
            raise ValueError('请通过 DATABASE_URL 指定已有的 SQLite 文件。')
        return create_engine(URL.create('sqlite', database=Path(url.database).resolve().as_uri(),
                                        query={'mode': 'ro', 'uri': 'true'}))
    if url.get_backend_name() != 'postgresql':
        raise ValueError('支持 SQLite 和 PostgreSQL。')
    return create_engine(url, isolation_level='REPEATABLE READ')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--end-date', type=date.fromisoformat, default=datetime.now(timezone.utc).date(),
                        help='UTC exclusive end at 00:00 (YYYY-MM-DD, default today)')
    parser.add_argument('--recent-days', type=int, default=7)
    parser.add_argument('--baseline-days', type=int, default=28)
    parser.add_argument('--min-samples', type=int, default=30)
    parser.add_argument('--threshold-pp', type=int, default=10)
    parser.add_argument('--fail-on-alert', action='store_true')
    args = parser.parse_args()
    try:
        engine = open_database()
        try:
            with Session(engine) as db:
                if engine.dialect.name == 'postgresql':
                    db.execute(text('SET TRANSACTION READ ONLY'))
                else:
                    db.execute(text('BEGIN'))
                report = compare_windows(db, datetime.combine(args.end_date, time.min), args.recent_days,
                                         args.baseline_days, args.min_samples, args.threshold_pp)
        finally:
            engine.dispose()
    except (ValueError, OverflowError) as exc:
        parser.error(str(exc))
    except SQLAlchemyError as exc:
        parser.exit(2, f'数据库读取失败（{type(exc).__name__}），请核对连接、权限和当前表结构。\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(args.fail_on_alert and any(row['status'] == 'alert' for row in report['metrics']))


if __name__ == '__main__':
    sys.exit(main())
