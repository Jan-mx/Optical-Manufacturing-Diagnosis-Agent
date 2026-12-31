import { expect, it, vi } from "vitest";
import {
  downloadText, exportFileStem, exportableRuns, runsToCsv, runsToJson,
  runsToMarkdown, scenarioCenter, statusLabel,
} from "./evaluationData";
import type { BatchRow, RunRow, Summary } from "./evaluationData";

const metrics = {
  passed: 2, failed: 1,
  details: [{ id: "a01.count", ok: true }, { id: "a01.retest", ok: true }, { id: "a01.mes", ok: false }],
};
const runs: RunRow[] = [
  {
    runId: "11111111-1111-1111-1111-111111111111",
    scenarioId: "A01", seed: 11, startedAt: "2026-01-02T03:04:05.000Z",
    finishedAt: "2026-01-02T03:04:06.500Z", status: "completed", metrics, traceId: "trace-a01",
  },
  {
    runId: "22222222-2222-2222-2222-222222222222",
    scenarioId: "A12", seed: 12, startedAt: "2026-01-02T03:05:00.000Z",
    finishedAt: "2026-01-02T03:05:01.000Z", status: "failed",
    metrics: { error: "诊断进程未返回拒绝审计", details: [{ id: "a12.write", ok: false }] },
    traceId: "trace-a12",
  },
  {
    runId: "33333333-3333-3333-3333-333333333333",
    scenarioId: "A08", seed: 13, startedAt: "2026-01-02T03:06:00.000Z",
    finishedAt: null, status: "running", metrics: null, traceId: "trace-a08",
  },
];
const summary: Summary = {
  scenarios: 3, assertionsPassed: 2, assertionsFailed: 2,
  assertionAccuracy: 0.5, scenarioAccuracy: 1 / 3,
  perScenario: [],
};
const batches: BatchRow[] = [{
  batchId: "aaaa1111-2222-3333-4444-555566667777",
  dataset: "fixture-v0.5", status: "completed", startedAt: "2026-01-02T03:00:00.000Z",
  finishedAt: "2026-01-02T03:07:00.000Z", summary,
}];

it("groups scenario centers without exposing internal codes", () => {
  expect(scenarioCenter("A03")).toBe("数量核对");
  expect(scenarioCenter("A08")).toBe("离线与队列");
  expect(scenarioCenter("A14")).toBe("知识工具");
  expect(scenarioCenter("B01")).toBe("记录与差异");
});

it("maps statuses to Chinese terms", () => {
  expect(statusLabel("fixture_error")).toBe("夹具错误");
  expect(statusLabel("queued")).toBe("待核查");
});

it("includes failed runs in CSV exports", () => {
  expect(exportableRuns(runs).map((run) => run.scenarioId)).toEqual(["A01", "A12"]);
  const csv = runsToCsv(runs);
  expect(csv.startsWith("run_id,scenario_id,seed,status,trace_id")).toBe(true);
  expect(csv).toContain("trace-a01");
  expect(csv).toContain("failed,trace-a12");
  expect(csv).not.toContain("trace-a08");
});

it("keeps failed trace analysis in markdown and JSON", () => {
  const markdown = runsToMarkdown({ runs, summary, batchId: batches[0].batchId });
  expect(markdown).toContain("## 失败分析");
  expect(markdown).toContain("`trace-a12`");
  expect(markdown).toContain("诊断进程未返回拒绝审计");
  expect(markdown).toContain("| A01 | 通过 |");

  const json = JSON.parse(runsToJson({ runs, summary, batches, batchId: batches[0].batchId }));
  expect(json.batchId).toBe(batches[0].batchId);
  expect(json.summary.scenarios).toBe(3);
  expect(json.runs).toHaveLength(3);
});

it("quotes CSV fields containing separators or quotes", () => {
  const quoted = runsToCsv([{
    ...runs[0], traceId: 'trace,"A01"',
  }]);
  expect(quoted).toContain('"trace,""A01"""');
});

it("builds stable file names and downloads text without leaving the link", () => {
  const at = new Date("2026-01-02T03:04:05.000Z");
  const year = at.getFullYear();
  const month = String(at.getMonth() + 1).padStart(2, "0");
  const day = String(at.getDate()).padStart(2, "0");
  const stamp = `${String(at.getHours()).padStart(2, "0")}${String(at.getMinutes()).padStart(2, "0")}`;
  expect(exportFileStem("aaaa1111-2222-3333-4444-555566667777", at))
    .toBe(`评测-aaaa1111-${year}${month}${day}-${stamp}`);
  const created: string[] = [];
  const appended: unknown[] = [];
  const originalCreate = URL.createObjectURL;
  const originalRevoke = URL.revokeObjectURL;
  const link = {
    href: "", download: "", click: () => created.push("clicked"), remove: () => {},
  };
  const fakeDocument = {
    createElement: () => link,
    body: { appendChild: (node: unknown) => appended.push(node) },
  } as unknown as Document;
  URL.createObjectURL = () => "blob:test";
  URL.revokeObjectURL = () => {};
  vi.stubGlobal("document", fakeDocument);
  try {
    downloadText("report.md", "# test", "text/markdown");
    expect(link.href).toBe("blob:test");
    expect(link.download).toBe("report.md");
    expect(created).toEqual(["clicked"]);
    expect(appended).toHaveLength(1);
  } finally {
    URL.createObjectURL = originalCreate;
    URL.revokeObjectURL = originalRevoke;
    vi.unstubAllGlobals();
  }
});
