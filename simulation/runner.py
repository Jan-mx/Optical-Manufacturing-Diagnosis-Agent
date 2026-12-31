"""Batch lifecycle, independent observation history, replay and durable artifacts."""
import hashlib
import json
import os
import time
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg
from jsonschema import Draft202012Validator
from psycopg.types.json import Jsonb

from .generator import load_scenario
from .metrics import compute, render_markdown, render_csv
from .replay import Replay, FixtureError
from .telemetry import emit


def scenarios():
    root = Path(os.getenv("SCENARIO_DIR", "/app/simulation/scenarios"))
    schema = Path(os.getenv("CONTRACT_DIR", "/app/contracts")) / "scenario.v1.schema.json"
    validator = Draft202012Validator(json.loads(schema.read_text(encoding="utf8")))
    cases = [load_scenario(p) for p in sorted(root.glob("*.json"))]
    for case in cases:
        validator.validate(case)
    if sorted(c["id"] for c in cases) != [f"A{i:02}" for i in range(1, 15)]:
        raise ValueError("Incomplete or duplicate core scenarios")
    return cases


def select(db, cases):
    only, retry = os.getenv("ONLY_SCENARIO"), os.getenv("RETRY_BATCH")
    catalog = {c["id"]: c for c in cases}
    if os.getenv("BLIND_SET"):
        dataset = Path("/app/simulation/ground-truth/holdout.json")
        if not dataset.exists():
            raise SystemExit("Private dataset not installed")
        rows = json.loads(dataset.read_text(encoding="utf-8"))
        if not 50 <= len(rows) <= 96 or len({r["seed"] for r in rows}) != len(rows):
            raise ValueError("Invalid holdout")
        return [dict(catalog[row["id"]], seed=row["seed"], population=row["population"],
                     blind=row["facts"]) for row in rows]
    if os.getenv("EXTENDED_SET"):
        return [dict(catalog[key], seed=72000+i, population=i//10+2)
                for i,key in enumerate(["A03","A04","A05","A06","A07","A08","A09","A10","A12","A13"]*3)]
    if retry:
        rows = db.execute("""SELECT scenario_id, seed, payload FROM eval.runs JOIN eval.run_truth USING(run_id)
            WHERE batch_id=%s AND status IN ('failed','fixture_error') ORDER BY started_at""",
                          (UUID(retry),)).fetchall()
        cases = [dict(catalog[key], seed=seed, **truth["parameters"]) for key, seed, truth in rows]
    elif only:
        ids = set(only.split(","))
        cases = [c for c in cases if c["id"] in ids]
        if len(cases) != len(ids):
            raise ValueError("Unknown scenario")
    if not cases:
        raise ValueError("No matching failures to replay")
    return cases


def execute(db, client, batch, case):
    run = str(uuid4())
    trace = uuid4().hex
    db.execute("""INSERT INTO eval.runs(run_id,batch_id,scenario_id,seed,status,trace_id)
                  VALUES (%s,%s,%s,%s,'running',%s)""", (run, batch, case["id"], case["seed"], trace))
    start = time.monotonic()
    replay = None
    result = dict(scenario=case["id"], runId=run, traceId=trace)
    try:
        replay = Replay(client, case, run)
        replay.run()
        if case.get("blind"):
            report = replay.report.get("report") or {}
            kinds = sorted(f["kind"] for f in report.get("findings", []))
            replay.check("holdout", [report.get("totals", {}).get("matched"), kinds] == case["blind"])
        passed = sum(d["ok"] for d in replay.checks)
        failed = len(replay.checks) - passed
        if not replay.checks:
            raise FixtureError("no_checks")
        result.update(status="failed" if failed else "completed", passed=passed, failed=failed,
                      details=replay.checks)
        if replay.report:
            steps = [s for s in replay.report["steps"] if s.get("tool")]
            result.update(diagnosisCorrect=not failed, toolCalls=len(steps),
                          toolSuccess=sum(s.get("status") == "ok" for s in steps),
                          confirmed=replay.audit["confirmed"], supported=replay.audit["supported"])
    except Exception as exc:
        code = str(exc) if isinstance(exc, FixtureError) else type(exc).__name__
        if isinstance(exc, httpx.HTTPStatusError):
            code += "_" + str(exc.response.status_code)
        if isinstance(exc, FixtureError):
            result.update(status="fixture_error", passed=0, failed=0, details=[], error=code)
        else:
            result.update(status="failed", passed=0, failed=1,
                          details=[{"id":"execution","ok":False}], error=code)
            if case["id"] != "A14":
                result["diagnosisCorrect"] = False
        import traceback
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        print(f"{result['status']} {case['id']} {code} at {Path(frame.filename).name}:{frame.lineno}", flush=True)
    result["elapsed"] = round(time.monotonic() - start, 3)
    with db.transaction():
        db.execute("INSERT INTO eval.injections VALUES (%s,%s)", (run, Jsonb(replay.audit if replay else {})))
        truth = replay.truth if replay else {}
        truth["parameters"] = {k:case[k] for k in ("population","blind") if k in case}
        db.execute("INSERT INTO eval.run_truth VALUES (%s,%s)", (run, Jsonb(truth)))
        db.execute("INSERT INTO eval.assertions VALUES (%s,%s)", (run, Jsonb(result["details"])))
        db.execute("""UPDATE eval.runs SET finished_at=now(), status=%s, report=%s,metrics=%s
                      WHERE run_id=%s""", (result["status"], Jsonb(replay.report if replay else {}),
                                           Jsonb(result), run))
    if replay and os.getenv("LANGFUSE_HOST"):
        try:
            emit(trace, case["id"], replay.spans, {"status":result["status"], "runId":run})
        except Exception:
            print("Trace export unavailable", flush=True)
    print(json.dumps({k:v for k,v in result.items() if k != "details"}), flush=True)
    return result


def batch_run(db):
    cases = select(db, scenarios())
    batch = str(uuid4())
    fingerprint = hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()
    group = "holdout" if any(c.get("blind") for c in cases) else "extended" if os.getenv("EXTENDED_SET") else "regression"
    dataset = group + "-" + fingerprint[:12]
    config = dict(revision=os.getenv("EVAL_REVISION", "local"), rules="R1", schema=1,
                  fingerprint=fingerprint, retryOf=os.getenv("RETRY_BATCH") or None,
                  cases=[c["id"] for c in cases])
    db.execute("INSERT INTO eval.datasets VALUES (%s,%s) ON CONFLICT DO NOTHING",
               (dataset, Jsonb({"fingerprint":fingerprint})))
    db.execute("INSERT INTO eval.batches(batch_id,dataset,config,status) VALUES (%s,%s,%s,'running')",
               (batch, dataset, Jsonb(config)))
    print("BATCH " + batch, flush=True)
    with httpx.Client(timeout=30, trust_env=False) as client:
        results = [execute(db, client, batch, case) for case in cases]
    summary = compute(results)
    summary["batchId"] = batch
    summary["fixtureErrors"] = sum(r["status"] == "fixture_error" for r in results)
    status = "fixture_error" if summary["fixtureErrors"] else "failed" if any(r["failed"] for r in results) else "completed"
    artifacts = {"json":json.dumps(dict(summary=summary, config=config, results=results), ensure_ascii=False, indent=2),
                 "md":f"Batch {batch} · {dataset}\n\n" + render_markdown(summary, results),
                 "csv":render_csv(summary, results)}
    with db.transaction():
        for fmt, body in artifacts.items():
            db.execute("INSERT INTO eval.artifacts VALUES (%s,%s,%s)", (batch, fmt, body))
        db.execute("INSERT INTO eval.metrics VALUES (%s,%s)", (batch, Jsonb(summary)))
        db.execute("UPDATE eval.batches SET status=%s,finished_at=now(),summary=%s WHERE batch_id=%s",
                   (status, Jsonb(summary), batch))
    print("SUMMARY", json.dumps({k:v for k,v in summary.items() if k != "perScenario"}, ensure_ascii=False))
    if status != "completed":
        raise SystemExit(1)


def main():
    with psycopg.connect(host=os.getenv("PGHOST","postgres"), dbname="omda_eval",
                         user=os.environ["PGUSER"], password=os.environ["PGPASSWORD"],
                         options="-c statement_timeout=15000", autocommit=True) as db:
        if not db.execute("SELECT pg_try_advisory_lock(730234916003)").fetchone()[0]:
            raise SystemExit("Another simulation batch is running")
        clear = os.getenv("CLEAR_BATCH")
        if not clear:
            return batch_run(db)
        batch = UUID(clear)
        with db.transaction():
            row = db.execute("SELECT status FROM eval.batches WHERE batch_id=%s FOR UPDATE", (batch,)).fetchone()
            if not row or row[0] == "running":
                raise SystemExit("Unknown or active batch")
            orders = db.execute("""SELECT payload->>'order' FROM eval.injections JOIN eval.runs USING(run_id)
                                   WHERE batch_id=%s""", (batch,)).fetchall()
            db.execute("DELETE FROM eval.runs WHERE batch_id=%s", (batch,))
            db.execute("DELETE FROM eval.batches WHERE batch_id=%s", (batch,))
        import re
        for (order,) in orders:
            if order and re.fullmatch(r"WO-EVAL-[A-F0-9]{16}", order):
                (Path("/station") / (order + ".json")).unlink(missing_ok=True)
        print("Cleared evaluation records and station snapshots only:", batch)


if __name__ == "__main__":
    main()
