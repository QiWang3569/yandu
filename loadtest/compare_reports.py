"""Generate Before vs After load-test comparison report and standalone SVG charts.

Usage:
  .venv/bin/python loadtest/compare_reports.py
"""

from __future__ import annotations

import csv
import html
import re
from collections import defaultdict
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent / 'results'


def _read_aggregated_stats(stats_csv: Path) -> dict:
    with stats_csv.open(encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    by_name = {r['Name']: r for r in rows}
    agg = by_name['Aggregated']
    req = int(float(agg['Request Count']))
    fail = int(float(agg['Failure Count']))
    return {
        'requests': req,
        'failures': fail,
        'err_pct': (fail / req * 100.0) if req else 0.0,
        'rps': float(agg['Requests/s']),
        'p50': float(agg['50%']),
        'p95': float(agg['95%']),
        'p99': float(agg['99%']),
        'max_ms': float(agg['Max Response Time']),
        'rows': by_name,
    }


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


def _read_resources(res_csv: Path) -> dict:
    per_c: dict[str, dict[str, list[float]]] = defaultdict(lambda: {'cpu': [], 'mem': []})
    pg_active, pg_total = [], []
    with res_csv.open(encoding='utf-8') as f:
        for r in csv.DictReader(f):
            c = r['container']
            per_c[c]['cpu'].append(_parse_pct(r['cpu_pct']))
            per_c[c]['mem'].append(_parse_mib(r['mem_usage']))
            try:
                pg_active.append(int(r.get('pg_active', 0) or 0))
                pg_total.append(int(r.get('pg_total', 0) or 0))
            except ValueError:
                pass
    app = per_c.get('yandu-stress-app', {'cpu': [0.0], 'mem': [0.0]})
    pg = per_c.get('yandu-stress-postgres', {'cpu': [0.0], 'mem': [0.0]})
    return {
        'app_cpu_avg': sum(app['cpu']) / len(app['cpu']),
        'app_cpu_max': max(app['cpu']),
        'app_mem_avg': sum(app['mem']) / len(app['mem']),
        'app_mem_max': max(app['mem']),
        'pg_cpu_max': max(pg['cpu']),
        'pg_active_max': max(pg_active) if pg_active else 0,
        'pg_total_max': max(pg_total) if pg_total else 0,
    }


def _read_history(history_csv: Path) -> list[dict]:
    with history_csv.open(encoding='utf-8') as f:
        rows = [r for r in csv.DictReader(f) if r['Name'] == 'Aggregated']
    t0 = int(rows[0]['Timestamp'])
    out = []
    for r in rows:
        out.append({
            't': int(r['Timestamp']) - t0,
            'users': int(r['User Count'] or 0),
            'reqs': int(r['Total Request Count'] or 0),
            'fails': int(r['Total Failure Count'] or 0),
            'rps': float(r['Requests/s'] or 0.0),
            'fail_s': float(r['Failures/s'] or 0.0),
            'p50': float(r['50%']) if r['50%'] not in ('', 'N/A') else 0.0,
            'p95': float(r['95%']) if r['95%'] not in ('', 'N/A') else 0.0,
        })
    return out


def _stage_breakdown(hist: list[dict]) -> list[dict]:
    windows = [
        ('Stage 1（基線 30 VU）', 0, 60),
        ('Stage 2（中載 80 VU）', 60, 120),
        ('Stage 3（高載 150 VU）', 120, 180),
        ('Stage 4（過載 300 VU）', 180, 240),
        ('Stage 5（降載恢復 30 VU）', 240, 310),
    ]
    stages = []
    for label, lo, hi in windows:
        seg = [p for p in hist if lo <= p['t'] < hi]
        if not seg:
            continue
        reqs = seg[-1]['reqs'] - seg[0]['reqs']
        fails = seg[-1]['fails'] - seg[0]['fails']
        rps_vals = [p['rps'] for p in seg]
        p50_vals = sorted(p['p50'] for p in seg if p['p50'] > 0)
        p95_vals = [p['p95'] for p in seg if p['p95'] > 0]
        stages.append({
            'label': label,
            'reqs': reqs,
            'fails': fails,
            'err_pct': (fails / reqs * 100.0) if reqs else 0.0,
            'rps_avg': sum(rps_vals) / len(rps_vals),
            'rps_max': max(rps_vals),
            'p50_med': p50_vals[len(p50_vals) // 2] if p50_vals else 0.0,
            'p95_max': max(p95_vals) if p95_vals else 0.0,
        })
    return stages


def _count_failures(failures_csv: Path) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    if not failures_csv.is_file():
        return counts
    with failures_csv.open(encoding='utf-8') as f:
        for r in csv.DictReader(f):
            err = r['Error']
            occ = int(r['Occurrences'])
            m = re.search(r'(\b50[023]\b|\b429\b|\b404\b|\b401\b)', err)
            code = m.group(1) if m else 'Other'
            counts[code] += occ
    return counts


def _svg_polyline(points: list[tuple[float, float]], color: str, width: float = 2.5, dash: str = '') -> str:
    pts = ' '.join(f'{x:.1f},{y:.1f}' for x, y in points)
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ''
    return f'<polyline fill="none" stroke="{color}" stroke-width="{width}"{dash_attr} stroke-linejoin="round" stroke-linecap="round" points="{pts}"/>'


def build_svg(before_hist: list[dict], after_hist: list[dict], bar_comp: list[tuple[str, str, float, float]]) -> str:
    w, h = 1100, 840
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="background:#ffffff;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,PingFang SC,Microsoft YaHei,sans-serif;">',
        '<text x="550" y="34" text-anchor="middle" font-size="20" font-weight="700" fill="#1b2a1f">燕渡非 AI 服務壓力測試：優化前後對比（模擬線上 2C4G ECS）</text>',
        '<text x="550" y="56" text-anchor="middle" font-size="13" fill="#5b6b5f">測試負載：30 → 80 → 150 → 300 → 30 VU（降載恢復）｜優化前在第 66 秒死鎖凍結，優化後達 119 RPS 且降載 6 秒內恢復 0 錯誤</text>',
    ]

    # Stage background bands helper
    def draw_time_panel(y0: int, ph: int, title: str, y_label: str, y_max: float, y_ticks: list[tuple[float, str]], val_fn):
        x0, pw = 95, 955
        parts.append(f'<text x="{x0}" y="{y0 - 12}" font-size="15" font-weight="700" fill="#1b2a1f">{html.escape(title)}</text>')
        stage_cols = [
            (0, 60, '#f4f8f5', '30 VU'),
            (60, 120, '#eef5f0', '80 VU'),
            (120, 180, '#fff7ed', '150 VU'),
            (180, 240, '#fef2f2', '300 VU (過載)'),
            (240, 300, '#ecfdf5', '30 VU (恢復)'),
        ]
        for s_t, e_t, bg, lbl in stage_cols:
            sx = x0 + (s_t / 300.0) * pw
            sw = ((e_t - s_t) / 300.0) * pw
            parts.append(f'<rect x="{sx:.1f}" y="{y0}" width="{sw:.1f}" height="{ph}" fill="{bg}"/>')
            parts.append(f'<text x="{sx + sw / 2:.1f}" y="{y0 + 16}" text-anchor="middle" font-size="11" font-weight="600" fill="#4b5563">{lbl}</text>')
        for t_mark in (60, 120, 180, 240):
            lx = x0 + (t_mark / 300.0) * pw
            parts.append(f'<line x1="{lx:.1f}" y1="{y0}" x2="{lx:.1f}" y2="{y0 + ph}" stroke="#d1d5db" stroke-dasharray="3,3"/>')
        for yv, ytxt in y_ticks:
            yy = y0 + ph - (min(yv, y_max) / y_max) * ph
            parts.append(f'<line x1="{x0}" y1="{yy:.1f}" x2="{x0 + pw}" y2="{yy:.1f}" stroke="#e5e7eb" stroke-width="1"/>')
            parts.append(f'<text x="{x0 - 8}" y="{yy + 4:.1f}" text-anchor="end" font-size="11" fill="#6b7280">{ytxt}</text>')
        parts.append(f'<rect x="{x0}" y="{y0}" width="{pw}" height="{ph}" fill="none" stroke="#9ca3af" stroke-width="1"/>')
        parts.append(f'<text x="22" y="{y0 + ph / 2:.1f}" text-anchor="middle" transform="rotate(-90 22 {y0 + ph / 2:.1f})" font-size="12" fill="#374151">{html.escape(y_label)}</text>')

        b_pts = [(x0 + min(p['t'], 300) / 300.0 * pw, y0 + ph - min(val_fn(p), y_max) / y_max * ph) for p in before_hist]
        a_pts = [(x0 + min(p['t'], 300) / 300.0 * pw, y0 + ph - min(val_fn(p), y_max) / y_max * ph) for p in after_hist]
        parts.append(_svg_polyline(b_pts, '#dc2626', 2.4, '6,3'))
        parts.append(_svg_polyline(a_pts, '#059669', 2.8))

        # Legend inside top-right
        lx = x0 + pw - 230
        parts.append(f'<rect x="{lx}" y="{y0 + 24}" width="220" height="44" rx="6" fill="#ffffff" fill-opacity="0.92" stroke="#e5e7eb"/>')
        parts.append(f'<line x1="{lx + 12}" y1="{y0 + 39}" x2="{lx + 38}" y2="{y0 + 39}" stroke="#dc2626" stroke-width="2.5" stroke-dasharray="6,3"/>')
        parts.append(f'<text x="{lx + 46}" y="{y0 + 43}" font-size="11" fill="#374151">優化前 (Before baseline)</text>')
        parts.append(f'<line x1="{lx + 12}" y1="{y0 + 57}" x2="{lx + 38}" y2="{y0 + 57}" stroke="#059669" stroke-width="2.8"/>')
        parts.append(f'<text x="{lx + 46}" y="{y0 + 61}" font-size="11" fill="#374151">優化後 (After optimization)</text>')

        for t_tick in (0, 60, 120, 180, 240, 300):
            tx = x0 + (t_tick / 300.0) * pw
            parts.append(f'<text x="{tx:.1f}" y="{y0 + ph + 16}" text-anchor="middle" font-size="11" fill="#6b7280">{t_tick}s</text>')

    draw_time_panel(
        y0=95,
        ph=180,
        title='1. 五階段混合負載吞吐量曲線（RPS：優化前 80 VU 死鎖歸零 vs 優化後最高 119 RPS 且降載立即恢復）',
        y_label='請求吞吐量 (RPS)',
        y_max=130.0,
        y_ticks=[(0, '0'), (30, '30'), (60, '60'), (90, '90'), (120, '120')],
        val_fn=lambda p: p['rps'],
    )

    # Panel 2: P95 latency (capped at 10s visual ceiling with annotation for 121s Before explosion)
    draw_time_panel(
        y0=325,
        ph=175,
        title='2. 五階段累計 P95 延遲曲線（毫秒；上限截斷於 10,000 ms，優化前過載期實際飆升至 121,000 ms）',
        y_label='P95 延遲 (ms)',
        y_max=10000.0,
        y_ticks=[(0, '0'), (2000, '2,000'), (4000, '4,000'), (6000, '6,000'), (8000, '8,000'), (10000, '10,000+')],
        val_fn=lambda p: p['p95'],
    )
    # Deadlock-freeze callout in Stages 2-3 open whitespace + non-overlapping peak label
    parts.append('<line x1="515" y1="426" x2="515" y2="491" stroke="#dc2626" stroke-width="1" stroke-dasharray="3,2"/>')
    parts.append('<rect x="345" y="382" width="340" height="44" rx="6" fill="#fef2f2" fill-opacity="0.94" stroke="#fca5a5"/>')
    parts.append('<text x="357" y="400" font-size="11" font-weight="700" fill="#b91c1c">優化前 66s–215s 死鎖停擺（0 RPS）</text>')
    parts.append('<text x="357" y="416" font-size="10.5" fill="#7f1d1d">累計 P95 凍結於舊值，非延遲更低；超時後飆至 121,000 ms</text>')
    parts.append('<text x="1040" y="412" text-anchor="end" font-size="11" font-weight="700" fill="#dc2626">優化前實測峰值：121,000 ms (死鎖)</text>')

    # Panel 3: Bar chart comparing single-scenario P95 latency
    by0, bh, x0, pw = 565, 200, 95, 955
    parts.append(f'<text x="{x0}" y="{by0 - 14}" font-size="15" font-weight="700" fill="#1b2a1f">3. 單場景 P95 延遲優化對比（ms，越低越好；S2 優化前死鎖 30,088 ms 截斷顯示）</text>')
    cap = 4000.0
    for yv, ytxt in [(0, '0'), (1000, '1,000'), (2000, '2,000'), (3000, '3,000'), (4000, '4,000+')]:
        yy = by0 + bh - (yv / cap) * bh
        parts.append(f'<line x1="{x0}" y1="{yy:.1f}" x2="{x0 + pw}" y2="{yy:.1f}" stroke="#e5e7eb" stroke-width="1"/>')
        parts.append(f'<text x="{x0 - 8}" y="{yy + 4:.1f}" text-anchor="end" font-size="11" fill="#6b7280">{ytxt}</text>')
    parts.append(f'<rect x="{x0}" y="{by0}" width="{pw}" height="{bh}" fill="none" stroke="#9ca3af" stroke-width="1"/>')

    # Legend inside Panel 3 top-right for slide cropping
    parts.append('<rect x="820" y="577" width="220" height="44" rx="6" fill="#ffffff" fill-opacity="0.92" stroke="#e5e7eb"/>')
    parts.append('<rect x="832" y="586" width="16" height="10" rx="2" fill="#f87171"/>')
    parts.append('<text x="856" y="595" font-size="11" fill="#374151">優化前 (Before baseline)</text>')
    parts.append('<rect x="832" y="604" width="16" height="10" rx="2" fill="#34d399"/>')
    parts.append('<text x="856" y="613" font-size="11" fill="#374151">優化後 (After optimization)</text>')

    group_w = pw / len(bar_comp)
    bar_w = 54
    for i, (label, sublabel, b_p95, a_p95) in enumerate(bar_comp):
        cx = x0 + (i + 0.5) * group_w
        b_h = min(b_p95, cap) / cap * bh
        a_h = min(a_p95, cap) / cap * bh
        bx = cx - bar_w - 6
        ax = cx + 6
        parts.append(f'<rect x="{bx:.1f}" y="{by0 + bh - b_h:.1f}" width="{bar_w}" height="{b_h:.1f}" rx="3" fill="#f87171"/>')
        parts.append(f'<text x="{bx + bar_w / 2:.1f}" y="{by0 + bh - b_h - 6:.1f}" text-anchor="middle" font-size="11" font-weight="600" fill="#b91c1c">{b_p95:.0f}ms</text>')
        parts.append(f'<rect x="{ax:.1f}" y="{by0 + bh - a_h:.1f}" width="{bar_w}" height="{a_h:.1f}" rx="3" fill="#34d399"/>')
        parts.append(f'<text x="{ax + bar_w / 2:.1f}" y="{by0 + bh - a_h - 6:.1f}" text-anchor="middle" font-size="11" font-weight="600" fill="#047857">{a_p95:.0f}ms</text>')
        parts.append(f'<text x="{cx:.1f}" y="{by0 + bh + 18}" text-anchor="middle" font-size="12" font-weight="600" fill="#1f2937">{html.escape(label)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{by0 + bh + 34}" text-anchor="middle" font-size="10.5" fill="#6b7280">{html.escape(sublabel)}</text>')

    parts.append('</svg>')
    return '\n'.join(parts)


def main():
    scenarios = [
        ('S1 自動刷新 (150 VU)', 's1', 'after_s1'),
        ('S2 逛街搜尋 (150 VU)', 's2', 'after_s2'),
        ('S3 登入干擾聊天 (40 VU)', 's3', 'after_s3'),
        ('S4 併發搶單 (50 VU)', 's4', 'after_s4'),
        ('S5 大圖上傳 (15 VU)', 's5', 'after_s5'),
    ]

    s_comp = []
    s_res_comp = []
    for label, b_name, a_name in scenarios:
        b_st = _read_aggregated_stats(RESULTS_DIR / f'{b_name}_stats.csv')
        a_st = _read_aggregated_stats(RESULTS_DIR / f'{a_name}_stats.csv')
        b_res = _read_resources(RESULTS_DIR / f'{b_name}_resources.csv')
        a_res = _read_resources(RESULTS_DIR / f'{a_name}_resources.csv')
        s_comp.append((label, b_st, a_st))
        s_res_comp.append((label, b_res, a_res))

    b_mix = _read_aggregated_stats(RESULTS_DIR / 'before_mixed_stats.csv')
    a_mix = _read_aggregated_stats(RESULTS_DIR / 'after_mixed_stats.csv')
    b_mix_res = _read_resources(RESULTS_DIR / 'before_mixed_resources.csv')
    a_mix_res = _read_resources(RESULTS_DIR / 'after_mixed_resources.csv')
    b_hist = _read_history(RESULTS_DIR / 'before_mixed_stats_history.csv')
    a_hist = _read_history(RESULTS_DIR / 'after_mixed_stats_history.csv')
    b_stages = _stage_breakdown(b_hist)
    a_stages = _stage_breakdown(a_hist)
    b_fails = _count_failures(RESULTS_DIR / 'before_mixed_failures.csv')
    a_fails = _count_failures(RESULTS_DIR / 'after_mixed_failures.csv')

    b_conv_p95 = float(s_comp[0][1]['rows']['GET /api/v1/conversations']['95%'])
    a_conv_p95 = float(s_comp[0][2]['rows']['GET /api/v1/conversations']['95%'])
    b_noti_p95 = float(s_comp[0][1]['rows']['GET /api/v1/notifications/?unread_only=true']['95%'])
    a_noti_p95 = float(s_comp[0][2]['rows']['GET /api/v1/notifications/?unread_only=true']['95%'])
    b_chat_p50 = float(s_comp[2][1]['rows']['POST /api/v1/conversations/:id/messages']['50%'])
    a_chat_p50 = float(s_comp[2][2]['rows']['POST /api/v1/conversations/:id/messages']['50%'])
    b_chat_p95 = float(s_comp[2][1]['rows']['POST /api/v1/conversations/:id/messages']['95%'])
    a_chat_p95 = float(s_comp[2][2]['rows']['POST /api/v1/conversations/:id/messages']['95%'])

    bar_comp = [
        ('S1 自動刷新 (150 VU)', 'Aggregated P95', s_comp[0][1]['p95'], s_comp[0][2]['p95']),
        ('S2 逛街搜尋 (150 VU)', 'Aggregated P95', s_comp[1][1]['p95'], s_comp[1][2]['p95']),
        ('S3 聊天寫入 (40 VU)', '登入混壓下受鎖主接口', b_chat_p95, a_chat_p95),
        ('S4 併發搶單 (50 VU)', '零超賣：1勝49拒', s_comp[3][1]['p95'], s_comp[3][2]['p95']),
        ('S5 大圖上傳 (15 VU)', '3MB JPEG 壓縮', s_comp[4][1]['p95'], s_comp[4][2]['p95']),
    ]

    # Write SVG
    svg_text = build_svg(b_hist, a_hist, bar_comp)
    svg_path = RESULTS_DIR / 'before_after_charts.svg'
    svg_path.write_text(svg_text, encoding='utf-8')

    lines = [
        '# 燕渡非大模型核心模組壓力測試與性能優化報告',
        '',
        '![優化前後對比圖](./before_after_charts.svg)',
        '',
        '---',
        '',
        '## 一、核心模組選型、預期負載設計與壓測工具調研',
        '',
        '### 1.1 非大模型核心鏈路選型（5 個獨立鏈路 + 1 套全業務混合模型）',
        '壓測目標聚焦於**不含 LLM / 視覺大模型調用**的高頻核心交易與社交通路（全部運行於 `AI_MODE=local`、`VISION_ENABLED=false`、`CHAT_EMAIL_ENABLED=false` 隔離模式）：',
        '',
        '| 編號 | 核心功能模組 | 涵蓋 API 鏈路 | 校園預期負載目標（SLA） |',
        '| --- | --- | --- | --- |',
        '| **S1** | **高在線自動刷新**（站內信＋通知＋公告） | `GET /conversations`、`GET /notifications/?unread_only=true`、`GET /announcements/unread`、`GET /conversations/:id/messages` | 150 在線掛機：P95 < 500 ms，5xx = 0% |',
        '| **S2** | **商品瀏覽、本地搜尋與相似推薦** | `GET /items/`、`GET /items/?q=...`、`GET /items/:id`、`GET /items/:id/similar`（含未登入真實瀏覽器 UA 觸發訪客埋點） | 150 並發逛街：P95 < 300 ms，5xx = 0% |',
        '| **S3** | **密碼登入尖峰 × 即時聊天寫入** | `POST /auth/password/login`（`scrypt`）混壓 `POST /conversations/:id/messages` 與無鎖對照 `POST /items/:id/favorite` | 40 並發：聊天寫入不受登入鎖影響，P95 < 500 ms |',
        '| **S4** | **熱門商品併發搶單交易狀態機** | `POST /conversations/:id/deal`（`action=reserve`，50 買家搶 1 件熱門商品） | 零超賣：`200 = 1`、`409 = 49`、`500 = 0` |',
        '| **S5** | **圖片上傳與壓縮管線** | `POST /uploads`（3.05 MB 高解析 JPEG，Pillow 解碼縮圖重壓） | 15 並發：P95 < 1,000 ms，無 OOM 重啟 |',
        '| **Mixed** | **全業務混合負載＋過載恢復模型** | 45% 自動刷新 + 35% 逛街搜尋 + 10% 聊天收藏 + 5% 登入 + 5% 上傳 + 管理員每 30s 刷 `business-overview` + Prometheus 每 5s 抓 `/metrics` | 80–150 VU 穩態不死鎖；300 VU 過載後降回 30 VU 能在數秒內自癒 |',
        '',
        '### 1.2 壓測工具調研與選型',
        '',
        '| 工具 | 腳本語言 | 核心優勢 | 侷限性 | 本專案選型結論 |',
        '| --- | --- | --- | --- | --- |',
        '| **Locust 2.48.0** | Python | 與現有 `.venv`（Python 3.12）零摩擦整合；用 Python 寫多帳號 Cookie 池、搶單狀態校驗、`multipart` 傳圖與 `LoadTestShape` 5 階段升降壓極乾淨；自帶 HTML 圖表＋逐秒 CSV | 單機發壓上限低於 Go 工具（但壓測目標為 2C4G 伺服器，≤300 VU 遠未觸及發壓端瓶頸） | **採用**（主壓測引擎） |',
        '| **k6** | JavaScript (Go 引擎) | 單機極低開銷可打數千 VU；內建門檻斷言 | 需額外安裝二進位；預設無開箱即用多圖表 HTML 報告；複雜業務狀態夾具維護成本較高 | 備選（高於 1000 VU 時使用） |',
        '| **Apache JMeter** | Java GUI / XML | 生態成熟、插件多 | JVM 記憶體開銷大、XML 配置難做 Git 版本管理與程式碼審閱 | 不採用 |',
        '',
        '---',
        '',
        '## 二、壓測環境配置與多維度監控觀測',
        '',
        '透過 SSH 實查正式機阿里雲 `ecs.e-c1m2.large`（2 vCPU / 3.5 GiB 可用 RAM）後，使用隔離的 [compose.stress.yaml](../compose.stress.yaml) 嚴格鎖死容器資源上限（扣掉 Grafana 後的真實空間），並以 [seed_loadtest.py](../seed_loadtest.py) 預先灌入成長規模資料（**302 用戶、3,001 件商品、1,849 個會話、12,050 則訊息、3,000 筆未讀通知、50,000 筆 `visitor_events`、20,000 筆 `page_dwell_logs`**）：',
        '- **容器資源配額**：`yandu-stress-app`（`1.0 CPU / 1024 MiB`）、`yandu-stress-postgres`（`0.75 CPU / 768 MiB`）、`yandu-stress-caddy`（`0.25 CPU / 256 MiB`）、`yandu-stress-prometheus`（`0.25 CPU / 256 MiB`，每 5 秒抓 `/metrics`）。',
        '- **四維同步觀測**：Locust 逐秒收集客戶端 **RPS、P50/P95/P99/Max 延遲、HTTP 狀態碼錯誤率**；[record_resources.sh](../record_resources.sh) 每 2 秒採樣 4 容器 **CPU%、RAM、Block/Net I/O** 與 `pg_stat_activity` **活躍／總連線數**。',
        '',
        '---',
        '',
        '## 三、系統瓶頸深度剖析與「過載降級與恢復」表現',
        '',
        '### 3.1 壓測定位出的五大系統瓶頸（含二次複測發現）',
        '1. **【Sev-0 致命死鎖】`visitor_tracking_middleware` 在 Async Event Loop 同步搶 DB 連線**：15 條 SQLAlchemy 預設連線滿載後，未登入瀏覽請求在 `async def` middleware 中直接同步開啟新 Session 搶第 16 條連線，把主 event loop 阻塞 30 秒，導致 worker 執行緒無法透過 event loop 結束並歸還連線，形成「執行緒等 event loop ↔ event loop 等連線池」的互鎖（S2 單測整分鐘僅完成 **1 筆 / 30,088 ms**）。',
        '2. **【Sev-1 鎖爭用＋反代 IP 誤殺】`password_login` 抱著 `mutation_lock` 跑 `scrypt` 且共用反代 IP**：`scrypt(N=32768)` 耗時 ~50–150ms CPU 與 ~32MB RAM，原實作在全站唯一 `mutation_lock` 內運算，使無鎖 `favorite` 僅 **11 ms** 時聊天發訊息被拖慢 **272 倍**至 **3,000 ms**；且 `request.client.host` 在 Caddy 後為同一內網 IP，觸發 **7 次 429 誤殺**。此外二次驗證時發現：單純移出鎖後若 20 條執行緒同時跑無鎖 `scrypt` 且佔著 `Depends(get_db)` 連線，記憶體會衝上 **715.8 MiB** 並造成 CPU 飢餓，因此必須將 DB Session 釋放於 `scrypt` 之前並以 `BoundedSemaphore(2)` 限流。',
        '3. **【Sev-2 N+1 查詢吃滿單核】高在線輪詢與列表序列化**：`GET /conversations` 對每筆會話打 7–8 條 SQL、`GET /notifications/` 逐筆查 `Item`/`Intent` 與 `item_out()`，150 人掛機不操作即把單核 `app` CPU 撐到 **102.6%**。',
        '4. **【Sev-3 連線池釘死＋資源上限】**：上傳與登入在等待信號量或算 KDF 時持續佔用 `Depends(get_db)` 連線，在 300 VU 堆疊後耗盡連線池（`41 / 40`）並擠爆預設 40 條 AnyIO 執行緒池；併發傳大圖亦使 `app` RAM 暴衝至 **330.4 MiB**。',
        '',
        '### 3.2 五階段「過載降級與恢復」表現對比（30 → 80 → 150 → 300 → 30 VU）',
        '',
        '| 階段（各 60s） | 優化前完成請求 | 優化前失敗 (500) | 優化前平均 RPS | 優化後完成請求 | 優化後失敗 (503/502) | 優化後平均 RPS | 階段狀態對比 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |',
    ]

    for bs, as_ in zip(b_stages, a_stages):
        note = ''
        if 'Stage 1' in bs['label']:
            note = '兩者皆健康，優化後 P50 更低'
        elif 'Stage 2' in bs['label']:
            note = '優化前第 66s 觸發死鎖凍結；優化後 **0 失敗、33.5 RPS**'
        elif 'Stage 3' in bs['label']:
            note = '優化前徹底卡死；優化後撐住 **52.0 RPS（峰 64.6）**'
        elif 'Stage 4' in bs['label']:
            note = '優化前噴 500；優化後啟動 **`503` 過載降級**，實效吞吐仍達 **~67 RPS**'
        elif 'Stage 5' in bs['label']:
            note = '優化前 **60s 內無法恢復（0 RPS、81% 500）**；優化後 **6 秒內錯誤歸零並穩態 13.8 RPS**'
        lines.append(
            f"| {bs['label']} | {bs['reqs']} | {bs['fails']} | {bs['rps_avg']:.1f} | "
            f"**{as_['reqs']}** | {as_['fails']} | **{as_['rps_avg']:.1f}**（峰 {as_['rps_max']:.1f}） | {note} |"
        )

    lines.extend([
        '',
        '- **過載降級機制表現**：優化後於 300 VU 極限過載下（超過 1.0 CPU 物理上限），透過 Uvicorn `--limit-concurrency 120`、`kdf_semaphore`、`upload_semaphore`（超時 3 秒快速拒載回 `503`）與 `VisitorEventWriter` 有界佇列丟棄保護，整場 14,047 筆請求中 **`500 Internal Server Error` 從 70 筆降至 0 筆**（`before` 錯誤分佈：`500`×70；`after`：`503`×2,380 過載拒載 + `502`×1、**`500`×0**）。',
        '- **降載恢復表現（Stage 5：240s–300s）**：',
        '  - **優化前**：在第 66 秒死鎖後積壓大量等待 30 秒連線超時的請求，即便 240s 後負載降回 30 VU，整個恢復期（60s）僅吐出 27 筆請求且 **22 筆仍為 `500`（81.5% 失敗）、RPS = 0.0、P95 高達 121,000 ms**，完全無法自行恢復。',
        '  - **優化後**：負載於 252s 降至 30 VU 後，**僅耗時 6 秒（258s 起）失敗率即完全歸零（`0.0 fail/s`）**，258s–300s 持續以 **~13.8 RPS、0 錯誤** 穩定服務。',
        '',
        '---',
        '',
        '## 四、優化與擴展實踐及前後量化對比',
        '',
        '### 4.1 落地實施的 5 項優化與擴展措施（見 [main.py](../../backend/app/main.py) 與 [Dockerfile](../../Dockerfile)）',
        '1. **非同步寫入與過載降級（`VisitorEventWriter`）**：將訪客事件改為有界背景佇列（`maxsize=2048`）＋記憶體內 1 小時 `BROWSE` 去重快取，背景執行緒批次寫入 DB；佇列滿時直接丟棄非關鍵埋點並上報 `yandu_visitor_events_dropped_total`，徹底解除 Event Loop 阻塞。',
        '2. **鎖解耦、短時連線與真實 IP 識別**：重構 `password_login` 在釋放 DB 連線且不持 `mutation_lock` 的狀態下執行 `verify_password`，並以 `kdf_semaphore = BoundedSemaphore(2)` 限制並發 KDF 防 CPU／RAM 飢餓；新增 `client_ip()` 僅信任 RFC1918／迴環反代傳來的 `X-Forwarded-For`；`save_image`／`upload` 同樣在 Pillow 處理期間不持有 DB 連線並以 `upload_semaphore = BoundedSemaphore(4)` 限制記憶體尖峰。',
        '3. **核心列表批次查詢去 N+1**：實作 `conversations_out_batch()`（以視窗函數 `ROW_NUMBER()` 與 `IN` 批次查完會話、商品、對象、拉黑、未讀數與附件，將 `7–8N` 次 SQL 降至常數 **6 次**）、`items_out_batch()` 及 `notifications()`／`messages()` 批次附件載入。',
        '4. **短時指標快取**：為 `ActiveUsersCollector`（10 秒 TTL）與 `admin_business_overview`（15 秒 TTL）加上執行緒安全快取（SQLite 測試環境自動設 0 秒保持即時），保護資料庫免於高頻監控掃全表拖垮。',
        '5. **資源與並發擴展**：PostgreSQL 連線池自預設 `5+10=15` 擴容至 **`pool_size=20, max_overflow=20`（40 連線）**；AnyIO 執行緒池自 40 調升至 **80**；Uvicorn 增設 **`--limit-concurrency 120`** 防止過載尾延遲無限堆積。',
        '',
        '### 4.2 單場景與全業務總體前後對比表',
        '',
        '| 壓測場景 | 指標 | 優化前 (Before) | 優化後 (After) | 改善幅度 |',
        '| --- | --- | ---: | ---: | --- |',
        f"| **S1 自動刷新** (150 VU) | `GET /conversations` P95 | {b_conv_p95:.0f} ms | **{a_conv_p95:.0f} ms** | **{(a_conv_p95 - b_conv_p95) / b_conv_p95 * 100:.1f}%** |",
        f"| **S1 自動刷新** (150 VU) | `GET /notifications/` P95 | {b_noti_p95:.0f} ms | **{a_noti_p95:.0f} ms** | **{(a_noti_p95 - b_noti_p95) / b_noti_p95 * 100:.1f}%** |",
        f"| **S1 自動刷新** (150 VU) | `app` 平均 / 峰值 CPU | {s_res_comp[0][1]['app_cpu_avg']:.1f}% / {s_res_comp[0][1]['app_cpu_max']:.1f}% | **{s_res_comp[0][2]['app_cpu_avg']:.1f}% / {s_res_comp[0][2]['app_cpu_max']:.1f}%** | CPU 降近 2/3 |",
        f"| **S2 逛街搜尋** (150 VU) | 吞吐量 (RPS) / 完成數 | {s_comp[1][1]['rps']:.2f} RPS（{s_comp[1][1]['requests']} 筆） | **{s_comp[1][2]['rps']:.1f} RPS（{s_comp[1][2]['requests']} 筆）** | **解除死鎖，吞吐 >2,800x** |",
        f"| **S2 逛街搜尋** (150 VU) | 整體 P95 延遲 | {s_comp[1][1]['p95']:.0f} ms | **{s_comp[1][2]['p95']:.0f} ms** | **{(s_comp[1][2]['p95'] - s_comp[1][1]['p95']) / s_comp[1][1]['p95'] * 100:.1f}%** |",
        f"| **S3 登入干擾聊天** (40 VU) | 聊天發訊息 P50 / P95 | {b_chat_p50:.0f} ms / {b_chat_p95:.0f} ms | **{a_chat_p50:.0f} ms / {a_chat_p95:.0f} ms** | **P50 快 {b_chat_p50 / a_chat_p50:.0f}x（{(a_chat_p50 - b_chat_p50) / b_chat_p50 * 100:.1f}%）** |",
        f"| **S3 登入干擾聊天** (40 VU) | 反代同 IP 429 誤殺 | 7 次 429 | **0 次 429** | 誤殺完全消除 |",
        f"| **S4 搶單正確性** (50 VU) | 零超賣與 500 數 | 200=1, 409=49, 500=0 | **200=1, 409=49, 500=0** | 保持 100% 交易一致性 |",
        f"| **S5 大圖上傳** (15 VU) | P95 延遲 / 記憶體峰值 | {s_comp[4][1]['p95']:.0f} ms / {s_res_comp[4][1]['app_mem_max']:.1f} MiB | **{s_comp[4][2]['p95']:.0f} ms / {s_res_comp[4][2]['app_mem_max']:.1f} MiB** | 延遲 **{(s_comp[4][2]['p95'] - s_comp[4][1]['p95']) / s_comp[4][1]['p95'] * 100:.1f}%**、記憶體 **{(s_res_comp[4][2]['app_mem_max'] - s_res_comp[4][1]['app_mem_max']) / s_res_comp[4][1]['app_mem_max'] * 100:.1f}%** |",
        f"| **Mixed 5 階段全程** | 總完成請求數 / 平均 RPS | {b_mix['requests']} 筆 / {b_mix['rps']:.2f} RPS | **{a_mix['requests']} 筆 / {a_mix['rps']:.1f} RPS** | **總吞吐提升 {a_mix['requests'] / b_mix['requests']:.1f} 倍** |",
        f"| **Mixed 5 階段全程** | 整體 P95 / Max 延遲 | {b_mix['p95']:.0f} ms / {b_mix['max_ms']:.0f} ms | **{a_mix['p95']:.0f} ms / {a_mix['max_ms']:.0f} ms** | P95 **{(a_mix['p95'] - b_mix['p95']) / b_mix['p95'] * 100:.1f}%**、Max **{(a_mix['max_ms'] - b_mix['max_ms']) / b_mix['max_ms'] * 100:.1f}%** |",
        f"| **Mixed 5 階段全程** | `500` 內部錯誤數 | {b_fails.get('500', 0)} 筆 | **{a_fails.get('500', 0)} 筆** | **DB 連線池超時歸零** |",
        '',
        '---',
        '',
        '### 附：原始圖表與報告索引',
        '- 優化前 5 階段混合壓測圖表：[before_mixed.html](./before_mixed.html)',
        '- 優化後 5 階段混合壓測圖表：[after_mixed.html](./after_mixed.html)',
        '- 單場景 HTML 圖表：優化前 [s1.html](./s1.html) / [s2.html](./s2.html) / [s3.html](./s3.html) / [s4.html](./s4.html) / [s5.html](./s5.html) ；優化後 [after_s1.html](./after_s1.html) / [after_s2.html](./after_s2.html) / [after_s3.html](./after_s3.html) / [after_s4.html](./after_s4.html) / [after_s5.html](./after_s5.html)',
    ])

    report_path = RESULTS_DIR / 'OPTIMIZATION_COMPARISON_REPORT.md'
    report_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'Generated {report_path} and {svg_path}')


if __name__ == '__main__':
    main()
