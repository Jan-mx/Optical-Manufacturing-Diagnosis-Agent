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
        rows.append({"channel": channel, "metric": "insertionLoss", "sampleNo": 1, "value": value, "unit": "dB"})
    return rows


def _event(rng, *, index: int, sn: str, work_order: str, previous: UUID | None, basis: int,
           attempt: int, result: str, offline: bool, device: str = "SIM-01") -> dict:
    event_id = UUID(int=rng.getrandbits(128), version=4)
    failed_channel = 4 if result == "FAIL" else None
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
    # Same seed + same nonce = same UUIDs. The runner passes a per-run nonce so
    # reruns stay reproducible on their own but never collide with older runs.
    rng = random.Random(f"{scenario['seed']}:{nonce}")
    sn, wo = scenario["productSN"], scenario["workOrder"]
    events: list[dict] = []
    sequence = 1
    population = scenario.get("population", 1)
    current_sn = sn

    def make(*, sn: str, result: str = "PASS", offline: bool = False, device: str = "SIM-01",
             previous: UUID | None = None, basis: int = 0, attempt: int = 1):
        nonlocal sequence
        event = _event(rng, index=sequence, sn=sn, work_order=wo, previous=previous, basis=basis,
                       attempt=attempt, result=result, offline=offline, device=device)
        sequence += 1
        events.append(event)
        return event

    def pick(sn_index: int | None = None) -> dict:
        index = sn_index if sn_index is not None else rng.randrange(population)
        return by_sn[f"{sn}-{index + 1:03d}"]

    def retest(parent: dict, result: str, **kw):
        # Walk the chain to find the real server version of the parent.
        basis = parent["baseVersion"] + 1
        retested_roots.add(parent["productSN"])
        return make(sn=parent["productSN"], result=result, previous=UUID(parent["eventId"]),
                    basis=basis, attempt=parent["attemptNo"] + 1, **kw)

    def retest_chain(result: str, sn_index: int = 0):
        """Grow the chain rooted at SN-{sn_index}. First call seeds a FAIL root."""
        target = by_sn[f"{sn}-{sn_index + 1:03d}"]["productSN"]
        chain = [e for e in events if e["productSN"] == target]
        parent = chain[-1]
        if len(chain) == 1:
            parent["testResult"] = "FAIL"
            parent["channels"][3]["value"] = "1.280"
        return retest(parent, result)

    retest_cursor = 0
    retested_roots: set[str] = set()

    # Baseline: every SN gets one PASS first.
    for index in range(population):
        make(sn=f"{sn}-{index + 1:03d}")
    by_sn = {e["productSN"]: e for e in events}

    for injection in scenario["injections"]:
        kind = injection["type"]
        if kind == "retest_pass":
            retest_cursor += 1
            retest_chain("PASS", sn_index=retest_cursor % population if population > 1 else 0)
        elif kind == "retest_fail":
            retest_chain("FAIL", sn_index=0)
        elif kind == "duplicate_delivery":
            events.append({**events[-1]})  # identical replay, same UUID
        elif kind == "same_id_conflict":
            base = pick(0)
            events.append({**base, "testResult": "FAIL"})  # same UUID, different payload
        elif kind == "stale_version":
            # FAIL -> FAIL(v2) -> PASS(v3). v2 is held back and submitted after
            # v3 so v3 first arrives as an orphan, then resolves when v2 lands.
            middle = retest_chain("FAIL")
            newest = retest(middle, "PASS")
            late.add(middle["eventId"])
        elif kind == "offline_fork":
            parent = by_sn[f"{sn}-001"]
            parent["testResult"] = "FAIL"
            parent["channels"][3]["value"] = "1.280"
            retest(parent, "PASS", offline=True, device="SIM-01")
            retest(parent, "PASS", offline=True, device="SIM-02")
        elif kind == "unapproved_retest":
            parent = pick(0)
            retest(parent, "FAIL")
        elif kind == "missing_channel":
            event = pick(0)
            event["channels"] = event["channels"][: injection.get("channel", 8) - 1]
            # Keep the declared count inconsistent so intake validation sees 8 vs 7 details.
        elif kind == "withhold":
            # Withhold a whole root only once, and never one whose chain has grown.
            candidates = [root for root in by_sn.values()
                          if root["productSN"] not in retested_roots
                          and root["eventId"] not in withheld]
            if not candidates:
                raise ValueError("withhold requires an untested root that has not been withheld")
            withheld.add(rng.choice(candidates)["eventId"])
    return events


def submit_list(events: list[dict], withheld: set[str]) -> list[dict]:
    """Events that actually reach the intake API."""
    return [e for e in events if e["eventId"] not in withheld]


def load_scenario(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
