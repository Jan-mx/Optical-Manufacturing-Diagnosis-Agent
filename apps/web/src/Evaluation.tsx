import { useEffect, useState } from "react";
import { FlaskConical, RefreshCw } from "lucide-react";
import { api } from "./api";

type RunRow = {
  runId: string; scenarioId: string; seed: number; startedAt: string; finishedAt: string | null;
  status: string; metrics: { passed?: number; failed?: number; details?: { id: string; ok: boolean }[] } | null;
};
type Summary = {
  scenarios: number; assertionsPassed: number; assertionsFailed: number;
  assertionAccuracy: number | null; scenarioAccuracy: number | null;
  perScenario: { id: string; passed: number; failed: number; elapsed: number | null; error?: string }[];
};

export function Evaluation() {
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState("");
  const [expanded, setExpanded] = useState<string>("");

  async function load() {
    try {
      const data = await api<{ runs: RunRow[]; summary: Summary | null }>("/evaluation/runs");
      setRuns(data.runs); setSummary(data.summary); setError("");
    } catch (e) { setError(e instanceof Error ? e.message : "加载失败"); }
  }
  useEffect(() => { void load(); }, []);
  const latest = runs.filter(r => r.status === "completed").slice(0, 12);
  return <div className="eval-shell">
    <div className="eval-head">
      <h2><FlaskConical size={20}/>故障模拟评测</h2>
      <div className="spacer"/>
      <button className="eval-refresh" onClick={() => void load()}><RefreshCw size={15}/>刷新</button>
      <code className="eval-hint">./scripts/eval.ps1</code>
    </div>
    {error && <div className="alert">{error}</div>}
    {summary && <div className="eval-metrics">
      <div><small>场景</small><strong>{summary.scenarios}</strong></div>
      <div><small>断言通过</small><strong>{summary.assertionsPassed}</strong></div>
      <div><small>断言失败</small><strong>{summary.assertionsFailed}</strong></div>
      <div><small>断言准确率</small><strong>{summary.assertionAccuracy == null ? "未评测" : (summary.assertionAccuracy * 100).toFixed(1) + "%"}</strong></div>
      <div><small>场景全过率</small><strong>{summary.scenarioAccuracy == null ? "未评测" : (summary.scenarioAccuracy * 100).toFixed(1) + "%"}</strong></div>
    </div>}
    <div className="eval-list">
      <div className="eval-row eval-header"><span>场景</span><span>通过/失败</span><span>耗时</span><span>详情</span></div>
      {latest.map(r => <div key={r.runId} className="eval-row">
        <span className="eval-id">{r.scenarioId}</span>
        <span className={r.metrics?.failed ? "amber" : "green"}>{r.metrics?.passed ?? 0} / {r.metrics?.failed ?? 0}</span>
        <span>{r.finishedAt ? new Date(r.finishedAt).getTime() - new Date(r.startedAt).getTime() : "—"}ms</span>
        <button onClick={() => setExpanded(expanded === r.runId ? "" : r.runId)}>
          {expanded === r.runId ? "收起" : "展开"}</button>
        {expanded === r.runId && <div className="eval-detail">
          {(r.metrics?.details ?? []).map((d, i) => <div key={i} className={d.ok ? "green" : "red"}>
            {d.ok ? "✓" : "✗"} {d.id}</div>)}
        </div>}
      </div>)}
      {!latest.length && <p className="caption">还没有运行记录。在项目根目录执行 <code>./scripts/eval.ps1</code> 开始。</p>}
    </div>
  </div>;
}
