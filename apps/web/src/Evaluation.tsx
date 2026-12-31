import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowLeft, FlaskConical, RefreshCw } from "lucide-react";
import { api, dateTime } from "./api";
import {
  downloadText, exportFileStem, runsToCsv, runsToJson, runsToMarkdown,
  scenarioCenter, statusLabel,
} from "./lib/evaluationData";
import type { BatchRow, EvaluationPayload, RunRow } from "./lib/evaluationData";
import "./Evaluation.css";

const orders = ["A01", "A02", "A03", "A04", "A05", "A06", "A07", "A08",
  "A09", "A10", "A11", "A12", "A13", "A14"];
const names = ["混合数量差", "合法复测", "超时已入库", "重复与冲突", "旧版本晚到", "截止后消费",
  "离线分支", "MES 死信", "标准变更", "等量错件", "同码异厂", "越权与指令", "快照过期", "通道不完整"];
const exportNames = { md: "报告 MD", json: "数据 JSON", csv: "记录 CSV" };

function ScenarioMetrics({ metrics, status }: { metrics: RunRow["metrics"]; status: string }) {
  const passed = metrics?.passed ?? 0;
  const failed = metrics?.failed ?? 0;
  if (status === "queued") return <span>未运行</span>;
  if (status === "fixture_error") return <span className="eval-status fixture_error">夹具错误</span>;
  if (status === "running") return <span className="eval-status running">运行中</span>;
  if (metrics?.error) return <span className="eval-status failed">失败</span>;
  return <span className={"eval-status " + (failed ? "failed" : "completed")}>
    {passed} 通过 {failed} 失败</span>;
}

function Trend({ batches }: { batches: BatchRow[] }) {
  const trend = batches.filter((item) => item.summary).slice(0, 10).map((item) => {
    const passed = item.summary?.assertionsPassed ?? 0;
    const failed = item.summary?.assertionsFailed ?? 0;
    return { batchId: item.batchId, passed, failed, total: passed + failed };
  }).filter((item) => item.total > 0).reverse();
  if (!trend.length) return null;
  const maximum = Math.max(...trend.map((item) => item.total), 1);
  return <div className="eval-trend">
    <div className="eval-trend-head">批次概览趋势
      <small>最近 {trend.length} 个批次 · 按断言数量</small></div>
    <div className="eval-trend-bars"
      role="img" aria-label={`最近 ${trend.length} 个批次的断言通过与失败趋势`}>
      {trend.map((item) => (
        <div className="eval-trend-item" key={item.batchId}>
          <div className="eval-trend-track">
            <i style={{ height: `${Math.max(4, Math.round(item.passed / maximum * 70))}px` }}/>
            {item.failed > 0 && <i className="rest"
              style={{ height: `${Math.max(4, Math.round(item.failed / maximum * 70))}px` }}/>}
          </div>
          <small>{item.batchId.slice(0, 8)}</small>
        </div>
      ))}
    </div>
    <div className="eval-trend-legend"><span><i/>通过</span><span><i className="rest"/>失败</span>
      <span>空档表示无断言结果</span></div>
  </div>;
}

export function Evaluation() {
  const [data, setData] = useState<EvaluationPayload | null>(null);
  const [batchId, setBatchId] = useState("");
  const [scenarioId, setScenarioId] = useState("");
  const [expanded, setExpanded] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const load = useCallback(async (wanted?: string) => {
    setLoading(true);
    try {
      const query = wanted ? `?batchId=${encodeURIComponent(wanted)}` : "";
      const value = await api<EvaluationPayload>("/evaluation/runs" + query);
      setData(value);
      setBatchId(value.batchId ?? value.batches[0]?.batchId ?? "");
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    const running = data?.batches.some((item) => item.batchId === batchId
      && item.status === "running") ?? false;
    if (!batchId || !running) return;
    const timer = window.setTimeout(() => { void load(batchId); }, 3000);
    return () => window.clearTimeout(timer);
  }, [batchId, data, load]);
  const batches = data?.batches ?? [];
  const chosenBatch = batches.find((item) => item.batchId === batchId) ?? null;
  const runs = useMemo(() => data?.runs ?? [], [data]);
  const summary = data?.summary ?? chosenBatch?.summary ?? null;
  const runByScenario = useMemo(() => {
    const map = new Map<string, RunRow>();
    for (const run of runs) {
      const known = map.get(run.scenarioId);
      if (!known || (known.status === "completed" && run.status !== "completed")) map.set(run.scenarioId, run);
    }
    return map;
  }, [runs]);
  const grouped = useMemo(() => orders.map((id) => {
    const run = runByScenario.get(id);
    const details = run?.metrics?.details ?? [];
    const failed = details.filter((item) => !item.ok).map((item) => item.id);
    return { id, run, failed, details };
  }), [runByScenario]);
  const centers = useMemo(() => {
    const groups = new Map<string, typeof grouped>();
    for (const item of grouped) {
      const center = scenarioCenter(item.id);
      const list = groups.get(center) ?? [];
      list.push(item);
      groups.set(center, list);
    }
    return [...groups.entries()];
  }, [grouped]);
  const recordRuns = useMemo(() => runs.filter((run) => run.traceId
    || run.status !== "running"), [runs]);
  const recordRun = runs.find((run) => run.runId === expanded) ?? null;
  useEffect(() => {
    if (expanded) document.querySelector(".eval-trace")?.scrollIntoView({block:"nearest"});
  }, [expanded]);
  const exportPayload = { runs, summary, batches, batchId: batchId || null };
  const exportBase = exportFileStem(batchId || null);
  const save = (kind: "md" | "json" | "csv") => {
    if (kind === "md") downloadText(`${exportBase}.md`, runsToMarkdown(exportPayload),
      "text/markdown;charset=utf-8");
    if (kind === "csv") downloadText(`${exportBase}.csv`, runsToCsv(runs), "text/csv;charset=utf-8");
    if (kind === "json") downloadText(`${exportBase}.json`, runsToJson(exportPayload),
      "application/json");
  };
  return <div className="eval-shell">
    <div className="eval-head">
      <h2><FlaskConical size={20}/>故障模拟评测</h2>
      <div className="spacer"/>
      <button className="eval-refresh" onClick={() => void load(batchId || undefined)}
        disabled={loading}><RefreshCw size={15}/>{loading ? "刷新中" : "刷新"}</button>
      <div className="eval-export-group">
        {(["md", "json", "csv"] as const).map((kind) => (
          <button key={kind} className="eval-export" onClick={() => save(kind)}
            disabled={!runs.length}>{exportNames[kind]}</button>
        ))}
      </div>
      <code className="eval-hint">
        ./scripts/eval.ps1 {chosenBatch?.status === "failed" || chosenBatch?.status === "fixture_error"
          ? "-RetryBatch " + batchId : "-Only " + (scenarioId || "A01")}
      </code>
    </div>
    {error && <div className="alert">{error}</div>}
    {summary && <div className="eval-metrics">
      <div><small>场景</small><strong>{summary.scenarios}</strong></div>
      <div><small>断言通过</small><strong>{summary.assertionsPassed}</strong></div>
      <div><small>断言失败</small><strong>{summary.assertionsFailed}</strong></div>
      <div><small>注入异常</small><strong>{summary.fixtureErrors ?? 0}</strong></div>
      <div><small>断言准确率</small><strong>{summary.assertionAccuracy == null
        ? "未评测" : (summary.assertionAccuracy * 100).toFixed(1) + "%"}</strong></div>
      <div><small>场景全过率</small><strong>{summary.scenarioAccuracy == null
        ? "未评测" : (summary.scenarioAccuracy * 100).toFixed(1) + "%"}</strong></div>
    </div>}
    <div className="eval-columns">
      <div className="eval-card">
        <div className="eval-mobile-head"><ArrowLeft size={15}/><small>选择批次</small></div>
        {batches.length
          ? <div className="eval-batches">
              {batches.map((item) => (
                <button key={item.batchId}
                  className={"eval-batch" + (item.batchId === batchId ? " chosen" : "")}
                  onClick={() => { setExpanded(""); void load(item.batchId); }}>
                  <b>{item.dataset}
                    <span className={"eval-status " + item.status}>{statusLabel(item.status)}</span>
                  </b>
                  <small>{item.batchId.slice(0, 8)} · {dateTime(item.startedAt)}</small>
                </button>
              ))}
            </div>
          : <p className="eval-empty">{loading
            ? "正在读取批次…"
            : "还没有批次记录。在项目根目录执行 ./scripts/eval.ps1 开始。"}</p>}
        {chosenBatch && <Trend batches={batches}/>}
      </div>
      <div className="eval-pane">
        <div className="eval-card">
          <div className="eval-scenario-title">14 场景中心
            <small>{runs.length ? `${runs.length} 条运行` : "暂无运行"}</small></div>
          {centers.map(([center, items]) => <section className="eval-center" key={center}>
            <div className="eval-center-title"><b>{center}</b><span>{items.length} 个场景</span></div>
            <div className="eval-center-grid">
              {items.map(({ id, run, failed }) => (
                <button key={id}
                  className={"eval-scenario" + (scenarioId === id ? " chosen" : "")}
                  onClick={() => {
                    setScenarioId(id);
                    setExpanded(run?.runId ?? "");
                  }}>
                  <div className="eval-scenario-top">
                    <b>{id} · {names[orders.indexOf(id)]}</b>
                    <ScenarioMetrics metrics={run?.metrics ?? null} status={run?.status ?? "queued"}/>
                  </div>
                  {failed.length > 0 && <div className="eval-scenario-assertions">
                    {failed.map((assertion) => <span key={assertion} className="failed">{assertion}</span>)}
                  </div>}
                  {run?.metrics?.error && <p className={"eval-scenario-error"
                    + (run.status === "fixture_error" ? " fixture_error" : "")}>
                    {run.metrics.error}</p>}
                </button>
              ))}
            </div>
          </section>)}
          {!grouped.length && <p className="eval-empty">{loading ? "正在读取场景…" : "暂无场景数据。"}</p>}
        </div>
        <div className="eval-card">
          <div className="eval-scenario-title">评测记录
            <small>{recordRuns.length ? `${recordRuns.length} 条` : "暂无记录"}</small></div>
          <div className="eval-records">
            {recordRuns.map((run) => (
              <button key={run.runId}
                className={"eval-record" + (expanded === run.runId ? " chosen" : "")}
                onClick={() => setExpanded(expanded === run.runId ? "" : run.runId)}>
                <b>{run.scenarioId}</b>
                <span className="eval-record-trace">{run.traceId ?? run.runId}</span>
                <ScenarioMetrics metrics={run.metrics} status={run.status}/>
                <span className="eval-record-time">{run.finishedAt
                  ? `${dateTime(run.startedAt)} · ${Math.max(0, new Date(run.finishedAt).getTime()
                    - new Date(run.startedAt).getTime())} 毫秒`
                  : dateTime(run.startedAt)}</span>
              </button>
            ))}
          </div>
          {!recordRuns.length && <p className="eval-empty">{loading
            ? "正在读取记录…" : "当前批次暂无运行记录。"}</p>}
        </div>
      </div>
      {recordRun && <div className="eval-trace">
        <div className="eval-trace-head"><b>{recordRun.scenarioId} · {recordRun.status === "completed" ? "运行详情" : "失败分析"}</b>
          <button className="eval-refresh" onClick={() => setExpanded("")}>收起</button>
          <ScenarioMetrics metrics={recordRun.metrics} status={recordRun.status}/></div>
        <div className="eval-trace-meta">
          <div><small>复现 Trace</small><code>{recordRun.traceId ?? recordRun.runId}</code></div>
          <div><small>运行记录</small><code>{recordRun.runId}</code></div>
          <div><small>随机种子</small><code>{recordRun.seed}</code></div>
          <div><small>开始时间</small><code>{dateTime(recordRun.startedAt)}</code></div>
          {recordRun.finishedAt && <div><small>完成时间</small>
            <code>{dateTime(recordRun.finishedAt)}</code></div>}
        </div>
        <div className="eval-trace-detail">
          {(recordRun.metrics?.details ?? []).map((item, index) => (
            <span key={item.id + index} className={item.ok ? "passed" : "failed"}>
              {item.ok ? "✓" : "✗"} {item.id}</span>
          ))}
        </div>
        {recordRun.metrics?.error && <p className="eval-trace-error">{recordRun.metrics.error}</p>}
      </div>}
    </div>
  </div>;
}
