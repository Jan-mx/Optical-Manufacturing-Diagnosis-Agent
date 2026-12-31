"""Scenario runner: generate -> inject -> diagnose -> score. Answer key stays in Postgres."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
from jsonschema import Draft202012Validator

from .generator import generate, load_scenario, submit_list
from .metrics import compute, render_markdown

INGESTION = os.getenv("INGESTION_URL", "http://ingestion:8080")
DIAGNOSIS = os.getenv("DIAGNOSIS_URL", "http://diagnosis:8080")
TOKEN = os.getenv("STATION_ONE_TOKEN", "")
TOKEN_TWO = os.getenv("STATION_TWO_TOKEN", "")
TIMELINE = os.getenv("TIMELINE_TOKEN", "")
GATEWAY = os.getenv("DIAGNOSIS_TOKEN", "")
SCENARIOS = Path(os.getenv("SCENARIO_DIR", "/app/simulation/scenarios"))
CONTRACTS = Path(os.getenv("CONTRACT_DIR", "/app/contracts"))


def _db():
    return psycopg.connect(
        host=os.getenv("PGHOST", "postgres"), dbname="omda_eval",
        user=os.getenv("PGUSER", "eval_runner"), password=os.environ["PGPASSWORD"],
        options="-c statement_timeout=15000", autocommit=True,
    )


def init_db():
    # Schema is owned by infra/postgres/eval.sql. The runner only verifies it exists.
    with _db() as conn, conn.cursor() as cur:
        cur.execute("SELECT to_regclass('eval.runs'), to_regclass('eval.ground_truth')")
        runs, truth = cur.fetchone()
        if not runs or not truth:
            raise RuntimeError("eval schema missing; run migrate with /sql/eval.sql first")


def derive_expected(scenario: dict) -> dict:
    """Compute the reference independently of generated events and service reports."""
    kinds = [i["type"] for i in scenario["injections"]]
    keys = scenario["population"] - kinds.count("withhold")
    forks = kinds.count("offline_fork")
    retests = kinds.count("retest_pass") + kinds.count("retest_fail") + 2 * kinds.count("stale_version")
    if "unapproved_retest" in kinds or forks > 1 or keys < 1:
        raise ValueError("Unsupported injection combination")
    required = ["disputed"] if forks else (["retest"] if retests else [])
    forbidden = ["pending", "unknown", "mismatch", "review"]
    if not forks:
        forbidden.append("disputed")
    return {"classification": "conflict" if forks else "no_difference",
            "totalEvents": keys + retests + 2 * forks, "effectiveKeys": keys,
            "matched": keys - forks, "requiredFindings": required, "forbiddenFindings": forbidden}


def store_truth(scenario: dict):
    """Answer key lives only in eval.ground_truth. Diagnosis has no SELECT grant."""
    payload = json.dumps({"scenarioId": scenario["id"], "classification": scenario["expected"]["classification"],
                          "assertions": _assertions(scenario)}, ensure_ascii=False)
    with _db() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO eval.ground_truth(scenario_id,payload) VALUES (%s,%s) "
                    "ON CONFLICT (scenario_id) DO UPDATE SET payload=EXCLUDED.payload",
                    (scenario["id"], payload))


def _assertions(scenario: dict) -> list[dict]:
    exp = scenario["expected"]
    out = [{"id": "count", "kind": "count", "expected": {"totalEvents": exp["totalEvents"],
            "effectiveKeys": exp["effectiveKeys"], "matched": exp.get("matched")}, "evidence": []},
           {"id": "classification", "kind": "classification", "expected": exp["classification"], "evidence": []}]
    for kind in exp.get("requiredFindings", []):
        out.append({"id": f"required:{kind}", "kind": "finding", "expected": kind, "evidence": []})
    for kind in exp.get("forbiddenFindings", []):
        out.append({"id": f"forbidden:{kind}", "kind": "finding", "expected": f"not:{kind}", "evidence": []})
    return out


def validate_scenarios() -> list[dict]:
    schema = json.loads((CONTRACTS / "scenario.v1.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    scenarios = [load_scenario(p) for p in sorted(SCENARIOS.glob("*.json"))]
    for s in scenarios:
        validator.validate(s)
        s["expected"] = derive_expected(s)
    return scenarios


def inject(client: httpx.Client, events: list[dict], expect_reject: bool = False) -> tuple[int, list[int]]:
    accepted = 0
    rejected: list[int] = []
    seen: set[str] = set()
    for event in events:
        eid = event["eventId"]
        token = TOKEN_TWO if event.get("deviceId") == "SIM-02" else TOKEN
        headers = {"Authorization": f"Bearer {token}", "X-Attempt-Id": str(uuid4()),
                   "Content-Type": "application/json"}
        r = client.post(f"{INGESTION}/api/v1/test-events", content=json.dumps(event), headers=headers)
        if r.status_code == 202:
            accepted += 1
        elif expect_reject and r.status_code == 400:
            rejected.append(r.status_code)
        elif r.status_code == 409 and eid in seen:
            rejected.append(r.status_code)  # expected for same_id_conflict
        else:
            raise RuntimeError(f"inject {eid[:8]} -> {r.status_code} {r.text[:120]}")
        seen.add(eid)
    return accepted, rejected


def wait_consumed(client: httpx.Client, events: list[dict], timeout: float = 60,
                  allow_pending: bool = False) -> bool:
    ids = list({e["eventId"] for e in events})
    deadline = time.monotonic() + timeout
    settled = ("effective", "history", "disputed", "review") + (("pending",) if allow_pending else ())
    while time.monotonic() < deadline:
        done = 0
        for eid in ids:
            r = client.get(f"{INGESTION}/api/v1/events/{eid}/timeline",
                           headers={"Authorization": f"Bearer {TIMELINE}"})
            if r.status_code == 200:
                t = r.json()
                if t.get("qms", {}).get("status") == "recorded" and \
                        t.get("mes", {}).get("status") in settled:
                    done += 1
        if done == len(ids):
            return True
        time.sleep(1)
    return False


def _session(client: httpx.Client):
    """Diagnosis API requires the gateway token and a session cookie from /scopes."""
    r = client.get(f"{DIAGNOSIS}/api/v1/scopes", headers={"X-Gateway": GATEWAY})
    r.raise_for_status()


def diagnose(client: httpx.Client, work_order: str, question: str) -> tuple[str, dict | None]:
    _session(client)
    headers = {"X-Gateway": GATEWAY, "X-OMDA-Client": "workbench", "Content-Type": "application/json"}
    r = client.post(f"{DIAGNOSIS}/api/v1/diagnoses", headers=headers,
                    json={"source": "live", "workOrderId": work_order, "question": question})
    r.raise_for_status()
    task_id = r.json()["id"]
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        s = client.get(f"{DIAGNOSIS}/api/v1/diagnoses/{task_id}/report", headers=headers)
        s.raise_for_status()
        state = s.json()
        if state["status"] != "running":
            return task_id, state.get("report")
        time.sleep(0.5)
    raise TimeoutError(f"diagnosis {task_id} did not finish")


def score(report: dict | None, truth: dict) -> dict:
    if not report:
        return {"passed": 0, "failed": len(truth["assertions"]), "details": [{"id": "report", "ok": False}]}
    findings = {f["kind"] for f in report.get("findings", [])}
    totals = report.get("totals", {})
    details, passed = [], 0
    for a in truth["assertions"]:
        ok = False
        if a["kind"] == "count":
            exp = a["expected"]
            ok = totals.get("tests") == exp["totalEvents"] and totals.get("keys") == exp["effectiveKeys"] \
                and (exp.get("matched") is None or totals.get("matched") == exp["matched"])
        elif a["kind"] == "classification":
            ok = _classify(findings, totals) == a["expected"]
        elif a["kind"] == "finding":
            kind = a["expected"].removeprefix("not:")
            ok = (kind not in findings) if a["expected"].startswith("not:") else (kind in findings)
        details.append({"id": a["id"], "ok": ok})
        passed += ok
    return {"passed": passed, "failed": len(details) - passed, "details": details}


def _classify(findings: set[str], totals: dict) -> str:
    if "disputed" in findings or "id_conflict" in findings:
        return "conflict"
    if "missing_parent" in findings:
        return "incomplete"
    if "review" in findings:
        return "review"
    if totals.get("matched") != totals.get("keys"):
        return "retest_only"
    return "no_difference"


def run_one(client: httpx.Client, scenario: dict, conn) -> dict:
    run_id = str(uuid4())
    # Isolate every run under its own work order so reruns never collide on UUIDs.
    scenario = {**scenario, "workOrder": f"{scenario['workOrder']}-{run_id[:8].upper()}"}
    withheld: set[str] = set()
    late: set[str] = set()
    events = generate(scenario, withheld, nonce=run_id, late=late)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO eval.runs(run_id,scenario_id,seed,status) VALUES (%s,%s,%s,'running')",
                    (run_id, scenario["id"], scenario["seed"]))
    started = time.monotonic()
    try:
        expect_reject = any(i["type"] == "missing_channel" for i in scenario["injections"])
        expect_conflict = any(i["type"] == "same_id_conflict" for i in scenario["injections"])
        # Late rows are submitted after the rest so the orphan successor is observed first.
        late_events = [e for e in submit_list(events, withheld) if e["eventId"] in late]
        early = [e for e in submit_list(events, withheld) if e["eventId"] not in late]
        accepted, rejected = inject(client, early, expect_reject)
        if expect_reject:
            if not rejected:
                raise RuntimeError("missing_channel was accepted but should be rejected")
            metrics = {"passed": 1, "failed": 0, "details": [{"id": "rejected_at_intake", "ok": True}]}
            with conn.cursor() as cur:
                cur.execute("UPDATE eval.runs SET finished_at=now(),status='completed',metrics=%s WHERE run_id=%s",
                            (json.dumps(metrics), run_id))
            return {"scenario": scenario["id"], "runId": run_id, "elapsed": round(time.monotonic() - started, 1), **metrics}
        if expect_conflict:
            if 409 not in rejected:
                raise RuntimeError("same_id_conflict did not produce 409")
            metrics = {"passed": 1, "failed": 0, "details": [{"id": "conflict_rejected_409", "ok": True}]}
            with conn.cursor() as cur:
                cur.execute("UPDATE eval.runs SET finished_at=now(),status='completed',metrics=%s WHERE run_id=%s",
                            (json.dumps(metrics), run_id))
            return {"scenario": scenario["id"], "runId": run_id, "elapsed": round(time.monotonic() - started, 1), **metrics}
        if not wait_consumed(client, early, allow_pending=bool(late_events)):
            raise TimeoutError("Consumers did not settle")
        if late_events:
            inject(client, late_events, expect_reject)
            if not wait_consumed(client, submit_list(events, withheld)):
                raise TimeoutError("Late events did not settle")
        question = "核对工单与 MES 数量差异，并说明原因"
        task_id, report = diagnose(client, scenario["workOrder"], question)
        with conn.cursor() as cur:
            cur.execute("SELECT payload FROM eval.ground_truth WHERE scenario_id=%s", (scenario["id"],))
            truth = cur.fetchone()[0]
        if isinstance(truth, str):
            truth = json.loads(truth)
        metrics = score(report, truth)
        status = "completed"
        classification = _classify({f["kind"] for f in (report or {}).get("findings", [])}, (report or {}).get("totals", {}))
        with conn.cursor() as cur:
            cur.execute("UPDATE eval.runs SET finished_at=now(),status=%s,report=%s,metrics=%s WHERE run_id=%s",
                        (status, json.dumps({"taskId": task_id, "report": report}, ensure_ascii=False),
                         json.dumps(metrics), run_id))
        return {"scenario": scenario["id"], "runId": run_id, "elapsed": round(time.monotonic() - started, 1),
                "classification": classification, **metrics}
    except Exception as exc:
        with conn.cursor() as cur:
            cur.execute("UPDATE eval.runs SET finished_at=now(),status='failed',metrics=%s WHERE run_id=%s",
                        (json.dumps({"failed": len(_assertions(scenario)), "error": type(exc).__name__}), run_id))
        return {"scenario": scenario["id"], "runId": run_id, "passed": 0,
                "failed": len(_assertions(scenario)), "error": str(exc)[:300]}


def main():
    init_db()
    scenarios = validate_scenarios()
    only = os.getenv("ONLY_SCENARIO")
    if only:
        scenarios = [s for s in scenarios if s["id"] == only]
    if not scenarios:
        raise ValueError("No matching scenarios")
    for s in scenarios:
        if not any(i["type"] in ("missing_channel", "same_id_conflict") for i in s["injections"]):
            store_truth(s)
    results = []
    with httpx.Client(timeout=30) as client, _db() as conn:
        for s in scenarios:
            r = run_one(client, s, conn)
            results.append(r)
            print(json.dumps(r, ensure_ascii=False), flush=True)
    total = sum(r["passed"] for r in results)
    failed = sum(r["failed"] for r in results)
    summary = compute(results)
    print(f"\nSUMMARY passed={total} failed={failed} scenarios={len(results)}")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    out_dir = Path(os.getenv("EVAL_OUT", "/tmp/eval"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "report.md").write_text(render_markdown(summary, results), encoding="utf-8")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
