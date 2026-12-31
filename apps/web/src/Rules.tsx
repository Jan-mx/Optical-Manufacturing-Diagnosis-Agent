import {useState,useEffect} from "react";
import {request,type Me} from "./management";
import {dateTime,labels} from "./api";

const kinds:Record<string,string>={channel_limit:"通道阈值",completeness:"测量完整性",retest_policy:"复测资格",standard_binding:"标准绑定"};
const states:Record<string,string>={draft:"草稿",pending:"待审批",approved:"已审批",active:"已生效",retired:"已退役"};
const actions:Record<string,string>={create:"新建",edit:"编辑",submit:"提交审批",approve:"批准",reject:"驳回",publish:"发布",retire:"退役",rollback:"回滚为新草稿"};
type Rule={ruleId:string;kind:string;version:number;scope:{productModel:string;lineId:string};spec:Record<string,number|string|boolean>;
  status:string;createdBy:string;approvedBy?:string;createdAt:string;supersedes?:string};
type Detail={rule:Rule;events:{at:string;action:string;actor:string;detail:{reason?:string}}[]};
const defaults:Record<string,Rule["spec"]>={channel_limit:{channel:1,low:0.5,high:1,unit:"dB"},completeness:{requiredChannels:8},
  retest_policy:{maxAttempts:3,requireSameDevice:false},standard_binding:{testSpecVersion:"SPEC2",from:"2026-06-02T00:00:00Z"}};
const fields:Record<string,string>={channel:"通道",low:"下限",high:"上限",unit:"单位",requiredChannels:"必测通道数",
  maxAttempts:"最大次数",requireSameDevice:"仅同设备",testSpecVersion:"标准版本",from:"生效时间（含时区）"};

export function Rules({me}:{me:Me}){
  const [rows,setRows]=useState<Rule[]>([]), [detail,setDetail]=useState<Detail>();
  const [kind,setKind]=useState("channel_limit"),[spec,setSpec]=useState(defaults.channel_limit);
  const [filter,setFilter]=useState(""),[model,setModel]=useState("CWDM-8CH");
  const [error,setError]=useState(""),[trial,setTrial]=useState(""),[reason,setReason]=useState("");
  const [values,setValues]=useState(Array(8).fill("0.85") as string[]);
  const rule=detail?.rule;
  const author=["admin","process_engineer"].includes(me.role)&&!me.deviceIds.length;
  const reviewer=["admin","quality_engineer"].includes(me.role)&&!me.deviceIds.length;
  async function perform(fn:()=>Promise<void>){setError("");try{await fn();}catch(e){setError((e as Error).message);}}
  async function reload(){setRows(await request<Rule[]>("/rules"));}
  useEffect(()=>{void perform(reload);},[]);
  function select(r?:Rule){
    setDetail(undefined);setReason("");setTrial("");setError("");
    setKind(r?.kind||"channel_limit");setSpec(r?.spec||defaults.channel_limit);setModel(r?.scope.productModel||"CWDM-8CH");
    if(r)void perform(async()=>setDetail(await request<Detail>("/rules/"+r.ruleId)));
  }
  function save(action:string){
    void perform(async()=>{
      const input={kind,spec,scope:{factoryId:me.factoryId,lineId:me.lineId,productModel:model}};
      const path=action==="create"?"/rules":"/rules/"+rule!.ruleId+(action==="edit"?"":"/"+action);
      const result=await request<Rule>(path,action==="create"||action==="edit"?input:{reason},action==="edit"?"PUT":"POST");
      await reload();setFilter("");select(result);
    });
  }
  const editable=author&&(!rule||rule.status==="draft");
  return <div className="mg-columns">
    <section className="mg-card">
      <div className="mg-row"><h2>规则版本</h2>{author&&<button onClick={()=>select()}>新建规则</button>}</div>
      <select aria-label="状态筛选" value={filter} onChange={e=>setFilter(e.target.value)}>
        <option value="">全部状态</option>{Object.entries(states).map(([k,v])=><option key={k} value={k}>{v}</option>)}
      </select>
      {rows.filter(r=>!filter||filter===r.status).map(r=><button key={r.ruleId} className="mg-rule" aria-pressed={r.ruleId===rule?.ruleId} onClick={()=>select(r)}>
        <b>{kinds[r.kind]} · v{r.version}</b><small>{r.scope.productModel} · {states[r.status]}</small>
      </button>)}
      {!rows.length&&<p>暂无规则版本</p>}
    </section>
    <section className="mg-card">
      <h2>{rule?kinds[rule.kind]+" · "+states[rule.status]:author?"新建规则":"选择规则查看详情"}</h2>
      {error&&<p role="alert">{error}</p>}
      {(rule||author)&&<>
        <div className="mg-form">
          <label>规则类型<select disabled={!!rule} value={kind} onChange={e=>{setKind(e.target.value);setSpec(defaults[e.target.value]);setTrial("");}}>
          {Object.entries(kinds).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
          <label>型号 · {me.factoryId}/{me.lineId}<input disabled={!!rule} value={model} onChange={e=>setModel(e.target.value)}/></label>
          {Object.entries(spec).map(([key,v])=><label key={key}>{fields[key]}
            {typeof v==="boolean"?<input type="checkbox" disabled={!editable} checked={v} onChange={e=>setSpec({...spec,[key]:e.target.checked})}/>:
            <input disabled={!editable||key==="unit"||key==="requiredChannels"} type={typeof v==="number"?"number":"text"} step="any" value={v}
              onChange={e=>setSpec({...spec,[key]:typeof v==="number"?Number(e.target.value):e.target.value})}/>}
          </label>)}
        </div>
        <div className="mg-row">
          {editable&&<button onClick={()=>save(rule?"edit":"create")}>保存草稿</button>}
          {rule?.status==="draft"&&(author||reviewer)&&<button onClick={()=>save("submit")}>提交审批</button>}
          {reviewer&&rule?.status==="pending"&&<>
            <button onClick={()=>save("approve")}>批准</button>
            <input placeholder="驳回理由" value={reason} onChange={e=>setReason(e.target.value)}/>
            <button disabled={!reason} onClick={()=>save("reject")}>驳回</button></>}
          {reviewer&&rule?.status==="approved"&&<button onClick={()=>save("publish")}>发布</button>}
          {reviewer&&rule?.status==="retired"&&<button onClick={()=>save("rollback")}>回滚为新草稿</button>}
        </div>
        {(author||reviewer)&&["channel_limit","completeness"].includes(kind)&&<>
          <h3>读数试算 · dB</h3>
          <div className="mg-form">{values.map((v,i)=><label key={i}>通道 {i+1}
            <input type="number" step="0.001" value={v} onChange={e=>{setTrial("");setValues(values.map((x,j)=>i===j?e.target.value:x));}}/></label>)}</div>
          <button onClick={()=>void perform(async()=>{
            const res=await request<{result:string}>("/rules/evaluate",{spec,sample:{readings:values.flatMap((v,i)=>v===""?[]:[{channel:i+1,value:Number(v)}])}});
            setTrial(labels[res.result]);
          })}>试算</button> <b>{trial}</b>
        </>}
        {detail&&<><h3>操作记录</h3>{detail.events.map((ev,i)=><p key={i}>{dateTime(ev.at)} · {actions[ev.action]} · {ev.actor.slice(0,8)} {ev.detail?.reason}</p>)}</>}
      </>}
    </section>
  </div>;
}
