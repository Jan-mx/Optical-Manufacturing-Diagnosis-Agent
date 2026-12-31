"""Bounded diagnosis graph. Only validated observations can produce findings."""
import asyncio
import os
import re
import time

import httpx
from langgraph.graph import END, START, StateGraph

from . import evidence, model, store
from .rag import tools as knowledge_tools
from .rag.service import Knowledge


async def investigate(task_id, request):
    order, source = request.workOrderId, request.source
    question = request.question
    started = time.monotonic()
    budget = min(12, max(1, int(os.getenv("DIAGNOSIS_MAX_CALLS", "12"))))
    serial = re.search(r"\bSN[-_]?\d+\b", question, re.ASCII | re.IGNORECASE)
    target = serial[0].upper() if serial else None
    calls = 0
    dataset = None
    observation = None

    async def use(name, label, **kwargs):
        nonlocal calls
        if calls >= budget:
            raise TimeoutError
        calls += 1
        begin = time.monotonic()
        try:
            result = await observation.call(name, **kwargs)
            if not isinstance(result, dict):
                raise ValueError("Invalid tool response")
        except Exception:
            store.step(task_id, label, name, begin, call=calls, status="error")
            raise
        store.step(task_id, label, name, begin, call=calls, status="ok")
        return result

    async def collect(state):
        nonlocal dataset, observation
        store.step(task_id, f"已锁定工单 {order}，读取同一截止点的记录")
        dataset = await evidence.read_api(f"{source}/{order}")
        observation = evidence.Evidence(source, order, dataset)
        tests = await use("get_test_records", "读取测试与接入记录")
        mes = await use("get_station_records", "检查 MES 生效版本")
        quality = await use("get_quality_records", "核查 QMS 检测履历")
        queue = await use("get_upload_queue", "检查工位快照时效")
        return {"tests": tests, "mes": mes, "quality": quality, "queue": queue}

    async def reconcile(state):
        result = await use("compare_production_records", "按产品与工艺访问核对差异")
        return {**state, "comparison": result}

    async def consult(state):
        """Knowledge is consulted only when the question or findings point at a cause."""
        nonlocal calls
        s, comparison = observation.snapshot, observation.comparison
        wanted = bool(re.search(r"为什么|原因|排查|手册|标准|错误码|E\d{3}|怎么|如何|SOP|规程", question, re.I))
        hints = {f["kind"] for f in state["comparison"]["findings"]}
        wanted = wanted or bool(hints & {"unknown", "pending", "timeout_committed", "missing_parent"})
        if not wanted or os.getenv("DIAGNOSIS_KNOWLEDGE") == "0":
            return {**state, "knowledge": None}
        codes = set(re.findall(r"(?<![A-Z0-9])E[0-9]{3,6}(?![A-Z0-9])", question, re.I))
        device = ""
        for test in s["tests"][:1]:
            device = test.get("deviceId", "")
        query = " ".join([question, *codes, device])
        calls += 1
        begin = time.monotonic()
        try:
            result = await knowledge_tools.invoke(Knowledge(), "knowledge_search", query=query[:300])
            status = "ok" if result.get("status") in ("ok", "empty", "clarify") else "error"
        except Exception:
            store.step(task_id, "知识检索失败", "knowledge_search", begin, call=calls, status="error")
            raise
        store.step(task_id, "检索工业知识与适用标准", "knowledge_search", begin, call=calls, status=status)
        return {**state, "knowledge": result}

    async def verify(state):
        nonlocal target
        s, comparison = observation.snapshot, observation.comparison
        knowledge = state.get("knowledge") or {}
        findings = [observation.verify(f) for f in state["comparison"]["findings"]
                    if f["eventId"] != "00000000-0000-0000-0000-000000000000"]
        tests = sorted(s["tests"], key=lambda t: t["testTime"], reverse=True)
        if target:
            if not any(t["productSN"].upper() == target for t in tests):
                variants = {t["productSN"].upper() for t in tests if
                            re.sub("[-_]", "", t["productSN"].upper()) == re.sub("[-_]", "", target)}
                if len(variants) == 1:
                    target = variants.pop()
            tests = [t for t in tests if t["productSN"].upper() == target]
            findings = [f for f in findings if f["productSN"].upper() == target]
        if "超时" in question:
            priority = "timeout_committed"
        elif "复测" in question:
            priority = "retest"
        elif "未知" in question or "剩下" in question:
            priority = "unknown"
        else:
            priority = "pending"
        findings.sort(key=lambda f: (f["kind"] != priority, f["kind"] == "retest", f["productSN"]))
        if findings or tests:
            event = (findings or tests)[0]["eventId"]
            await use("build_event_timeline", "交叉检查事件证据", event_id=event)
        totals = {k: comparison[k] for k in ("tests", "keys", "retests", "matched", "mesEffective")}
        warnings = sorted(set(s["warnings"] + comparison["warnings"]))
        if not state["queue"]["available"]:
            warnings.append("QUEUE_UNKNOWN")
        if not state["mes"]["available"]:
            warnings.append("MES_UNAVAILABLE")
        if state["quality"]["records"] is None:
            warnings.append("QMS_UNAVAILABLE")
        mes_count = totals["mesEffective"]
        seen = "接入记录" if source == "live" and not s.get("stationAt") else "工位测试"
        summary = f"{seen} {totals['tests']} 次，按产品、工序和过站次数归并后应核对 {totals['keys']} 条结果。"
        if mes_count is None:
            summary += "MES 来源不可用，无法判断匹配数量。"
        else:
            summary += f"MES 有 {mes_count} 条生效结果，其中 {totals['matched']} 条与预期匹配。"
        if target:
            summary += f" 下方仅列出 {target} 的证据，统计仍为整单口径。"
            if not tests and not findings:
                summary += "当前快照没有该 SN 的记录。"
        records = [{"eventId": t["eventId"], "productSN": t["productSN"], "testResult": t["testResult"],
                    "testTime": t["testTime"]} for t in tests]
        return {"asOf": s["asOf"], "stationAt": s["stationAt"], "totals": totals, "summary": summary,
                "warnings": list(dict.fromkeys(warnings)), "findings": findings, "records": records,
                "quality": state["quality"]["records"], "received": state["tests"]["received"],
                "knowledge": {
                    "status": knowledge.get("status"), "message": knowledge.get("message"),
                    "indexVersion": knowledge.get("index_version"), "channels": knowledge.get("channels"),
                    "hits": [{k: h.get(k) for k in ("chunk_id", "doc_id", "title", "version", "heading",
                            "path", "source", "line_start", "line_end", "category", "score")} for h in knowledge.get("hits", [])]}}

    async def explain(report):
        mode, text = await model.summarize(report["totals"])
        return {**report, "mode": mode, "commentary": text, "calls": calls,
                "elapsedMs": round((time.monotonic() - started) * 1000)}

    graph = StateGraph(dict)
    graph.add_node("collect", collect)
    graph.add_node("reconcile", reconcile)
    graph.add_node("consult", consult)
    graph.add_node("verify", verify)
    graph.add_node("explain", explain)
    for start, end in [(START, "collect"), ("collect", "reconcile"), ("reconcile", "consult"),
                       ("consult", "verify"), ("verify", "explain"), ("explain", END)]:
        graph.add_edge(start, end)
    report = await graph.compile().ainvoke({})
    with store.connect() as db:
        store.finish(db, task_id, "completed", "证据核验完成", report, dataset)


async def run(task_id, request):
    try:
        async with asyncio.timeout(90):
            await investigate(task_id, request)
        return
    except (TimeoutError, httpx.TimeoutException):
        message = "核对超时或工具预算已用完，未作完整判断。"
    except httpx.HTTPStatusError as exc:
        message = {404: "当前工单没有可见记录。", 422: "记录超过单次核对上限，请缩小范围。"}.get(
            exc.response.status_code, "数据源暂不可用，请稍后重试。")
    except httpx.HTTPError:
        message = "无法连接接入服务，请检查服务状态。"
    except Exception:
        message = "证据不完整或核验失败，未生成结论。"
    with store.connect() as db:
        store.finish(db, task_id, "failed", message)
