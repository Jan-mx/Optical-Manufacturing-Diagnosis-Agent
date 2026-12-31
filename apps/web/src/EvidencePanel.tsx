import { useState } from "react";
import { CheckCircle2, CircleHelp, Clock3, Copy, FileSearch, ShieldCheck, X } from "lucide-react";
import { dateTime, labels, type EventDetail, type Finding } from "./api";

function Node({ title, note, ok }: { title: string; note: string; ok: boolean | null }) {
  const Icon = ok ? CheckCircle2 : ok === null ? CircleHelp : Clock3;
  return <li className={ok ? "ok" : ok === null ? "unknown" : "wait"}>
    <Icon size={17}/><div><b>{title}</b><p>{note}</p></div>
  </li>;
}

function state(v: boolean | null, positive: string) {
  return v == null ? "来源不可用" : v ? positive : "截至快照未查到记录";
}

type Props = {
  data?: EventDetail; finding?: Finding; error: string;
  close(): void; select(id: string): void;
};

export default function EvidencePanel({ data, finding, close, error, select }: Props) {
  const [copied, setCopied] = useState(false);
  const t = data?.test;
  const queue = data?.queue;
  const mes = data?.mes;
  const pending = queue?.state === "pending";
  const qText = !data?.queueFresh ? "快照缺失或已过期，状态未知"
    : !queue ? "当前快照无此事件"
    : queue.timedOut ? "请求超时，需核对入库结果" : pending ? "等待上传" : queue.state === "accepted" ? "已收到回执" : "已尝试发送";
  async function copy() {
    if (!data) return;
    try {
      await navigator.clipboard.writeText(data.eventId);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch { window.prompt("复制事件 UUID", data.eventId); }
  }
  return <aside className="evidence">
    <div className="side-title"><FileSearch size={18}/>事件证据<button onClick={close} aria-label="关闭证据"><X size={18}/></button></div>
    {error ? <p className="alert">{error}</p> : !data ? <div className="blank">选择一条记录，查看事件证据</div> :
    <div className="side-scroll">
      <div className="serial"><strong>{t?.productSN ?? mes?.productSN}</strong>
        {finding && <span className={"tag " + finding.kind}>{labels[finding.kind]}</span>}
      </div>
      <button className="uuid" title={data.eventId} onClick={copy}>
        <span>{copied ? "事件 ID 已复制" : data.eventId}</span><Copy size={13}/>
      </button>
      {t && <dl className="details">
        <dt>设备</dt><dd>{t.deviceId}</dd><dt>工序</dt><dd>{t.processCode}</dd>
        <dt>测试时间</dt><dd>{dateTime(t.testTime)}</dd><dt>测试判定</dt>
        <dd className={t.testResult === "PASS" ? "green" : "amber"}>{labels[t.testResult] ?? "待确认"}</dd>
      </dl>}
      {finding && <div className="advice">
        <b><ShieldCheck size={15}/>{finding.level === "L1" ? "L1 · 已确认" : "L4 · 证据不足"}</b>
        <p>{finding.nextStep}</p>
      </div>}
      <h3>事件链路</h3>
      <ol className="chain">
        <Node title="工位测试" ok={t ? true : null} note={t ? "已记录 " + t.readings.length + " 个通道" : "缺少测试明细"}/>
        <Node title="上传队列" ok={!data.queueFresh || !queue ? null : queue.state === "accepted"}
          note={qText + (queue && data.queueFresh ? " · " + queue.attempts + " 次尝试" : "")}/>
        <Node title="接入平台" ok={data.received} note={state(data.received, "已接收事件")}/>
        <Node title="MES 过站" ok={!data.mesAvailable ? null : !!mes && ["effective","history"].includes(mes.status)}
          note={mes ? (mes.status === "pending" ? "前序暂挂" : labels[mes.status] ?? "待核查") +
            (mes.serverVersion ? " · v" + mes.serverVersion : "") : state(data.mesAvailable ? false : null, "")}/>
        <Node title="QMS 质检" ok={data.quality} note={state(data.quality, "已保存检测履历")}/>
      </ol>
      {t && <>
        <h3>通道插损 <small>dB</small></h3>
        <div className="readings">{t.readings.map((value, i) =>
          <div key={i}><small>CH {i+1}</small><strong>{value}</strong>
            <i style={{width: Math.min(100,Math.max(0,Number(value)*70))+"%"}}/></div>)}</div>
        {t.previousEventId && <button className="link" onClick={()=>select(t.previousEventId!)}>查看前序事件 →</button>}
      </>}
      {finding?.actualEventId && <button className="link" onClick={()=>select(finding.actualEventId!)}>查看 MES 对应事件 →</button>}
      <p className="caption">观察截止 {dateTime(data.asOf)} · UTC+8</p>
    </div>}
  </aside>;
}
