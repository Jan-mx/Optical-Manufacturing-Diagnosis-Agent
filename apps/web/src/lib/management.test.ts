import {afterEach,expect,it,vi} from "vitest";
import {request} from "../management";

afterEach(()=>vi.unstubAllGlobals());
it("uses the cookie session and sends the workbench header", async()=>{
  const call=vi.fn().mockResolvedValue(Response.json({ok:true}));
  vi.stubGlobal("fetch",call);
  expect(await request("/mgmt/login",{})).toEqual({ok:true});
  expect(call).toHaveBeenCalledWith("/api/v1/mgmt/login",expect.objectContaining({
    credentials:"same-origin",method:"POST",headers:expect.objectContaining({"X-OMDA-Client":"workbench"})
  }));
});
it("handles expired sessions", async()=>{
  vi.stubGlobal("fetch",vi.fn().mockResolvedValue(Response.json({detail:"登录已过期"},{status:401})));
  await expect(request("/users")).rejects.toMatchObject({status:401});
});
it("uses only the management prefix for rule reads",async()=>{
  const call=vi.fn().mockResolvedValue(Response.json([]));
  vi.stubGlobal("fetch",call);
  expect(await request("/rules")).toEqual([]);
  expect(call.mock.calls[0][0]).toBe("/api/v1/management/rules");
});
