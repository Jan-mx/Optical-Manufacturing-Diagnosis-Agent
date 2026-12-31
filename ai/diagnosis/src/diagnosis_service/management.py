"""Closed list of same-origin routes. Management sessions never enter model inputs."""
import os
import re

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

SERVICE = "http://management:8080/api/v1/"
CONTROL = re.compile(r"(?:auth/(?:me|change-password)|users(?:/[a-f0-9-]{36}/(?:enable|disable|reset-password))?|rules(?:/evaluate|/[a-f0-9-]{36}(?:/(?:submit|approve|reject|publish|rollback))?)?)")
TRACE = re.compile(r"(?:orders|(?:orders|products)/[A-Za-z0-9][A-Za-z0-9_.-]{0,63})")


async def forward(request: Request, path: str, method: str, *, trace=False):
    if method != "GET" and request.headers.get("x-omda-client") != "workbench":
        raise HTTPException(403, "需要工作台请求")
    token = request.cookies.get("mgmt_session")
    if not token and path != "auth/login":
        raise HTTPException(401, "请登录管理账号")
    headers = {"Authorization": "Bearer " + token} if token else {}
    try:
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            base = SERVICE
            if trace:
                identity = await client.get(SERVICE + "auth/me", headers=headers)
                if identity.status_code != 200:
                    raise HTTPException(401, "登录已过期")
                me = identity.json()
                if me["factoryId"] != "SIM" or me["lineId"] != "L2":
                    raise HTTPException(403, "无此产线权限")
                headers = {"Authorization": "Bearer " + os.environ["TIMELINE_TOKEN"]}
                devices = me.get("deviceIds") or []
                if devices:
                    if not set(devices) <= {"SIM-01", "SIM-02", "SIM-03"}:
                        raise HTTPException(403, "设备范围无效")
                    headers["X-Devices"] = ",".join(devices)
                base = "http://ingestion:8080/api/v1/trace/"
            payload = await request.body() if method != "GET" else b""
            if len(payload) > 65536:
                raise HTTPException(413, "请求过大")
            headers["Content-Type"] = "application/json"
            result = await client.request(method, base + path, params=request.query_params,
                                          headers=headers, content=payload)
    except httpx.HTTPError:
        raise HTTPException(503, "管理服务暂不可用") from None
    if result.is_error:
        raise HTTPException(result.status_code, {400:"请求参数无效", 401:"账号或密码错误，或会话过期",
                            403:"权限不足或不允许自审批", 404:"记录不存在", 409:"状态或版本冲突",
                            422:"规则或试算数据无效"}.get(result.status_code, "请求失败"))
    data = result.json() if result.content else {}
    response = JSONResponse({"ok":True} if path == "auth/login" else data,
                            headers={"Cache-Control":"no-store"})
    if path == "auth/login":
        response.set_cookie("mgmt_session", data["token"], path="/api/v1", max_age=28800,
                            httponly=True, samesite="strict")
    if path in ("auth/logout", "auth/change-password"):
        response.delete_cookie("mgmt_session", path="/api/v1")
    return response


def register(api: APIRouter):
    @api.post("/mgmt/login")
    async def login(request: Request):
        return await forward(request, "auth/login", "POST")

    @api.post("/mgmt/logout")
    async def logout(request: Request):
        return await forward(request, "auth/logout", "POST")

    @api.get("/mgmt/session")
    async def session(request: Request):
        return await forward(request, "auth/me", "GET")

    @api.api_route("/management/{path:path}", methods=["GET","POST","PUT"])
    async def manage(path: str, request: Request):
        if not CONTROL.fullmatch(path):
            raise HTTPException(404)
        return await forward(request, path, request.method)

    @api.get("/trace/{path:path}")
    async def trace(path: str, request: Request):
        if not TRACE.fullmatch(path):
            raise HTTPException(400)
        return await forward(request, path, "GET", trace=True)
