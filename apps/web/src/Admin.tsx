import { useEffect, useState } from "react";
import { request, type Me } from "./management";

const roles:Record<string,string> = {admin:"系统管理员",station_dev:"上位机研发",backend_dev:"后端研发",
  process_engineer:"工艺工程师",quality_engineer:"质量工程师",maintenance:"设备维护",it_ops:"IT 运维",simulator:"仿真测试"};
type User=Me & {userId:string;disabled:boolean};
export function Admin({me}:{me:Me}) {
  const [users,setUsers]=useState<User[]>([]);
  const [error,setError]=useState("");
  const [reset,setReset]=useState<User>();
  const refresh=()=>request<User[]>("/users").then(setUsers).catch(e=>setError(e.message));
  useEffect(()=>{void refresh();},[]);
  async function write(path:string,body:unknown) {
    setError("");
    try {await request(path,body);setReset(undefined);await refresh();return true;}
    catch(e){setError((e as Error).message);return false;}
  }
  return <section className="mg-card">
    <h2>本地账号</h2>
    <form className="mg-form" key={reset?.userId||"create"} onSubmit={async e=>{
      e.preventDefault(); const form=e.currentTarget;const fields=new FormData(form);
      const ok=reset?await write("/users/"+reset.userId+"/reset-password",{password:fields.get("password")}):
        await write("/users",{...Object.fromEntries(fields),factoryId:"SIM",lineId:"L2",deviceIds:fields.getAll("deviceIds")});
      if(ok) form.reset();
    }}>
      {reset?<b>重置 {reset.username} 的密码</b>:<>
        <label>用户名<input name="username" minLength={3} required autoComplete="off"/></label>
        <label>角色<select name="role" defaultValue="station_dev">{Object.entries(roles).map(([key,title])=>
          <option key={key} value={key}>{title}</option>)}</select></label>
        <fieldset><legend>设备范围 · 留空为全线</legend>
          {["SIM-01","SIM-02","SIM-03"].map(id=><label key={id}><input type="checkbox" name="deviceIds" value={id}/>{id}</label>)}
        </fieldset>
      </>}
      <label>新密码<input name="password" type="password" minLength={12} maxLength={128} required autoComplete="new-password"/></label>
      <button>{reset?"保存密码":"创建用户"}</button>
      {reset&&<button type="button" onClick={()=>setReset(undefined)}>取消</button>}
    </form>
    {error&&<p role="alert">{error}</p>}
    {users.map(u=><article key={u.userId} className="mg-row">
      <b>{u.username}</b><span>{roles[u.role]}</span><small>{u.factoryId} / {u.lineId} · {u.deviceIds.join("、")||"全线"}</small>
      <span className="spacer"/><span>{u.disabled?"已停用":"正常"}</span>
      {u.username!==me.username&&<button onClick={()=>void write("/users/"+u.userId+(u.disabled?"/enable":"/disable"),{})}>
        {u.disabled?"启用":"停用"}</button>}
      <button onClick={()=>setReset(u)}>重置密码</button>
    </article>)}
  </section>;
}
