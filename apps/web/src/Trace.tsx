import { useEffect, useState } from "react";
import { ClipboardList, RefreshCw, X } from "lucide-react";
import { api, dateTime, labels } from "./api";

type TraceOrder = {
  workOrderId: string; factoryId: string; lineId: string; stationId: string;
  firstTestAt: string; lastTestAt: string; eventCount: number; productCount: number;
  effectiveCount: number; disputedCount: number;
};
type TraceProduct = {
  productSN: string; firstEventId: string; latestEventId: string;
  attempts: number; firstResult: string; latestResult: string; status: string;
};
type Reading = { channel: number; value: number | string };
type OrderDetail = TraceOrder & {
  products: TraceProduct[];
  pendingReview: { productSN: string; eventId: string; kind: string }[];
};
type HistoryRow = {
  eventId: string; testTime: string; result: string; attemptNo: number;
  previousEventId: string | null; baseVersion: number; serverVersion: number | null;
  deviceId: string; mesStatus: string; qmsRecorded: boolean; ruleVersion: string;
  readings: Reading[];
};

const errorText = (cause: unknown) => cause instanceof Error ? cause.message : "服务暂不可用";
const statusTone = (value: string) => {
  if (value === "effective" || value === "pass" || value === "PASS") return " good";
  if (value === "unknown" || value === "mismatch" || value === "missing_parent") return " bad";
  return " warn";
};
const statusText = (value: string) => labels[value] ?? "待确认";
const reviewKind = (value: string) => labels[value] ?? "待复核";
const ORDER_PAGE_SIZE = 20;
const PRODUCT_PAGE_SIZE = 12;
const toNumber = (value: number | string) => {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  const parsed = Number(value.trim());
  return Number.isFinite(parsed) ? parsed : null;
};

function Pager({ page, hasPrev, hasNext, onChange }: {
  page: number; hasPrev: boolean; hasNext: boolean; onChange: (page: number) => void;
}) {
  return <div className="trace-pager">
    <button onClick={() => onChange(page - 1)} disabled={!hasPrev}>上一页</button>
    <span>第 {page + 1} 页</span>
    <button onClick={() => onChange(page + 1)} disabled={!hasNext}>下一页</button>
  </div>;
}

function Readings({ history }: { history: HistoryRow }) {
  const readings = [...history.readings].sort((a, b) => a.channel - b.channel);
  if (!readings.length) return null;
  const numeric = readings.flatMap(item => {
    const value = toNumber(item.value);
    return value === null ? [] : [{ channel: item.channel, value }];
  });
  if (!numeric.length) return <div className="trace-readings">
    <div className="trace-reading-grid">{readings.map(item =>
      <span key={item.channel}><small>CH{item.channel}</small>
        <code>{String(item.value)}</code></span>)}</div>
  </div>;
  const values = numeric.map(item => item.value);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const span = Math.max(high - low, 1e-9);
  const points = numeric.map((item, index) =>
    `${12 + index * (116 / Math.max(numeric.length - 1, 1))},`
    + `${Math.round(40 - (item.value - low) / span * 24)}`).join(" ");
  return <div className="trace-readings">
    <div className="trace-reading-grid">
      {readings.map(item => <span key={item.channel}>
        <small>CH{item.channel}</small>
        <code>{toNumber(item.value)?.toFixed(2) ?? String(item.value)}</code></span>)}
    </div>
    {numeric.length > 1 && <svg viewBox="0 0 128 52" role="img"
      aria-label={`第 ${history.attemptNo} 次测试通道趋势`}>
      <polyline points={points} fill="none" strokeLinecap="round" strokeLinejoin="round"/>
    </svg>}
  </div>;
}

export default function Trace({ onInvestigate }: { onInvestigate: (order: string) => void }) {
  const [orders, setOrders] = useState<TraceOrder[]>([]);
  const [orderPage, setOrderPage] = useState(0);
  const [hasNextOrders, setHasNextOrders] = useState(false);
  const [order, setOrder] = useState("");
  const [detail, setDetail] = useState<OrderDetail>();
  const [sn, setSn] = useState("");
  const [history, setHistory] = useState<HistoryRow[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [productPage, setProductPage] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);

  async function loadOrders(page = orderPage) {
    setLoading(true); setError("");
    try {
      const value = await api<TraceOrder[]>("/trace/orders?limit=" + ORDER_PAGE_SIZE
        + "&offset=" + page * ORDER_PAGE_SIZE);
      setOrders(value);
      setHasNextOrders(value.length === ORDER_PAGE_SIZE);
      setOrder((current) => current && value.some(item => item.workOrderId === current)
        ? current : value[0]?.workOrderId ?? "");
    } catch (cause) { setError(errorText(cause)); }
    finally { setLoading(false); }
  }
  async function loadOrder(value: string) {
    if (!value) { setDetail(undefined); return; }
    setDetailLoading(true); setError("");
    try {
      setDetail(await api<OrderDetail>("/trace/orders/" + encodeURIComponent(value)));
      setSn(""); setHistory([]); setProductPage(0);
    } catch (cause) { setDetail(undefined); setError(errorText(cause)); }
    finally { setDetailLoading(false); }
  }
  async function loadHistory(productSN: string) {
    if (!productSN || !order) return;
    setHistoryLoading(true); setError("");
    try {
      const value = await api<{ history: HistoryRow[] }>("/trace/products/"
        + encodeURIComponent(productSN) + "?order=" + encodeURIComponent(order));
      setSn(productSN); setHistory(value.history);
    } catch (cause) { setSn(""); setHistory([]); setError(errorText(cause)); }
    finally { setHistoryLoading(false); }
  }

  useEffect(() => { void loadOrders(orderPage); }, [orderPage]);
  useEffect(() => { void loadOrder(order); }, [order]);
  useEffect(() => {
    if (!detail?.products.length || detail.products.some(item => item.status === "disputed")) return;
    void loadHistory(detail.products[0].productSN);
  }, [detail?.products]);

  const rows = detail?.products ?? [];
  const productRows = rows.slice(productPage * PRODUCT_PAGE_SIZE,
    (productPage + 1) * PRODUCT_PAGE_SIZE);
  const chosen = history.at(-1);
  return <div className="trace-shell">
    <div className="trace-head">
      <h2><ClipboardList size={20}/>工单与 SN 追溯</h2>
      <span>本页 {orders.length} 个工单 · 本地模拟数据</span>
      <button className="trace-refresh" onClick={() => void loadOrders(orderPage)} disabled={loading}>
        <RefreshCw size={15}/>{loading ? "刷新中" : "刷新"}</button>
    </div>
    {error && <div className="alert" role="alert">{error}</div>}
    {!orders.length && !loading && <p className="trace-empty">暂无工单追溯数据。</p>}
    <div className="trace-columns">
      <div className="trace-card">
        <h3>工单列表</h3>
        <div className="trace-orders">
          {orders.map(item => <button key={item.workOrderId}
            className={"trace-order" + (item.workOrderId === order ? " chosen" : "")}
            onClick={() => setOrder(item.workOrderId)}>
            <b>{item.workOrderId}</b>
            <small>{dateTime(item.lastTestAt)} · {item.eventCount} 次测试</small>
            <div>
              <span>{item.productCount} 件产品</span>
              <span>{item.effectiveCount} 件生效</span>
              <span className={item.disputedCount ? "bad" : ""}>{item.disputedCount} 件争议</span>
            </div>
          </button>)}
        </div>
        <Pager page={orderPage} hasPrev={orderPage > 0}
          hasNext={hasNextOrders && orders.length === ORDER_PAGE_SIZE}
          onChange={setOrderPage}/>
      </div>
      <div className="trace-pane">
        {detail && <div className="trace-card">
          <div className="trace-detail-head">
            <h3>{detail.workOrderId}</h3>
            <button className="trace-primary" onClick={() => onInvestigate(detail.workOrderId)}>
              发起排查</button>
          </div>
          <div className="trace-meta">
            <div><small>测试时间</small><code>{dateTime(detail.firstTestAt)} 至 {dateTime(detail.lastTestAt)}</code></div>
            <div><small>产线 / 工位</small><code>{detail.lineId} · {detail.stationId}</code></div>
            <div><small>测试 / 产品</small><code>{detail.eventCount} 次 · {detail.productCount} 件</code></div>
          </div>
          <div className="trace-products">
            {productRows.map(item => <button key={item.productSN} onClick={() => void loadHistory(item.productSN)}
              className={sn === item.productSN ? "chosen" : ""}>
              <b>{item.productSN}</b>
              <small>{item.attempts} 次测试 · 首测{statusText(item.firstResult)} · 末次{statusText(item.latestResult)}</small>
              <span className={"trace-tag" + statusTone(item.status)}>{statusText(item.status)}</span>
            </button>)}
          </div>
          {rows.length > PRODUCT_PAGE_SIZE && <Pager page={productPage}
            hasPrev={productPage > 0}
            hasNext={(productPage + 1) * PRODUCT_PAGE_SIZE < rows.length}
            onChange={setProductPage}/>}
          <section className="trace-review">
            <h4>待复核</h4>
            {detail.pendingReview.length ? detail.pendingReview.map(item =>
              <button key={item.eventId} onClick={() => void loadHistory(item.productSN)}>
                <span className="trace-tag warn">{reviewKind(item.kind)}</span>
                <b>{item.productSN}</b><code>{item.eventId.slice(0, 8)}</code>
              </button>) : <p className="trace-empty">当前没有需要复核的记录。</p>}
          </section>
        </div>}
        {history.length > 0 && <div className="trace-card">
          <div className="trace-detail-head">
            <h3>SN 履历 · {sn}</h3>
            {sn && <button className="trace-refresh" aria-label="关闭履历"
              onClick={() => { setSn(""); setHistory([]); }}><X size={15}/></button>}
          </div>
          <div className="trace-history">
            {history.map(item => <article key={item.eventId}>
              <div className="trace-history-head">
                <span className={"trace-tag" + statusTone(item.mesStatus)}>
                  {statusText(item.mesStatus)}</span>
                <b>第 {item.attemptNo} 次测试 · 测试{statusText(item.result)}</b>
                <small>{dateTime(item.testTime)}</small>
              </div>
              <div className="trace-history-meta">
                <div><small>设备</small><code>{item.deviceId}</code></div>
                <div><small>规则版本</small><code>{item.ruleVersion}</code></div>
                <div><small>MES</small><code>{statusText(item.mesStatus)}</code></div>
                <div><small>QMS</small><code>{item.qmsRecorded == null ? "不可用" : item.qmsRecorded ? "已记录" : "未记录"}</code></div>
                <div><small>版本</small><code>{item.baseVersion} / {item.serverVersion ?? "—"}</code></div>
              </div>
              <Readings history={item}/>
              {item.previousEventId && <p className="trace-parent">前序 <code>{item.previousEventId.slice(0, 8)}</code></p>}
            </article>)}
          </div>
          {chosen && <p className="trace-caption">最新结果 {statusText(chosen.mesStatus)} · 共 {history.length} 条记录</p>}
        </div>}
        {(detailLoading || historyLoading) && <p className="trace-empty">正在读取追溯数据…</p>}
      </div>
    </div>
  </div>;
}
