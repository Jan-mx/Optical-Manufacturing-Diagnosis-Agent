import { useEffect, useRef, useState } from "react";
import { ArrowLeft, BookOpen, ChevronDown, FileSearch, LoaderCircle, Search, X } from "lucide-react";
import { api } from "./api";

export type KnowledgeSlice = {
  doc_id: string; title: string; version: string; category: string;
  manufacturer: string; device_model: string; firmware_version: string;
  error_code: string; access_scope: string; effective_from: string;
  effective_to: string | null; keywords: string[];
  chapter_id: string; parent_id: string | null; heading: string; path: string;
  anchor: string; line_start: number; line_end: number; chunk_id: string;
  text: string; source: string; sha256: string;
};

export type KnowledgeHit = KnowledgeSlice & { score: number; ranks: Record<string, number> };

export type KnowledgeSearchResult = {
  status: string; message: string; index_version: string;
  channels: string[]; hits: KnowledgeHit[];
};

type FilterKey = "manufacturer" | "device_model" | "firmware_version";
type Filters = Record<FilterKey, string>;

const FILTER_LABEL: Record<FilterKey, string> = {
  manufacturer: "厂商", device_model: "型号", firmware_version: "固件",
};
const CHANNEL_TEXT: Record<string, string> = {
  exact: "精确匹配", bm25: "关键词", vector: "语义", rerank: "精排",
};
const STATUS_TEXT: Record<string, string> = {
  ok: "检索完成", success: "检索完成", degraded: "部分通道降级",
  partial: "部分通道降级", fallback: "降级检索", error: "检索失败",
};
const SCOPE_TEXT: Record<string, string> = {
  demo: "演示数据", simulation: "模拟数据", simulated: "模拟数据",
  internal: "内部资料", public: "公开资料", production: "生产资料",
};
const err = (e: unknown) => e instanceof Error ? e.message : "服务暂不可用，请稍后重试。";
const channelText = (channel: string) => CHANNEL_TEXT[channel] ?? "备用通道";
const scopeText = (scope: string) => SCOPE_TEXT[scope] ?? "受控资料";
const deviceText = (hit: KnowledgeSlice) => {
  const parts = [
    hit.manufacturer === "*" ? "不限厂商" : hit.manufacturer,
    hit.device_model === "*" ? "不限型号" : hit.device_model,
  ];
  if (hit.firmware_version && hit.firmware_version !== "*") parts.push("固件 " + hit.firmware_version);
  return parts.join(" · ");
};
const lineText = (hit: KnowledgeSlice) => hit.line_start === hit.line_end
  ? `第 ${hit.line_start} 行` : `第 ${hit.line_start}–${hit.line_end} 行`;

export function Knowledge({ onBack }: { onBack: () => void }) {
  const [query, setQuery] = useState("");
  const [activeQuery, setActiveQuery] = useState("");
  const [filters, setFilters] = useState<Filters>({
    manufacturer: "", device_model: "", firmware_version: "",
  });
  const [options, setOptions] = useState<Record<FilterKey, string[]>>({
    manufacturer: [], device_model: [], firmware_version: [],
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [result, setResult] = useState<KnowledgeSearchResult>();
  const [selectedId, setSelectedId] = useState("");
  const [source, setSource] = useState<KnowledgeHit>();
  const [sourceBusy, setSourceBusy] = useState(false);
  const [sourceError, setSourceError] = useState("");
  const [panelOpen, setPanelOpen] = useState(false);
  const generation = useRef(0);
  const cache = useRef(new Map<string, KnowledgeHit>());

  useEffect(() => {
    let alive = true;
    void api<Record<string, string[]>>("/knowledge/facets").then(data => {
      if (!alive) return;
      setOptions(old => ({ ...old,
        manufacturer: data.manufacturer ?? old.manufacturer,
        device_model: data.device_model ?? old.device_model,
        firmware_version: data.firmware_version ?? old.firmware_version }));
    }).catch(() => undefined);
    return () => { alive = false; };
  }, []);

  function mergeOptions(hits: KnowledgeHit[]) {
    setOptions(old => {
      const next = { ...old };
      for (const key of Object.keys(FILTER_LABEL) as FilterKey[]) {
        const seen = new Set(old[key]);
        for (const hit of hits) {
          const value = hit[key];
          if (value && value !== "*") seen.add(value);
        }
        next[key] = [...seen].sort((a, b) => a.localeCompare(b, "zh"));
      }
      return next;
    });
  }

  async function runSearch(raw: string) {
    const text = raw.trim();
    if (!text) {
      setError(""); setNotice(""); setResult(undefined);
      setSelectedId(""); setSource(undefined);
      return;
    }
    const gen = ++generation.current;
    setBusy(true); setError(""); setNotice("");
    setActiveQuery(text);
    try {
      const data = await api<KnowledgeSearchResult>("/knowledge/search", {
        query: text,
        manufacturer: filters.manufacturer,
        device_model: filters.device_model,
        firmware_version: filters.firmware_version,
      });
      if (gen !== generation.current) return;
      const hits = [...data.hits].sort((a, b) => b.score - a.score);
      setResult({ ...data, hits });
      mergeOptions(hits);
      setSelectedId(hits[0]?.chunk_id ?? "");
      setSource(undefined); setSourceError("");
      if (data.status !== "ok") {
        setNotice(data.message || "部分检索通道暂不可用，已返回可用通道结果。");
      }
    } catch (e) {
      if (gen === generation.current) {
        setResult(undefined); setSelectedId(""); setSource(undefined);
        setError(err(e));
      }
    } finally {
      if (gen === generation.current) setBusy(false);
    }
  }

  const selectedHit = result?.hits.find(hit => hit.chunk_id === selectedId);

  useEffect(() => {
    if (activeQuery) void runSearch(activeQuery);
  }, [filters]);

  useEffect(() => {
    if (!result || !selectedHit) return;
    const key = selectedHit.chunk_id + "@" + result.index_version;
    setSourceError("");
    const cached = cache.current.get(key);
    if (cached) {
      setSource(cached); setSourceBusy(false);
      return;
    }
    let alive = true;
    setSourceBusy(true);
    const path = "/knowledge/chapters/" + encodeURIComponent(selectedHit.chunk_id)
      + "?version=" + encodeURIComponent(result.index_version);
    api<KnowledgeHit>(path)
      .then(value => {
        if (!alive) return;
        if (cache.current.size >= 50) {
          const oldest = cache.current.keys().next().value;
          if (oldest) cache.current.delete(oldest);
        }
        cache.current.set(key, value);
        setSource(value);
      })
      .catch(e => { if (alive) setSourceError(err(e)); })
      .finally(() => { if (alive) setSourceBusy(false); });
    return () => { alive = false; };
  }, [result, selectedHit]);

  const channels = result?.channels ?? [];
  let statusCls = "idle";
  let statusText = busy ? "正在检索" : result ? "检索完成" : "输入问题开始检索";
  if (busy) {
    statusCls = "busy";
  } else if (error) {
    statusCls = "err"; statusText = "检索失败";
  } else if (result) {
    if (!channels.length) {
      statusCls = "err"; statusText = "通道不可用";
    } else {
      statusText = STATUS_TEXT[result.status] ?? "部分通道降级";
      statusCls = result.status === "ok" ? "ok" : "warn";
    }
  }

  return (
    <div className="knowledge-workspace" role="region" aria-label="知识检索工作台">
      <header className="knowledge-head">
        <button className="knowledge-back" onClick={onBack}>
          <ArrowLeft size={15} />返回排障
        </button>
        <div className="knowledge-title">
          <h2 className="apple-headline">知识检索</h2>
          <span>章节级引用 · 只读知识库</span>
        </div>
        <span className={"knowledge-status " + statusCls} aria-live="polite">{statusText}</span>
      </header>
      <div className="knowledge-grid">
        <section className="knowledge-main">
          <div className="knowledge-toolbar">
            <form className="knowledge-search" onSubmit={event => {
              event.preventDefault();
              void runSearch(query);
            }}>
              <Search size={16} />
              <input aria-label="知识检索问题" maxLength={200} value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder="输入故障现象、错误码或关键词…" />
              <button type="submit" disabled={busy || !query.trim()}>
                {busy ? <LoaderCircle className="spin" size={14} /> : <Search size={14} />}
                <span>检索</span>
              </button>
            </form>
            <div className="knowledge-filters">
              {(Object.keys(FILTER_LABEL) as FilterKey[]).map(key => (
                <label className="knowledge-field" key={key}>
                  <select aria-label={FILTER_LABEL[key] + "筛选"} value={filters[key]}
                    onChange={e => setFilters(old => ({ ...old, [key]: e.target.value }))}>
                    <option value="">全部{FILTER_LABEL[key]}</option>
                    {options[key].map(value => <option key={value} value={value}>{value}</option>)}
                  </select>
                  <ChevronDown size={14} />
                </label>
              ))}
            </div>
            {result && channels.length > 0 && (
              <div className="knowledge-channels">
                <span>检索通道</span>
                {channels.map(channel => (
                  <span className="tag" key={channel}>{channelText(channel)}</span>
                ))}
              </div>
            )}
            {notice && !error && (
              <div className="knowledge-note">{notice}
                <button aria-label="关闭提示" onClick={() => setNotice("")}><X size={14} /></button>
              </div>
            )}
            {error && (
              <div className="knowledge-note err" role="alert">{error}
                <button aria-label="关闭错误" onClick={() => setError("")}><X size={14} /></button>
              </div>
            )}
          </div>
          <div className="knowledge-results">
            {busy && (
              <div className="knowledge-loading">
                <LoaderCircle className="spin" size={15} />正在检索知识库…
              </div>
            )}
            {result && result.hits.map(hit => (
              <button key={hit.chunk_id} type="button" aria-pressed={hit.chunk_id === selectedId}
                className={"knowledge-hit" + (hit.chunk_id === selectedId ? " selected" : "")}
                onClick={() => { setSelectedId(hit.chunk_id); setPanelOpen(true); }}>
                <span className="knowledge-hit-top">
                  <strong>{hit.title}</strong>
                  <span className="knowledge-score">{hit.score.toFixed(3)}</span>
                </span>
                <span className="knowledge-tags">
                  <span className="tag">{hit.heading}</span>
                  {Object.keys(CHANNEL_TEXT).filter(channel => hit.ranks[channel] != null).map(channel => (
                    <span className="tag" key={channel}>
                      {channelText(channel)} · 第{hit.ranks[channel]}
                    </span>
                  ))}
                  <span className="knowledge-chip">{deviceText(hit)}</span>
                </span>
                <span className="knowledge-hit-path">{hit.path}</span>
                <span className="knowledge-hit-text">{hit.text}</span>
              </button>
            ))}
            {result && !result.hits.length && !busy && (
              <div className="knowledge-empty">
                <FileSearch size={22} />
                <h3>没有匹配的章节</h3>
                <p>换个说法，或放宽厂商、型号、固件筛选后重试。</p>
              </div>
            )}
            {!result && !busy && !error && (
              <div className="knowledge-empty">
                <BookOpen size={22} />
                <h3>从知识库查找排查依据</h3>
                <p>输入故障现象、错误码或设备关键词，结果会保留章节路径与原文定位。</p>
              </div>
            )}
          </div>
        </section>
        <aside className={"knowledge-detail" + (panelOpen ? " open" : "")} aria-label="引用原文">
          <div className="knowledge-detail-head">
            <BookOpen size={16} />
            <h3>{source?.title ?? selectedHit?.title ?? "引用原文"}</h3>
            <button aria-label="关闭原文面板" onClick={() => setPanelOpen(false)}>
              <X size={16} />
            </button>
          </div>
          <div className="knowledge-detail-body">
            {sourceBusy && !source && (
              <div className="knowledge-loading">
                <LoaderCircle className="spin" size={15} />正在加载原文…
              </div>
            )}
            {sourceError && (
              <div className="knowledge-note err" role="alert">{sourceError}
                <button aria-label="关闭错误" onClick={() => setSourceError("")}><X size={14} /></button>
              </div>
            )}
            {!source && !sourceBusy && !sourceError && (
              <div className="knowledge-empty">
                <BookOpen size={22} />
                <h3>未选择章节</h3>
                <p>在左侧选择检索结果后，这里会显示可引用的原文。</p>
              </div>
            )}
            {source && (
              <>
                <div className="knowledge-tags">
                  <span className="tag">{source.heading}</span>
                  <span className="knowledge-chip">{scopeText(source.access_scope)}</span>
                  {source.error_code && source.error_code !== "*" && (
                    <span className="knowledge-chip">错误码 {source.error_code}</span>
                  )}
                </div>
                <dl className="knowledge-meta">
                  <dt>章节</dt><dd>{source.path}</dd>
                  <dt>位置</dt><dd><code>{source.anchor}</code> · {lineText(source)}</dd>
                  <dt>文档</dt><dd><code>{source.doc_id}</code> · {source.version} 版</dd>
                  <dt>适用设备</dt><dd>{deviceText(source)}</dd>
                  <dt>生效</dt><dd>{source.effective_from.slice(0, 10)} 至 {source.effective_to ? source.effective_to.slice(0, 10) : "至今"}</dd>
                  <dt>来源</dt><dd><code>{source.source}</code></dd>
                  <dt>校验</dt><dd><code>{source.sha256.slice(0, 16)}…</code></dd>
                </dl>
                {(source.keywords?.length ?? 0) > 0 && (
                  <div className="knowledge-tags">
                    {source.keywords.map(word => (
                      <span className="knowledge-chip" key={word}>{word}</span>
                    ))}
                  </div>
                )}
                <h3 className="knowledge-section">原文摘录</h3>
                <pre className="knowledge-text">{source.text}</pre>
              </>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
