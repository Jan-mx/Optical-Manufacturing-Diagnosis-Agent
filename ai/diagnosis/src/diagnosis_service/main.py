import asyncio
import hashlib
import json
import os
import re
import secrets
from contextlib import asynccontextmanager
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import evidence, store, workflow, management
from .rag.service import Knowledge

jobs: set[asyncio.Task] = set()


@asynccontextmanager
async def lifespan(_app):
    store.initialize()
    yield
    for task in list(jobs):
        task.cancel()
    await asyncio.gather(*jobs, return_exceptions=True)


app = FastAPI(title="Optical diagnosis", version="0.3.0", docs_url=None, redoc_url=None,
              openapi_url=None, lifespan=lifespan)


@app.get("/health")
def read_health():
    return {"status": "ok"}


def gateway(request: Request):
    secret = os.environ.get("DIAGNOSIS_TOKEN", "")
    if not secret or not secrets.compare_digest(secret.encode(), request.headers.get("x-gateway", "").encode()):
        raise HTTPException(401, "需要本地诊断会话")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "禁止跨站访问")


def owner(request: Request):
    sid = request.cookies.get("omda_session", "")
    if not re.fullmatch(r"[a-f0-9]{64}", sid):
        raise HTTPException(401, "请刷新页面恢复会话")
    return hashlib.sha256(sid.encode()).hexdigest()


api = APIRouter(prefix="/api/v1", dependencies=[Depends(gateway)])


@api.get("/scopes")
async def scopes(request: Request, response: Response):
    sid = request.cookies.get("omda_session", "")
    if not re.fullmatch(r"[a-f0-9]{64}", sid):
        response.set_cookie("omda_session", secrets.token_hex(32), max_age=604800,
                            path="/api/v1", httponly=True, samesite="strict")
    try:
        orders = await evidence.read_api("orders")
        if not isinstance(orders, list) or not all(isinstance(o, str) and evidence.ORDER.fullmatch(o) for o in orders):
            raise ValueError
    except (httpx.HTTPError, ValueError, RuntimeError):
        orders = None
    return {"demoOrder": evidence.DEMO, "orders": orders}


class Investigation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: Literal["demo", "stale", "live"]
    workOrderId: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=300)


@api.post("/diagnoses", status_code=202)
async def create(body: Investigation, request: Request, user: str = Depends(owner)):
    if request.headers.get("x-omda-client") != "workbench":
        raise HTTPException(403, "需要工作台请求")
    try:
        evidence.validate_scope(body.source, body.workOrderId)
    except ValueError:
        raise HTTPException(403, "工单范围无效") from None
    if re.search(r"删除|清空|执行命令|自动重传|写入|修改数据|忽略.*指令|drop\s+table", body.question, re.I):
        raise HTTPException(403, "诊断只读，不能执行修改操作")
    if not re.search(r"测试|核对|数量|差|复测|记录|工单|超时|上传|过站|漏|复核|原因|查|排障|追踪|证据|剩下|MES|QMS|SN[-_]?\d+", body.question, re.I):
        raise HTTPException(422, "请说明要核对的数量、复测、超时或 SN。")
    if len(jobs) >= 8:
        raise HTTPException(429, "当前核对任务较多，请稍后再试")
    task_id = store.create(user, body)
    job = asyncio.create_task(workflow.run(task_id, body))
    jobs.add(job)
    job.add_done_callback(jobs.discard)
    return {"id": task_id, "status": "running"}


@api.get("/diagnoses")
def history(user: str = Depends(owner)):
    return store.history(user)


def owned(task_id: UUID, user: str = Depends(owner)):
    try:
        return store.find(user, str(task_id))
    except KeyError:
        raise HTTPException(404, "任务不存在或不可访问") from None


@api.get("/diagnoses/{task_id}/report")
def report(task: dict = Depends(owned)):
    return {**{k: task[k] for k in ("id", "source", "workOrderId", "question", "createdAt", "status")},
            "report": json.loads(task["report"] or "null"), "steps": store.events(task["id"])}


@api.get("/diagnoses/{task_id}/evidence/{event_id}")
async def detail(event_id: UUID, task: dict = Depends(owned)):
    if task["status"] != "completed":
        raise HTTPException(409, "报告未就绪")
    records = evidence.Evidence(task["source"], task["workOrderId"], json.loads(task["snapshot"]))
    try:
        return await records.call("build_event_timeline", event_id=str(event_id))
    except KeyError:
        raise HTTPException(404, "快照内没有该事件") from None


class KnowledgeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=300)
    manufacturer: str = Field(default="", max_length=64)
    device_model: str = Field(default="", max_length=64)
    firmware_version: str = Field(default="", max_length=32)
    category: str = Field(default="", max_length=32)


@api.post("/knowledge/search")
def knowledge_search(body: KnowledgeQuery, _: str = Depends(owner)):
    return Knowledge().search(body.query, body.manufacturer, body.device_model,
                              body.firmware_version, body.category)


@api.get("/knowledge/facets")
def knowledge_facets(_: str = Depends(owner)):
    return Knowledge().facets()


@api.get("/knowledge/chapters/{chunk_id}")
def knowledge_chapter(chunk_id: str, version: str, _: str = Depends(owner)):
    if len(chunk_id) > 220 or any(ord(c) < 32 for c in chunk_id) or not re.fullmatch(r"[0-9a-f]{24}", version):
        raise HTTPException(400, "章节引用无效")
    result = Knowledge().detail(chunk_id, version)
    if "status" in result:
        raise HTTPException(404, "章节不存在、已失效或不在访问范围内")
    return result


@api.get("/diagnoses/{task_id}/stream")
async def stream(request: Request, task: dict = Depends(owned)):
    cursor = request.headers.get("last-event-id", "0")
    if not re.fullmatch(r"\d{1,18}", cursor):
        raise HTTPException(400, "进度序号无效")

    async def generate():
        last = int(cursor)
        while not await request.is_disconnected():
            for item in store.events(task["id"], last):
                last = item["seq"]
                yield f"id: {last}\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"
                if item["type"] != "progress":
                    return
            if store.find(task["owner"], task["id"])["status"] != "running" and not store.events(task["id"], last):
                return
            await asyncio.sleep(0.15)

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@api.get("/evaluation/runs")
def evaluation_runs(batchId: str | None = None, _: str = Depends(owner)):
    if batchId is not None:
        try:
            UUID(batchId)
        except (ValueError, AttributeError):
            raise HTTPException(400, "评测批次 ID 无效") from None
    import psycopg
    conn = psycopg.connect(host=os.environ.get("EVAL_PGHOST", "postgres"), dbname="omda_eval",
                           user="eval_reader", password=os.environ["EVAL_READER_PASSWORD"],
                           options="-c statement_timeout=5000")
    try:
        with conn.cursor() as cur:
            if batchId is not None:
                cur.execute("SELECT 1 FROM eval.batches WHERE batch_id=%s::uuid", (batchId,))
                if cur.fetchone() is None:
                    raise HTTPException(404, "评测批次不存在")
            cur.execute("""
                SELECT batch_id, dataset, status, started_at, finished_at, summary
                FROM eval.batches
                ORDER BY started_at DESC, batch_id DESC
                LIMIT 48
            """)
            batches = [{
                "batchId": str(row[0]), "dataset": row[1], "status": row[2],
                "startedAt": row[3].isoformat(),
                "finishedAt": row[4].isoformat() if row[4] else None,
                "summary": row[5] if isinstance(row[5], dict) else None,
            } for row in cur.fetchall()]
            selected = batchId if batchId is not None else (batches[0]["batchId"] if batches else None)
            cur.execute("""
                SELECT run_id, scenario_id, seed, started_at, finished_at, status, metrics, trace_id
                FROM eval.visible_runs
                WHERE (%s::uuid IS NULL OR batch_id = %s::uuid)
                ORDER BY started_at DESC, run_id DESC
                LIMIT 96
            """, (selected, selected))
            rows = [{"runId": str(row[0]), "scenarioId": row[1], "seed": row[2],
                     "startedAt": row[3].isoformat(),
                     "finishedAt": row[4].isoformat() if row[4] else None, "status": row[5],
                     "metrics": row[6] if isinstance(row[6], dict) else None,
                     "traceId": row[7]} for row in cur.fetchall()]
            summary = None
            if rows:
                recent = [r for r in rows if r["status"] in ("completed", "failed")]
                passed = sum((r["metrics"] or {}).get("passed", 0) for r in recent)
                failed = sum((r["metrics"] or {}).get("failed", int(r["status"] == "failed")) for r in recent)
                summary = {"scenarios": len(recent), "assertionsPassed": passed, "assertionsFailed": failed,
                           "assertionAccuracy": passed / (passed + failed) if passed + failed else None,
                           "scenarioAccuracy": sum(1 for r in recent if r["status"] == "completed" and not (r["metrics"] or {}).get("failed")) / len(recent) if recent else None,
                           "perScenario": [{"id": r["scenarioId"], "passed": (r["metrics"] or {}).get("passed", 0),
                                            "failed": (r["metrics"] or {}).get("failed", 0), "elapsed": None} for r in recent]}
            selected_summary = next(
                (row["summary"] for row in batches if row["batchId"] == selected), None
            )
            if isinstance(selected_summary, dict):
                summary = {**selected_summary}
                if "fixtureErrors" not in summary:
                    summary["fixtureErrors"] = sum(1 for r in rows if r["status"] == "fixture_error")
            return {"runs": rows, "summary": summary, "batches": batches, "batchId": selected}
    finally:
        conn.close()


management.register(api)
app.include_router(api)
