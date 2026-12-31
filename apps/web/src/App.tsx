import { useEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUp, Check, ChevronDown, ChevronRight, ClipboardList,
  BookOpen, Clock3, Database, FileSearch, FlaskConical, History, LoaderCircle, Menu, Plus, RefreshCw, Search, ShieldCheck, X } from "lucide-react";
import { api, dateTime, endpoint, labels, type Task, type Scope, type Step,
  type Report, type EventDetail, type Finding } from "./api";
import EvidencePanel from "./EvidencePanel";
import { Knowledge } from "./Knowledge";
import { Evaluation } from "./Evaluation";
import { Management } from "./Production";
import "./knowledge.css";

const example = "上位机有 100 次测试，为什么 MES 只有 95 条？";
const initial: Scope = { source: "demo", workOrderId: "CWDM-0808" };
const sourceTitle = {demo:"数量核对演示", stale:"过期快照演示", live:"本机生产模拟"};
const err = (e: unknown) => e instanceof Error ? e.message : "操作失败，请重试";

function Mark() {
  return <svg className="mark" viewBox="0 0 40 40" fill="none" aria-hidden="true">
    <rect width="40" height="40" rx="12" fill="currentColor"/>
    <g stroke="white" strokeWidth="2.1" strokeLinecap="round">
      <path d="M6 20H15L22 10H32M15 20L22 30H32M18 20H33"/>
      <circle cx="15" cy="20" r="3" fill="#087D72"/>
    </g>
  </svg>;
}

function Findings({report, selected, kind, choose}: {report: Report; selected: string; kind?: string; choose(id:string,kind?:string):void}) {
  const [all, setAll] = useState(false);
  const [filter, setFilter] = useState("");
  const rows = report.findings;
  const includes = (s:string) => s.toLowerCase().includes(filter.toLowerCase());
  return <section className="results">
    <div className="tabs">
      <button className={!all ? "active" : ""} onClick={()=>setAll(false)}>核对明细 <span>{rows.length}</span></button>
      <button className={all ? "active" : ""} onClick={()=>setAll(true)}>测试记录 <span>{report.records.length}</span></button>
      <label className="filter"><Search size={14}/><input placeholder="搜索 SN" value={filter} onChange={e=>setFilter(e.target.value)}/></label>
    </div>
    {!all && rows.filter(r=>includes(r.productSN)).map((r,i)=>
      <button className={"row " + (selected===r.eventId && kind===r.kind ? "selected" : "")} key={r.eventId+r.kind+i} onClick={()=>choose(r.eventId,r.kind)}>
        <span className={"tag "+r.kind}>{labels[r.kind] ?? "待核查"}</span>
        <b>{r.productSN}</b><span className="reason">{r.summary}</span><ChevronRight size={15}/>
      </button>)}
    {all && report.records.filter(r=>includes(r.productSN)).map(r=>
      <button className={"row "+(selected===r.eventId?"selected":"")} key={r.eventId} onClick={()=>choose(r.eventId)}>
        <span className={"tag "+r.testResult}>{labels[r.testResult] ?? "待确认"}</span><b>{r.productSN}</b>
        <span className="reason">{dateTime(r.testTime)} · {r.eventId.slice(0,8)}</span><ChevronRight size={15}/>
      </button>)}
    {!(all ? report.records : rows).some(r=>includes(r.productSN)) &&
      <p className="empty">{filter ? "未找到匹配的 SN" : "本次范围内无明细，请结合数据来源判断。"}</p>}
  </section>;
}

function Analysis({report, task}: {report:Report; task:Task}) {
  const a = report.totals;
  const issues = report.findings.filter(r=>r.kind === "unknown" || r.kind === "pending");
  const delta = a.matched == null ? null : a.keys-a.matched;
  return <>
    <div className="metrics">
      <div><small>{task.source==="live"?"接入测试":"工位测试"}</small><strong>{a.tests}</strong> 次</div>
      <ArrowRight size={18}/>
      <div><small>合并复测后</small><strong>{a.keys}</strong> 件</div>
      <ArrowRight size={18}/>
      <div><small>MES 生效</small><strong>{a.mesEffective ?? "—"}</strong> 件</div>
    </div>
    <div className="answer"><p>{report.summary}</p>
      {a.retests>0 && <p>其中 <b>{a.retests} 次</b>为复测，不能计入漏传。{delta!=null && delta>0 && <>还有 <b className="amber">{delta} 件</b>未匹配。</>}</p>}
      {issues.length>0 && <p>{issues.map(r=>r.productSN+" "+labels[r.kind]).join("，")}。</p>}
      {report.commentary && <p className="caption">模型辅助摘要 · {report.commentary}</p>}
    </div>
    {report.warnings.length>0 && <div className="alert">{task.source==="stale" ? "队列快照已过期，不能确认当前待上传数量。"
      : task.source==="live" ? "只核对已接入的测试。本机工位未上报队列快照，无法推断未上传数量。" : "部分来源不完整，请复核。"}
      {report.warnings.includes("MES_UNAVAILABLE") && " MES 暂不可用。"}
      {report.warnings.includes("QMS_UNAVAILABLE") && " QMS 暂不可用。"}</div>}
  </>;
}

function KnowledgeRefs({report}: {report:Report}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [chosen, setChosen] = useState<string>("");
  const knowledge = report.knowledge;
  if (!knowledge || knowledge.status === null) return null;
  if (knowledge.status === "clarify") return <div className="alert knowledge-note">{knowledge.message}</div>;
  if (knowledge.status !== "ok") return null;
  const version = knowledge.indexVersion ?? "";
  type Ref = NonNullable<typeof knowledge.hits>[number];
  async function show(h: Ref) {
    setChosen(h.chunk_id); setOpen(true); setBusy(true); setError(""); setText("");
    try {
      const r = await api<{text: string; line_start: number; line_end: number}>(
        "/knowledge/chapters/" + encodeURIComponent(h.chunk_id) + "?version=" + encodeURIComponent(version));
      setText(r.text);
    } catch (e) { setError(e instanceof Error ? e.message : "原文暂不可用"); }
    finally { setBusy(false); }
  }
  return <section className="knowledge-refs">
    <div className="knowledge-head"><BookOpen size={16}/><b>工业知识引用</b>
      <span>{knowledge.hits?.length ?? 0} 条 · {knowledge.channels?.length ? knowledge.channels.map(c => ({exact:"精确匹配",bm25:"关键词",vector:"向量",rerank:"精排"}[c] ?? c)).join(" + ") : "无可用通道"}</span></div>
    <div className="knowledge-list">{knowledge.hits?.map(h =>
      <button key={h.chunk_id} className={chosen === h.chunk_id ? "chosen" : ""} onClick={() => void show(h)}>
        <span className="tag">{h.category === "error_code" ? "错误码" : h.category === "standard" ? "标准" : h.category === "case" ? "案例" : h.category === "sop" ? "SOP" : "知识"}</span>
        <span><b>{h.title}</b><small>{h.heading} · {h.source} · 第 {h.line_start}–{h.line_end} 行</small></span>
      </button>)}</div>
    {open && <div className="knowledge-source">
      <div className="knowledge-head"><FileSearch size={15}/><b>原文摘录</b>
        <button onClick={() => setOpen(false)} aria-label="关闭原文"><X size={15}/></button></div>
      {busy ? <p className="caption">正在读取原文…</p>
        : error ? <p className="alert">{error}</p>
        : <pre>{text}</pre>}
    </div>}
  </section>;
}

export default function App() {
  const [tasks,setTasks] = useState<Task[]>([]);
  const [orders,setOrders] = useState<string[] | null>([]);
  const [scope,setScope] = useState(initial);
  const [task,setTask] = useState<Task>();
  const [report,setReport] = useState<Report>();
  const [steps,setSteps] = useState<Step[]>([]);
  const [text,setText] = useState("");
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const [selected,setSelected] = useState("");
  const [kind,setKind] = useState<string>();
  const [detail,setDetail] = useState<EventDetail>();
  const [detailError,setDetailError] = useState("");
  const [showSide,setShowSide] = useState(true);
  const [mobileSide,setMobileSide] = useState(false);
  const [showMenu,setShowMenu] = useState(false);
  const [historySearch,setHistorySearch] = useState("");
  const [knowledgeMode,setKnowledgeMode] = useState(false);
  const [evalMode,setEvalMode] = useState(false);
  const [manage,setManage] = useState(false);
  const generation = useRef(0);
  const feed = useRef<EventSource>();
  const started = useRef(false);
  const scroll = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);

  async function loadOrders() {
    const value = await api<{orders:string[]|null}>("/scopes");
    setOrders(value.orders);
  }
  function reset(value: Scope) {
    generation.current++;
    feed.current?.close();
    setScope(value); setShowMenu(false); setTask(undefined); setReport(undefined);
    setSteps([]); setBusy(false); setError(""); setSelected(""); setDetail(undefined);
    setText(""); setDetailError(""); setMobileSide(false);
    scroll.current?.scrollTo(0,0);
  }
  async function refresh() {
    const value = await api<Task[]>("/diagnoses");
    setTasks(value);
    return value;
  }
  async function open(item:Task) {
    reset({source:item.source,workOrderId:item.workOrderId});
    const gen=generation.current;
    setTask(item); setBusy(true);
    const path="/diagnoses/"+item.id;
    async function retrieve(listen:boolean) {
      try {
        const state=await api<Task & {report:Report|null;steps:Step[]}>(path+"/report");
        if (gen!==generation.current) return;
        setSteps(state.steps);
        if (state.status==="running" && listen) {
          const s = new EventSource(endpoint+path+"/stream");
          feed.current=s;
          s.onmessage=e=>{
            if (generation.current!==gen) return;
            const next=JSON.parse(e.data) as Step;
            setSteps(old=>old.some(it=>it.seq===next.seq)?old:[...old,next]);
            if(next.type!=="progress") {s.close(); void retrieve(false);}
          };
          s.onerror=()=>{s.close(); if (generation.current===gen) window.setTimeout(()=>{if(generation.current===gen)void retrieve(true);},1200);};
          return;
        }
        setBusy(false); setTask(state);
        if (state.report) {
          setReport(state.report);
          setSelected(state.report.findings[0]?.eventId ?? state.report.records[0]?.eventId ?? "");
          setKind(state.report.findings[0]?.kind);
          setShowSide(true);
        } else setError(state.steps.at(-1)?.label ?? "报告暂不可用");
        await refresh();
      } catch(e) {if (generation.current===gen) {setBusy(false);setError(err(e));}}
    }
    await retrieve(true);
  }
  async function ask(value:string, target=scope) {
    const q=value.trim();
    if(!q || busy) return;
    setBusy(true); setError("");
    const gen=generation.current;
    try {
      const result=await api<{id:string}>("/diagnoses",{...target,question:q});
      if(gen!==generation.current) return;
      await open({...target,question:q,id:result.id,createdAt:new Date().toISOString(),status:"running"});
    } catch(e){if(gen===generation.current){setBusy(false);setError(err(e));}}
  }
  useEffect(()=>{
    if(started.current)return;
    started.current=true;
    void (async()=>{
      await loadOrders();
      const history = await refresh();
      if(history.length) await open(history[0]); else await ask(example,initial);
    })().catch(e=>setError(err(e)));
  },[]);
  useEffect(()=>{
    if(!task || !selected)return;
    let alive=true;
    setDetail(undefined);setDetailError("");
    void api<EventDetail>("/diagnoses/"+task.id+"/evidence/"+selected)
      .then(v=>{if(alive)setDetail(v);}).catch(e=>{if(alive)setDetailError(err(e));});
    return ()=>{alive=false;};
  },[selected,task?.id]);
  function choose(id:string, type?:string) {setSelected(id);setKind(type);setShowSide(true);setMobileSide(window.matchMedia("(max-width:1130px)").matches);}
  const finding: Finding|undefined=report?.findings.find(f=>f.eventId===selected && f.kind===kind);
  const scopeId=scope.source+"/"+scope.workOrderId;
  return <div className="shell">
    <header className="bar">
      <button className="mobile" aria-label="任务列表" onClick={()=>setShowMenu(true)}><Menu size={20}/></button>
      <Mark/><h1 className="apple-headline">光迹</h1><span className="subtitle">制造排障工作台</span>
      <div className="spacer"/>
      <button className="scope-switch" onClick={()=>{setManage(false);setKnowledgeMode(v=>!v);setEvalMode(false);}}>
        <BookOpen size={16}/>{knowledgeMode ? "返回生产排障" : "工业知识库"}
      </button>
      <button className="scope-switch" onClick={()=>{setManage(false);setEvalMode(v=>!v);setKnowledgeMode(false);}}>
        <FlaskConical size={16}/>{evalMode ? "返回生产排障" : "故障评测"}
      </button>
      <button className="scope-switch" onClick={()=>{setManage(v=>!v);setEvalMode(false);setKnowledgeMode(false);}}>
        {manage?"返回生产排障":"生产管理"}
      </button>
      <span className="env"><span className="dot"/>本地模拟</span><span className="version">v0.6</span>
    </header>
    {knowledgeMode && <Knowledge onBack={()=>setKnowledgeMode(false)}/>}
    {evalMode && <Evaluation/>}
    {manage && <Management onInvestigate={order=>{reset({source:"live",workOrderId:order});setManage(false);setText("核对工单与 MES 数量差异");}}/>}
    {!manage && !knowledgeMode && !evalMode && <div className={"workspace"+(showSide?"":" closed")+(mobileSide?" expanded":"")}>
      {showMenu && <button className="overlay" aria-label="关闭侧边栏" onClick={()=>setShowMenu(false)}/>}
      <nav className={showMenu?"visible":""}>
        <button className="create" onClick={()=>{reset(scope);input.current?.focus();}}><Plus size={19}/>新建排查</button>
        <label className="search"><Search size={16}/><input placeholder="搜索排查记录" value={historySearch} onChange={e=>setHistorySearch(e.target.value)}/></label>
        <div className="nav-title"><History size={15}/>最近排查</div>
        <div className="history">{tasks.filter(t=>(t.question+t.workOrderId).toLowerCase().includes(historySearch.toLowerCase())).map(t=>
          <button className={task?.id===t.id?"chosen":""} key={t.id} onClick={()=>void open(t)}>
            <strong>{t.question}</strong><span>{t.workOrderId} · {dateTime(t.createdAt).slice(0,-3)}</span>
          </button>)}</div>
        <div className="user"><span>诊</span><div>诊断工程师<small>SIM 工厂 · 只读</small></div><ShieldCheck size={17}/></div>
      </nav>
      <main>
        <div className="scope">
          <Database size={16}/>
          <label>
            <select aria-label="选择数据范围" value={scopeId} onChange={e=>{
              const [source,workOrderId]=e.target.value.split("/");
              reset({source:source as Scope["source"],workOrderId});
              input.current?.focus();
            }}>
              <option value={"demo/"+initial.workOrderId}>数量核对演示 · {initial.workOrderId}</option>
              <option value={"stale/"+initial.workOrderId}>过期快照演示 · {initial.workOrderId}</option>
              <optgroup label="本机已接入工单">
                {orders?.map(order=><option key={order} value={"live/"+order}>本机工单 · {order}</option>)}
                {!orders?.length && <option disabled>{orders===null?"数据源不可用":"暂无接入记录"}</option>}
              </optgroup>
            </select><ChevronDown size={15}/>
          </label>
          <button title="刷新工单" aria-label="刷新工单" onClick={()=>void loadOrders().catch(e=>setError(err(e)))}><RefreshCw size={15}/></button>
          <span className="spacer"/><button className="toggle" onClick={()=>{setShowSide(true);setMobileSide(true);}}><FileSearch size={17}/>证据</button>
        </div>
        <div className="scroll" ref={scroll}>
          <div className="conversation">
            {task ? <>
              <div className="question">{task.question}</div>
              <article>
                <div className="response-head"><Mark/><b>排障助手</b>
                  <span className="mode">{report?.mode==="cloud"?"规则核验 + 模型摘要":report?.mode==="fallback"?"模型回退 · 规则核验":"规则核验"}</span>
                </div>
                <details open={busy}>
                  <summary>{busy?<LoaderCircle className="spin" size={15}/>:<Check size={15}/>}
                    {report ? "核对完成 · "+ report.calls+" 次工具调用" : steps.at(-1)?.label ?? "正在读取证据"}
                    <ChevronDown size={14}/></summary>
                  {steps.map(s=><p key={s.seq}>{s.label} {s.elapsedMs != null && <code>{s.elapsedMs} 毫秒</code>}</p>)}
                </details>
                {report && <>
                  <Analysis report={report} task={task}/>
                  <Findings key={task.id} report={report} selected={selected} kind={kind} choose={choose}/>
                  <KnowledgeRefs report={report}/>
                  <p className="caption"><Clock3 size={13}/> 截止 {dateTime(report.asOf)} · UTC+8　{sourceTitle[task.source]}</p>
                </>}
              </article>
            </> : <div className="welcome">
              <Mark/><h2 className="apple-headline">从哪条记录开始排查？</h2>
              <p>已选择 {scope.workOrderId}。可按工单核对测试数量，也可输入 SN 查看记录。</p>
              {["核对工单与 MES 数量差异","检查超时后的入库证据","查看复测履历"].map(q=>
                <button key={q} onClick={()=>void ask(q)}><ClipboardList size={17}/>{q}<ArrowRight size={15}/></button>)}
            </div>}
            {error && <div className="alert" role="alert">{error} <button onClick={()=>setError("")}><X size={15}/></button></div>}
          </div>
        </div>
        <form onSubmit={e=>{e.preventDefault();void ask(text);}}>
          <div className="compose">
            <input ref={input} maxLength={300} aria-label="排查问题" value={text} onChange={e=>setText(e.target.value)}
              placeholder="输入工单问题或 SN，发起新核对…"/>
            <button aria-label="发送问题" disabled={!text.trim()||busy}><ArrowUp size={20}/></button>
          </div>
          <small>只读排查 · 每次提问生成独立快照</small>
        </form>
      </main>
      {showSide && <EvidencePanel key={selected} finding={finding} data={detail} error={detailError} select={choose}
        close={()=>{setShowSide(false);setMobileSide(false);}}/>}
    </div>}
  </div>;
}
