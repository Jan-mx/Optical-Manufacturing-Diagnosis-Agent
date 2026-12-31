export type Me = { username: string; role: string; factoryId: string; lineId: string; deviceIds: string[] };
export async function request<T>(path: string, body?: unknown, method?: string): Promise<T> {
  const route = path.startsWith("/mgmt/") ? path : "/management" + path;
  const response = await fetch("/api/v1" + route, {
    method: method ?? (body === undefined ? "GET" : "POST"), credentials: "same-origin", cache: "no-store",
    headers: { "Content-Type": "application/json", "X-OMDA-Client": "workbench" },
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && typeof window !== "undefined") window.dispatchEvent(new Event("mgmt-expired"));
    throw Object.assign(new Error(data.detail || "服务暂不可用"), {status:response.status});
  }
  return data as T;
}
