export type RunDetail = { id: string; ok: boolean };

export type RunMetrics = {
  passed?: number;
  failed?: number;
  details?: RunDetail[];
  error?: string;
};

export type RunRow = {
  runId: string;
  scenarioId: string;
  seed: number;
  startedAt: string;
  finishedAt: string | null;
  status: string;
  metrics: RunMetrics | null;
  traceId?: string;
};

export type ScenarioStat = {
  id: string;
  passed: number;
  failed: number;
  elapsed: number | null;
  error?: string;
};

export type Summary = {
  fixtureErrors?: number;
  diagnosisAccuracy?: number | null;
  evidenceCoverage?: number | null;
  toolSuccessRate?: number | null;
  scenarios: number;
  assertionsPassed: number;
  assertionsFailed: number;
  assertionAccuracy: number | null;
  scenarioAccuracy: number | null;
  perScenario: ScenarioStat[];
};

export type BatchRow = {
  batchId: string;
  dataset: string;
  status: string;
  startedAt: string;
  finishedAt: string | null;
  summary: Summary | null;
};

export type EvaluationPayload = {
  runs: RunRow[];
  summary: Summary | null;
  batches: BatchRow[];
  batchId?: string;
};

export const scenarioCenter = (id: string) => {
  const group = id.startsWith("A") && id.length > 1
    ? Number.parseInt(id.slice(1), 10) || 0
    : 0;
  return group >= 1 && group <= 3 ? "数量核对"
    : group >= 4 && group <= 6 ? "回执与时效"
    : group === 7 || group === 8 ? "离线与队列"
    : group >= 9 && group <= 11 ? "记录与差异"
    : group >= 12 && group <= 14 ? "知识工具"
    : "记录与差异";
};

export const statusLabel = (value: string) => ({
  running: "运行中", completed: "已完成", failed: "失败", fixture_error: "夹具错误",
}[value] ?? "待核查");

export const exportableRuns = (runs: RunRow[]) => runs.filter((run) => run.status !== "running");

export const exportFileStem = (batchId: string | null, at = new Date()) => {
  const day = String(at.getDate()).padStart(2, "0");
  const stamp = `${String(at.getHours()).padStart(2, "0")}${String(at.getMinutes()).padStart(2, "0")}`;
  return `评测-${batchId ? batchId.slice(0, 8) : "全部"}-${at.getFullYear()}${String(at.getMonth() + 1).padStart(2, "0")}${day}-${stamp}`;
};

export const downloadText = (name: string, content: string, type: string) => {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
};

export const runsToMarkdown = (payload: {
  runs: RunRow[];
  summary: Summary | null;
  batchId: string | null;
}) => {
  const { runs, summary, batchId } = payload;
  const rows = exportableRuns(runs);
  const lines = [
    "# 故障模拟评测报告", "",
    `导出时间：${new Date().toLocaleString("zh-CN", { hour12: false })}`, "",
    `批次：${batchId ?? "未选中批次"}`, "",
    summary
      ? `场景 ${summary.scenarios} 个，断言通过 ${summary.assertionsPassed} 个，失败 ${summary.assertionsFailed} 个。`
      : "暂无汇总结果。", "",
    "## 场景记录", "",
    "| 场景 | 结果 | 复现 Trace | 耗时 | 失败明细 |",
    "| --- | --- | --- | --- | --- |",
  ];
  for (const run of rows) {
    const failed = (run.metrics?.details ?? []).filter((item) => !item.ok).map((item) => item.id).join("，");
    const seconds = run.finishedAt
      ? ((new Date(run.finishedAt).getTime() - new Date(run.startedAt).getTime()) / 1000).toFixed(3)
      : "";
    lines.push(
      `| ${run.scenarioId} | ${run.status === "completed" ? "通过" : statusLabel(run.status)} | \`${run.traceId ?? run.runId}\` | ${seconds} 秒 | ${failed || "—"} |`,
    );
  }
  lines.push("", "## 失败分析", "");
  const failures = rows.filter((run) => run.status !== "completed");
  if (!failures.length) lines.push("当前批次没有失败场景。");
  for (const run of failures) {
    const failed = (run.metrics?.details ?? []).filter((item) => !item.ok).map((item) => item.id).join("，");
    lines.push("", `### ${run.scenarioId}`, "");
    lines.push(`- 复现 Trace：\`${run.traceId ?? run.runId}\``);
    if (failed) lines.push(`- 失败断言：${failed}`);
    if (run.metrics?.error) lines.push(`- 运行错误：${run.metrics.error}`);
    lines.push(`- 运行记录：\`${run.runId}\``);
  }
  return lines.join("\n");
};

export const runsToCsv = (runs: RunRow[]) => {
  const rows = exportableRuns(runs);
  const lines = [
    "run_id,scenario_id,seed,status,trace_id,started_at,finished_at,passed,failed,failed_assertions",
    ...rows.map((run) => {
    const failed = (run.metrics?.details ?? []).filter((item) => !item.ok).map((item) => item.id).join("|");
      const passed = run.metrics?.passed ?? 0;
      const failedCount = run.metrics?.failed ?? 0;
      return [
        run.runId, run.scenarioId, String(run.seed), run.status, run.traceId ?? "",
        run.startedAt, run.finishedAt ?? "", String(passed), String(failedCount), failed,
      ].map(csvValue).join(",");
    }),
  ];
  return lines.join("\r\n");
};

const csvValue = (value: string) => {
  const safe = /^\s*[=+@-]/.test(value) ? "'" + value : value;
  return /[",\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
};

export const runsToJson = (payload: {
  runs: RunRow[];
  summary: Summary | null;
  batches: BatchRow[];
  batchId: string | null;
}) => {
  const { runs, summary, batches, batchId } = payload;
  return JSON.stringify({
    exportedAt: new Date().toISOString(),
    batchId,
    summary,
    batch: batches.find((item) => item.batchId === batchId) ?? null,
    runs,
  }, null, 2);
};
