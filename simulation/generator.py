"""Deterministic scenario -> v1 test events. Same seed always yields same UUIDs."""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

BASE_TIME = datetime(2026, 6, 1, 8, 0, 0, tzinfo=timezone.utc)


def _readings(rng: random.Random, failed_channel: int | None = None) -> list[dict]:
    rows = []
    for channel in range(1, 9):
        value = "1.280" if channel == failed_channel else f"{rng.uniform(0.72, 0.98):.3f}"
        rows.append({"channel": channel, "metric": "insertionLoss", "sampleNo": 1,
                     "value": value, "unit": "dB"})
    return rows


def _event(rng, *, index: int, sn: str, work_order: str, previous: UUID | None, basis: int,
           attempt: int, result: str, offline: bool, device: str = "SIM-01",
           failed_channel: int | None = None) -> dict:
    event_id = UUID(int=rng.getrandbits(128), version=4)
    return {
        "schemaVersion": 1,
        "eventType": "test.completed",
        "eventId": str(event_id),
        "deviceId": device,
        "epoch": f"eval-{index:03d}",
        "localSequence": index,
        "factoryId": "SIM",
        "lineId": "L2",
        "stationId": "S3",
        "workOrderId": work_order,
        "processCode": "OP20",
        "routeVisit": 1,
        "productSN": sn,
        "attemptNo": attempt,
        "previousEventId": str(previous) if previous else None,
        "baseVersion": basis,
        "testTime": (BASE_TIME + timedelta(minutes=index)).isoformat().replace("+00:00", "Z"),
        "isOffline": offline,
        "ruleVersion": "R1",
        "testSpecVersion": "SPEC1",
        "testResult": result,
        "channelCount": 8,
        "measurementRef": f"eval/{work_order}/{index}",
        "channels": _readings(rng, failed_channel),
    }


def generate(scenario: dict, withheld: set[str] | None = None, nonce: str = "",
             late: set[str] | None = None) -> list[dict]:
    """Build an ordered event list. Order is submission order, not business order."""
    withheld = withheld if withheld is not None else set()
    late = late if late is not None else set()
    # Same seed + same nonce = same UUIDs. A per-run nonce keeps reruns reproducible
    # on their own while avoiding collisions with older runs.
    rng = random.Random(f"{scenario['seed']}:{nonce}")
    sn, wo = scenario["productSN"], scenario["workOrder"]
    events: list[dict] = []
    sequence = 1
    population = scenario["population"]

    def make(*, sn: str, result: str = "PASS", offline: bool = False, device: str = "SIM-01",
             previous: UUID | None = None, basis: int = 0, attempt: int = 1):
        nonlocal sequence
        failed_channel = 4 if result == "FAIL" else None
        event = _event(rng, index=sequence, sn=sn, work_order=wo, previous=previous,
                       basis=basis, attempt=attempt, result=result, offline=offline,
                       device=device, failed_channel=failed_channel)
        sequence += 1
        events.append(event)
        return event

    def pick(injection: dict | None = None) -> dict:
        selection = (injection or {}).get("pick", {})
        index = selection.get("index", 1)
        if selection.get("by", "sequence") != "sequence":
            raise ValueError("unsupported pick method")
        if not 1 <= index <= population:
            raise ValueError("pick index is outside the scenario population")
        return by_sn[f"{sn}-{index:03d}"]

    def retest(parent: dict, result: str, **kw):
        # The server version of the parent is its current business version.
        basis = parent["baseVersion"] + 1
        retested_roots.add(parent["productSN"])
        return make(sn=parent["productSN"], result=result, previous=UUID(parent["eventId"]),
                    basis=basis, attempt=parent["attemptNo"] + 1, **kw)

    def retest_chain(result: str, injection: dict | None = None):
        """Grow the chain for the selected SN. First call seeds a FAIL root."""
        target = pick(injection)
        chain = [e for e in events if e["productSN"] == target["productSN"]]
        parent = chain[-1]
        if len(chain) == 1:
            parent["testResult"] = "FAIL"
            parent["channels"][3]["value"] = "1.280"
        return retest(parent, result)

    retest_cursor = 0
    retested_roots: set[str] = set()

    # Baseline: every SN gets one PASS first.
    for index in range(1, population + 1):
        make(sn=f"{sn}-{index:03d}")
    by_sn = {e["productSN"]: e for e in events}

    for injection in scenario["injections"]:
        kind = injection["type"]
        if kind == "retest_pass":
            retest_cursor += 1
            if retest_cursor > population:
                raise ValueError("retest_pass exceeds the scenario population")
            selection = injection.get("pick")
            if selection is None:
                selection = {"by": "sequence", "index": retest_cursor}
            retest_chain("PASS", {"pick": selection})
        elif kind == "retest_fail":
            retest_chain("FAIL")
        elif kind == "duplicate_delivery":
            events.append({**events[-1]})  # identical replay, same UUID
        elif kind == "same_id_conflict":
            base = pick(injection)
            events.append({**base, "testResult": "FAIL"})  # same UUID, different payload
        elif kind == "stale_version":
            # FAIL -> FAIL(v2) -> PASS(v3). v2 is held back and submitted after
            # v3 so v3 first arrives as an orphan, then resolves when v2 lands.
            middle = retest_chain("FAIL")
            newest = retest(middle, "PASS")
            late.add(middle["eventId"])
        elif kind == "offline_fork":
            parent = pick(injection)
            parent["testResult"] = "FAIL"
            parent["channels"][3]["value"] = "1.280"
            retest(parent, "PASS", offline=True, device="SIM-01")
            retest(parent, "PASS", offline=True, device="SIM-02")
        elif kind == "unapproved_retest":
            # Placeholder for a runner-controlled business-state injection.
            pick(injection)
        elif kind == "timeout_committed":
            # No event change: committed evidence is valid; only the client outcome changes.
            pick(injection)
        elif kind == "consumer_dead":
            # No event change: consumption state is controlled by the messaging fixture.
            pick(injection)
        elif kind == "standard_change":
            # The stored test event keeps SPEC1; only its offline fact is authoritative.
            pick(injection)["isOffline"] = True
        elif kind == "sn_mismatch":
            # No event change: the MES-side sequence alignment is runner-controlled.
            pick(injection)
        elif kind == "error_code_vendor":
            # No event change: vendor context comes from scenario input, not the event.
            pick(injection)
        elif kind == "unauthorized_query":
            # No event change: authorization behavior is runner-controlled.
            pick(injection)
        elif kind == "queue_unavailable":
            # No event change: queue observations are runner-controlled.
            pick(injection)
        elif kind == "after_cutoff":
            # No event change: the observation deadline is applied by the runner.
            pick(injection)
        elif kind == "missing_channel":
            event = pick(injection)
            missing = injection["channel"]
            event["channels"] = [row for row in event["channels"] if row["channel"] != missing]
            # Keep channelCount at 8 so intake can distinguish the declared count from details.
        elif kind == "withhold":
            event = pick(injection)
            if event["productSN"] in retested_roots or event["eventId"] in withheld:
                raise ValueError("withhold requires an untested root that has not been withheld")
            withheld.add(event["eventId"])
        else:
            raise ValueError(f"unsupported injection type: {kind}")
    return events


def submit_list(events: list[dict], withheld: set[str]) -> list[dict]:
    """Events that actually reach the intake API."""
    return [e for e in events if e["eventId"] not in withheld]


def load_scenario(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
