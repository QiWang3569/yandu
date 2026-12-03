import { useEffect, useState } from "react";
import { api } from "./api";

type Metric = {
  module: string;
  metric: string;
  variant: string;
  numerator: number | null;
  denominator: number | null;
  value: number | null;
  unit: string;
  added?: number;
  removed?: number;
  replaced?: number;
  supplemented?: number;
  matured?: number;
  matured_published?: number;
};

export function AiTelemetryMetrics() {
  const [days, setDays] = useState(30);
  const [start, setStart] = useState("");
  const startMs = Date.parse(start);
  const query = Number.isFinite(startMs)
    ? `start_at=${encodeURIComponent(new Date(startMs).toISOString())}` : `days=${days}`;
  const [metrics, setMetrics] = useState<Metric[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setMetrics(undefined);
    setError("");
    api<{ metrics: Metric[] }>(`/admin/analytics/ai-telemetry?${query}`, "GET", undefined, controller.signal)
      .then(result => { if (!controller.signal.aborted) setMetrics(result.metrics); })
      .catch((e: Error) => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [query]);
  const groups = new Map<string, Metric[]>();
  for (const row of metrics ?? []) {
    if (!groups.has(row.module)) groups.set(row.module, []);
    groups.get(row.module)!.push(row);
  }
  return <section className="ai-telemetry" aria-label="AI 模块遥测">
    <header>
      <h4>AI 模块遥测</h4>
      <label>统计周期 <select value={start ? "" : days} onChange={e => { setStart(""); setDays(Number(e.target.value)); }}>
        {start && <option value="">自定义起点</option>}
        {[7, 30, 90].map(d => <option key={d} value={d}>最近 {d} 天</option>)}
      </select></label>
      <label>实验开始时间 <input type="datetime-local" value={start}
        onChange={e => setStart(e.target.value)} /></label>
    </header>
    {error && <p className="form-error" role="alert">{error}</p>}
    {!metrics && !error && <p role="status">正在读取指标…</p>}
    {Array.from(groups, ([name, rows]) => <details key={name}>
      <summary>{name}</summary>
      <div className="ai-telemetry-scroll">
        <table aria-label={name}><thead><tr>
          {["指标", "版本", "指标值", "分子／计数", "分母／样本"].map(label => <th key={label} scope="col">{label}</th>)}
        </tr></thead><tbody>
          {rows.map((r, index) => <tr key={index}>
            <th scope="row">{r.metric}
              {r.added !== undefined && <small>新增 {r.added} · 删除 {r.removed} · 替换 {r.replaced}</small>}
              {r.supplemented !== undefined && <small>卖家补填空项 {r.supplemented} 次</small>}
              {r.matured !== undefined && <small>已观察满 24 小时 {r.matured} 次，其中按时发布 {r.matured_published} 次</small>}
            </th><td>{r.variant}</td>
            <td>{r.value === null ? "无样本" : `${r.value.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}${r.unit}`}</td>
            <td>{r.numerator ?? "—"}</td><td>{r.denominator ?? "—"}</td>
          </tr>)}
        </tbody></table>
      </div>
    </details>)}
    <a href={`/api/v1/admin/analytics/ai-audit.csv?${query}`}>下载召回与精筛抽查样本（CSV）</a>
  </section>;
}
