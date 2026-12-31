import { useEffect, useState } from "react";
import { LockKeyhole, LogOut } from "lucide-react";
import { request, type Me } from "./management";
import Trace from "./Trace";
import { Rules } from "./Rules";
import { Admin } from "./Admin";
import "./Management.css";

export function Management({onInvestigate}:{onInvestigate:(order:string)=>void}) {
  const [me,setMe] = useState<Me>();
  const [page,setPage] = useState("工单追溯");
  const [busy,setBusy] = useState(true);
  const [error,setError] = useState("");
  useEffect(()=>{
    const expire = () => {setMe(undefined);setPage("工单追溯");};
    window.addEventListener("mgmt-expired",expire);
    request<Me>("/mgmt/session").then(setMe).catch(expire).finally(()=>setBusy(false));
    return ()=>window.removeEventListener("mgmt-expired",expire);
  },[]);
  if (!me) return <main className="mg-login">
    <form className="mg-card" onSubmit={async e=>{
      e.preventDefault();
      const credentials = Object.fromEntries(new FormData(e.currentTarget));
      setBusy(true);setError("");
      try {await request("/mgmt/login",credentials);setMe(await request<Me>("/mgmt/session"));}
      catch(err){setError((err as Error).message);} finally {setBusy(false);}
    }}>
      <LockKeyhole size={26}/><h2>登录生产管理</h2>
      <p>使用本地账号查看授权范围内的工单和规则。</p>
      <label>用户名<input required name="username" autoComplete="username"/></label>
      <label>密码<input required name="password" type="password" autoComplete="current-password"/></label>
      {error && <p role="alert">{error}</p>}
      <button disabled={busy}>{busy?"正在验证…":"登录"}</button>
    </form>
  </main>;
  return <main className="mg-shell">
    <nav>{["工单追溯","规则管理",...(me.role==="admin"?["系统管理"]:[])].map(title=>
      <button key={title} aria-pressed={page===title} onClick={()=>setPage(title)}>{title}</button>)}
      <span className="spacer"/><small>{me.username} · {me.lineId}</small>
      <button onClick={async()=>{try{await request("/mgmt/logout",{});}finally{setMe(undefined);setPage("工单追溯");}}}><LogOut size={14}/>退出</button>
    </nav>
    {page==="工单追溯" && <Trace onInvestigate={onInvestigate}/>}
    {page==="规则管理" && <Rules me={me}/>}
    {page==="系统管理" && me.role==="admin" && <Admin me={me}/>}
  </main>;
}
