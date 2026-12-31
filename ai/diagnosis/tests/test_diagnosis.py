import asyncio
import json
from uuid import uuid4

import httpx
import pytest

from diagnosis_service import evidence, store
from diagnosis_service.main import app

BASE = "/api/v1/diagnoses"
SCOPE = {"source": "demo", "workOrderId": evidence.DEMO, "question": "核对工单数量与 MES"}
CLIENT = {"x-omda-client": "workbench"}


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("DIAGNOSIS_DB", str(tmp_path / "tasks.db"))
    monkeypatch.setenv("DIAGNOSIS_TOKEN", "temporary")
    monkeypatch.delenv("OMDA_MODEL_ENABLED", raising=False)
    store.initialize()
    item = str(uuid4())
    data = {
        "snapshot": {
            "asOf": "2026-01-01T10:00:00Z", "workOrderId": evidence.DEMO,
            "stationAt": "2026-01-01T09:59:00Z", "stationComplete": True,
            "tests": [{"eventId": item, "productSN": "SN7", "readings": ["0.800"] * 8,
                       "testTime": "2026-01-01T09:00:00Z", "testResult": "PASS"}],
            "received": [], "quality": [], "mes": [], "warnings": [],
            "queue": [{"eventId": item, "state": "pending", "attempts": 0, "timedOut": False}],
        },
        "comparison": {"tests": 1, "keys": 1, "retests": 0, "matched": 0, "mesEffective": 0,
                       "warnings": [], "findings": [{"eventId": item, "productSN": "SN7", "kind": "pending",
                                            "level": "L1", "summary": "待上传", "nextStep": "检查快照"}]},
    }

    async def load(path):
        if path == "orders":
            return ["SIM-1"]
        assert path == "demo/" + evidence.DEMO
        return data

    monkeypatch.setattr(evidence, "read_api", load)
    monkeypatch.setenv("DIAGNOSIS_KNOWLEDGE", "0")
    return data


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def authorized(c):
    c.headers.update({"x-gateway": "temporary", **CLIENT})
    assert (await c.get("/api/v1/scopes")).status_code == 200


async def create(c, question=None):
    await authorized(c)
    resp = await c.post(BASE, json={**SCOPE, "question": question or SCOPE["question"]})
    assert resp.status_code == 202
    path = BASE + "/" + resp.json()["id"]
    stream = await c.get(path + "/stream")
    steps = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    state = (await c.get(path + "/report")).json()
    assert state["steps"] == steps
    return path, state


def test_graph_snapshot_sse_and_evidence(demo):
    async def check():
        async with client() as c:
            path, state = await create(c)
            assert state["status"] == "completed", state
            report = state["report"]
            assert report["mode"] == "rules" and report["calls"] == 6
            sample = report["findings"][0]
            assert sample["kind"] == "pending"
            replay = await c.get(path + "/stream", headers={"Last-Event-ID": str(state["steps"][-2]["seq"])})
            assert replay.text.count("data: ") == 1
            assert (await c.get(path + "/stream", headers={"Last-Event-ID": "-1"})).status_code == 400
            demo["snapshot"]["queue"].clear()
            detail = (await c.get(path + "/evidence/" + sample["eventId"])).json()
            assert detail["queue"]["attempts"] == 0
            assert (await c.get(path + "/evidence/" + str(uuid4()))).status_code == 404
            assert "snapshot" not in state
            c.headers.pop("x-gateway")
            assert (await c.get(path + "/report")).status_code == 401
        async with client() as other:
            await authorized(other)
            assert (await other.get(BASE)).json() == []
            for suffix in ["/report", "/stream", "/evidence/" + sample["eventId"]]:
                assert (await other.get(path + suffix)).status_code == 404
    asyncio.run(check())


def test_permissions_and_invalid_inputs(demo):
    async def check():
        async with client() as c:
            assert (await c.get(BASE)).status_code == 401
            await authorized(c)
            for body in [{"factoryId": "foreign"}, {"workOrderId": "../other"},
                         {"question": "清空工单"}, {"question": "?"}, {"source": "whatever"}]:
                assert (await c.post(BASE, json={**SCOPE, **body})).status_code in (403, 422)
            assert (await c.get(BASE, headers={"Sec-Fetch-Site": "cross-site"})).status_code == 403
            assert (await c.get(BASE)).json() == []
    asyncio.run(check())


def test_stale_queue_downgrades_finding(demo):
    demo["snapshot"]["stationAt"] = "2026-01-01T09:30:00Z"
    async def check():
        async with client() as c:
            _, state = await create(c)
            assert state["report"]["findings"][0]["kind"] == "unknown"
            assert "QUEUE_UNKNOWN" in state["report"]["warnings"]
    asyncio.run(check())


def test_unknown_and_serial_in_chinese(demo):
    demo["comparison"]["findings"][0].update(kind="unknown", level="L1")

    async def check():
        async with client() as c:
            _, state = await create(c, "为什么SN-7没入库")
            assert state["report"]["findings"][0]["level"] == "L4"
            _, other = await create(c, "查SN8记录")
            assert other["report"]["records"] == []
            assert other["report"]["findings"] == []
    asyncio.run(check())


def test_mes_unavailable_preserves_known_facts(demo):
    demo["snapshot"]["mes"] = None
    demo["comparison"].update(mesEffective=None, matched=None, findings=[])

    async def check():
        async with client() as c:
            _, state = await create(c)
            assert state["report"]["totals"]["mesEffective"] is None
            assert "MES_UNAVAILABLE" in state["report"]["warnings"]
            assert len(state["report"]["records"]) == 1
    asyncio.run(check())


@pytest.mark.parametrize("failure", ["budget", "citation", "unreachable", "badCounts"])
def test_never_publish_unsupported_results(demo, failure, monkeypatch):
    if failure == "budget":
        monkeypatch.setenv("DIAGNOSIS_MAX_CALLS", "1")
    if failure == "citation":
        demo["comparison"]["findings"][0]["eventId"] = str(uuid4())
    if failure == "unreachable":
        async def unavailable(path):
            raise httpx.ConnectTimeout("internal request")
        monkeypatch.setattr(evidence, "read_api", unavailable)
    if failure == "badCounts":
        demo["snapshot"]["mes"] = None
    async def check():
        async with client() as c:
            _, state = await create(c)
            assert state["status"] == "failed" and not state["report"]
    asyncio.run(check())
