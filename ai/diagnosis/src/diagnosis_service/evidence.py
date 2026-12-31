"""Read-only, per-investigation MCP tools bound to a single authorized observation."""

import json
import os
import re
from datetime import datetime, timedelta
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

DEMO = "CWDM-0808"
BASE = "http://ingestion:8080/api/v1/investigations"
ORDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
KINDS = {"pending", "unknown", "timeout_committed", "extra", "mismatch", "disputed",
         "missing_parent", "retest", "id_conflict", "review", "mes_dead_letter", "late_arrival", "standard_changed"}


async def read_api(path: str):
    token = os.environ.get("TIMELINE_TOKEN")
    if not token:
        raise RuntimeError("No service credential")
    async with httpx.AsyncClient(timeout=8, trust_env=False, follow_redirects=False) as client:
        response = await client.get(f"{BASE}/{path}", headers={"Authorization": "Bearer " + token})
        response.raise_for_status()
        if len(response.content) > 4_000_000:
            raise ValueError("Response exceeded limit")
        return response.json()


def validate_scope(source: str, order: str):
    if not ORDER.fullmatch(order) or source not in {"demo", "stale", "live"}:
        raise ValueError("Invalid scope")
    if source != "live" and order != DEMO:
        raise ValueError("Invalid demo order")


def recent(snapshot):
    at = snapshot["stationAt"]
    if not at or not snapshot["stationComplete"]:
        return False
    age = datetime.fromisoformat(snapshot["asOf"]) - datetime.fromisoformat(at)
    return timedelta(0) <= age <= timedelta(minutes=5)


class Evidence:
    def __init__(self, source, order, data):
        validate_scope(source, order)
        self.source = source
        self.order = order
        self.snapshot = s = data["snapshot"]
        self.comparison = c = data["comparison"]
        if s["workOrderId"] != order or len(s["tests"]) > 500:
            raise ValueError("Outside permitted work order or page limit")
        self.tests = {r["eventId"]: r for r in s["tests"]}
        self.mes = {r["eventId"]: r for r in s["mes"] or []}
        self.queue = {r["eventId"]: r for r in s["queue"]}
        for row in self.queue.values():
            if row.get("state") not in {"pending", "sent", "accepted", "failed", "unknown", "uploaded", "timeout", "sending", "acked", "attempted"}:
                row["state"] = "unknown"
                s["warnings"].append("UNTRUSTED_QUEUE_STATE")
        if len(self.tests) != c["tests"] or any(len(t["readings"]) != 8 for t in self.tests.values()):
            raise ValueError("Incomplete test evidence")
        if s["mes"] is None and (c["matched"] is not None or c["mesEffective"] is not None):
            raise ValueError("Missing source cannot establish counts")
        self.mcp = FastMCP("Optical evidence")
        read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

        @self.mcp.tool(annotations=read)
        def get_test_records() -> dict:
            return {"tests": len(self.tests), "received": self.count("received")}

        @self.mcp.tool(annotations=read)
        def get_station_records() -> dict:
            return {"effective": c["mesEffective"], "available": s["mes"] is not None}

        @self.mcp.tool(annotations=read)
        def get_quality_records() -> dict:
            return {"records": self.count("quality")}

        @self.mcp.tool(annotations=read)
        def get_upload_queue() -> dict:
            return {"available": recent(s), "stationAt": s["stationAt"]}

        @self.mcp.tool(annotations=read)
        def compare_production_records() -> dict:
            return {"keys": c["keys"], "retests": c["retests"], "matched": c["matched"],
                    "findings": c["findings"]}

        @self.mcp.tool(annotations=read)
        def build_event_timeline(event_id: str) -> dict:
            return self.detail(event_id)

    def count(self, field):
        value = self.snapshot[field]
        return None if value is None else len(set(value))

    def detail(self, event_id):
        key = str(UUID(event_id))
        if key not in self.tests and key not in self.mes:
            raise KeyError("Not in snapshot")
        s = self.snapshot
        return {"eventId": key, "asOf": s["asOf"], "stationAt": s["stationAt"],
                "queueFresh": recent(s), "queue": self.queue.get(key), "test": self.tests.get(key),
                "received": None if s["received"] is None else key in s["received"],
                "mes": self.mes.get(key), "mesAvailable": s["mes"] is not None,
                "quality": None if s["quality"] is None else key in s["quality"]}

    async def call(self, name, **args):
        if name == "build_event_timeline":
            self.detail(args["event_id"])
        response = await self.mcp.call_tool(name, args)
        if isinstance(response, dict):
            return response
        return json.loads(response[0].text)

    def verify(self, finding):
        detail = self.detail(finding["eventId"])
        row = detail["test"] or detail["mes"]
        kind = finding["kind"]
        if kind not in KINDS or finding["productSN"] != row["productSN"]:
            raise ValueError("Unverified evidence link")
        actual = finding.get("actualEventId")
        if actual and actual not in self.mes:
            raise ValueError("Unverified MES link")
        queue = detail["queue"] or {}
        if kind == "mes_dead_letter" and not (finding["eventId"] in (self.snapshot.get("mesRejected") or [])
                                               and detail["quality"] and not detail["mes"]):
            raise ValueError("Unverified consumer failure")
        if kind in ("late_arrival", "timeout_committed", "standard_changed") and (
                (detail["mes"] or {}).get("status") != "effective" or
                detail["mes"].get("serverVersion") != row["baseVersion"] + 1):
            raise ValueError("Missing effective MES version")
        if kind == "late_arrival" and finding["eventId"] not in (self.snapshot.get("previousMissing") or []):
            raise ValueError("Unverified late arrival")
        if kind == "standard_changed":
            change = self.snapshot.get("change") or {}
            if not (change.get("workOrderId") == self.order and change.get("from") == row["ruleVersion"]
                    and datetime.fromisoformat(row["testTime"]) < datetime.fromisoformat(change["effectiveAt"])
                    <= datetime.fromisoformat(self.snapshot["asOf"])
                    and (max(map(float, row["readings"])) > change["limit"]) != (row["testResult"] == "FAIL")):
                raise ValueError("Inconsistent rule history")
        if kind == "retest" and self.tests.get(row.get("previousEventId"), {}).get("testResult") != "FAIL":
            raise ValueError("Missing prior failure")
        if kind == "extra" and (detail["test"] or not detail["mes"]):
            raise ValueError("Unverified extra result")
        if kind == "pending" and not (detail["queueFresh"] and queue.get("state") == "pending"
                and queue.get("attempts") == 0 and detail["received"] is False
                and detail["mesAvailable"] and not detail["mes"]):
            return {**finding, "level": "L4", "kind": "unknown", "summary": "缺少有效的工位队列证据",
                    "nextStep": "请核对工位快照与接入记录。"}
        if kind == "timeout_committed" and not (queue.get("timedOut") and detail["mes"]):
            raise ValueError("Unverified timeout")
        if kind == "unknown":
            return {**finding, "level": "L4"}
        return finding
