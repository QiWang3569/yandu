"""Combine Locust CSV stats and record_resources.sh CSV into a Markdown report.

Usage:
  .venv/bin/python loadtest/summarize_report.py \
      --stats loadtest/results/mixed_stats.csv \
      --resources loadtest/results/mixed_resources.csv \
      --out loadtest/results/mixed_summary.md
"""

from __future__ import annotations

import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path


def _parse_mib(mem_field: str) -> float:
    first = mem_field.split('/')[0].strip()
    m = re.match(r'^([0-9.]+)\s*([KMG]i?B|B)$', first, re.IGNORECASE)
    if not m:
        return 0.0
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith('g'):
        return val * 1024.0
    if unit.startswith('m'):
        return val
    if unit.startswith('k'):
        return val / 1024.0
    return val / (1024.0 * 1024.0)


def _parse_pct(s: str) -> float:
    try:
        return float(s.strip().rstrip('%'))
    except ValueError:
        return 0.0


def build_markdown(stats_path: Path, resources_path: Path | None) -> str:
    lines: list[str] = ['# 燕渡非 AI 服務壓測彙總報告', '']

    with stats_path.open(encoding='utf-8') as f:
        rows = list(csv.DictReader(f))

    lines.append('## 1. 介面延遲、吞吐量與錯誤率')
    lines.append('')
    lines.append('| 端點 | 總請求數 | 失敗數 | 錯誤率 | RPS | P50 (ms) | P95 (ms) | P99 (ms) | Max (ms) |')
    lines.append('| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |')

    for r in rows:
        req = int(float(r.get('Request Count', 0) or 0))
        fail = int(float(r.get('Failure Count', 0) or 0))
        err_pct = (fail / req * 100.0) if req else 0.0
        rps = float(r.get('Requests/s', 0) or 0)
        p50 = r.get('50%', '0')
        p95 = r.get('95%', '0')
        p99 = r.get('99%', '0')
        max_ms = r.get('Max Response Time', '0')
        name = f"**{r['Name']}**" if r['Name'] == 'Aggregated' else f"`{r['Name']}`"
        lines.append(
            f'| {name} | {req} | {fail} | {err_pct:.2f}% | {rps:.1f} | {p50} | {p95} | {p99} | {max_ms} |'
        )

    if resources_path and resources_path.is_file():
        per_container: dict[str, dict[str, list[float]]] = defaultdict(lambda: {'cpu': [], 'mem': []})
        pg_active: list[int] = []
        pg_total: list[int] = []
        with resources_path.open(encoding='utf-8') as f:
            for r in csv.DictReader(f):
                c = r['container']
                per_container[c]['cpu'].append(_parse_pct(r['cpu_pct']))
                per_container[c]['mem'].append(_parse_mib(r['mem_usage']))
                try:
                    pg_active.append(int(r.get('pg_active', 0) or 0))
                    pg_total.append(int(r.get('pg_total', 0) or 0))
                except ValueError:
                    pass

        lines.extend(['', '## 2. 伺服器資源佔用峰值', ''])
        lines.append('| 容器 / 進程 | 平均 CPU | 峰值 CPU | 平均記憶體 (MiB) | 峰值記憶體 (MiB) |')
        lines.append('| --- | ---: | ---: | ---: | ---: |')
        for c, data in per_container.items():
            avg_cpu = sum(data['cpu']) / len(data['cpu'])
            max_cpu = max(data['cpu'])
            avg_mem = sum(data['mem']) / len(data['mem'])
            max_mem = max(data['mem'])
            lines.append(f'| `{c}` | {avg_cpu:.1f}% | {max_cpu:.1f}% | {avg_mem:.1f} | {max_mem:.1f} |')

        if any(pg_total):
            lines.extend([
                '',
                f'- **Postgres 活躍連線數峰值**：`{max(pg_active)}`（總連線峰值：`{max(pg_total)}`；SQLAlchemy 預設連線池上限為 `15`）',
            ])

    return '\n'.join(lines) + '\n'


def main():
    p = argparse.ArgumentParser(description='Summarize Locust and resource CSVs into Markdown')
    p.add_argument('--stats', required=True, help='Path to Locust *_stats.csv')
    p.add_argument('--resources', help='Optional path to record_resources.sh CSV')
    p.add_argument('--out', help='Optional output Markdown path (prints to stdout if omitted)')
    args = p.parse_args()

    md = build_markdown(Path(args.stats), Path(args.resources) if args.resources else None)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding='utf-8')
        print(f'Wrote report -> {out}')
    else:
        print(md)


if __name__ == '__main__':
    main()
