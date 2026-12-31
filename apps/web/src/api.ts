export type Source = "demo" | "stale" | "live";
export type Scope = { source: Source; workOrderId: string };
export type Task = Scope & {
  id: string; question: string; status: "running" | "failed" | "completed"; createdAt: string;
};
export type Step = { seq: number; label: string; type: string; tool?: string; elapsedMs?: number };
export type RecordItem = { eventId: string; productSN: string; testTime: string; testResult: string };
export type Finding = {
  eventId: string; productSN: string; kind: string; summary: string;
  level: string; nextStep: string; actualEventId?: string;
};
export type Report = {
  asOf: string; summary: string; findings: Finding[]; records: RecordItem[];
  totals: { tests: number; keys: number; retests: number; matched: number | null; mesEffective: number | null };
  warnings: string[]; mode: string; commentary?: string; elapsedMs: number; calls: number;
  received: number | null; quality: number | null;
  knowledge?: { status: string | null; message: string | null; indexVersion: string | null;
    channels: string[] | null; hits: { chunk_id: string; doc_id: string; title: string; heading: string;
    path: string; source: string; line_start: number; line_end: number; category: string }[] };
};
export type EventDetail = {
  eventId: string; asOf: string; stationAt: string | null; queueFresh: boolean;
  test?: RecordItem & { processCode: string; deviceId: string; ruleVersion: string;
    readings: string[]; previousEventId: string | null; baseVersion: number };
  queue?: { state: string; attempts: number; timedOut: boolean };
  mes?: { status: string; serverVersion: number | null; productSN: string };
  mesAvailable: boolean; quality: boolean | null; received: boolean | null;
};

export const endpoint = "/api/v1";
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(endpoint + path, {
    cache: "no-store",
    ...(body ? {
      method: "POST", headers: { "Content-Type": "application/json", "X-OMDA-Client": "workbench" },
      body: JSON.stringify(body),
    } : {}),
  });
  if (!response.ok) {
    const info = await response.json().catch(() => ({}));
    throw new Error(typeof info.detail === "string" ? info.detail : "服务暂不可用，请检查本地容器。");
  }
  return response.json();
}

export const dateTime = (s: string) => new Date(s).toLocaleString("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  second: "2-digit", hour12: false,
});
export const labels: Record<string, string> = {
  PASS: "合格", FAIL: "不合格", PENDING: "待确认",
  pending: "待上传", unknown: "原因未知", timeout_committed: "回执异常", extra: "MES 多出",
  mes_dead_letter: "MES 消费拒绝", late_arrival: "截止后入库", standard_changed: "标准变更待复核",
  mismatch: "版本错配", disputed: "版本争议", missing_parent: "缺少前序", retest: "复测",
  id_conflict: "内容冲突", review: "待复核", effective: "已生效", history: "历史版本",
};
