"""Contract-level checks for deterministic scenario generation."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from simulation.generator import generate, submit_list

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "simulation" / "scenarios"
EVENT_SCHEMA = ROOT / "contracts" / "test-event.v1.schema.json"
SCENARIO_SCHEMA = ROOT / "contracts" / "scenario.v1.schema.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _scenario(scenario_id: str) -> dict:
    matches = sorted(SCENARIOS.glob(f"{scenario_id}-*.json"))
    assert len(matches) == 1, f"Expected one {scenario_id} scenario file"
    return _load(matches[0])


def _files() -> list[Path]:
    files = sorted(SCENARIOS.glob("*.json"))
    assert [p.name.split("-")[0] for p in files] == [f"A{i:02d}" for i in range(1, 15)]
    return files


def _validator(path: Path) -> Draft202012Validator:
    return Draft202012Validator(_load(path), format_checker=Draft202012Validator.FORMAT_CHECKER)


def test_scenario_files_match_contract():
    validator = _validator(SCENARIO_SCHEMA)
    for path in _files():
        validator.validate(_load(path))


@pytest.mark.parametrize("scenario_id,count,keys,retests,withheld_count", [
    ("A01", 100, 97, 3, 2),
    ("A02", 100, 95, 5, 0),
])
def test_count_scenarios_are_fixed(scenario_id, count, keys, retests, withheld_count):
    scenario = _scenario(scenario_id)
    withheld: set[str] = set()
    events = generate(scenario, withheld, nonce="test")

    assert len(events) == count
    assert len({e["eventId"] for e in events}) == count
    assert len({e["productSN"] for e in events}) == keys
    assert len([e for e in events if e["previousEventId"]]) == retests
    assert len(withheld) == withheld_count
    assert len(submit_list(events, withheld)) == count - withheld_count


def test_a01_targets_front_retests_and_last_withholds():
    scenario = _scenario("A01")
    withheld: set[str] = set()
    late: set[str] = set()
    events = generate(scenario, withheld, nonce="test", late=late)
    roots = [e for e in events if not e["previousEventId"]]
    retested = [e for e in events if e["previousEventId"]]

    assert {e["productSN"] for e in retested} == {
        f"{scenario['productSN']}-{i:03d}" for i in (1, 2, 3)
    }
    assert {e["productSN"] for e in roots if e["eventId"] in withheld} == {
        f"{scenario['productSN']}-{i:03d}" for i in (96, 97)
    }
    assert all(e["previousEventId"] in {r["eventId"] for r in roots} for e in retested)


def test_a02_retests_have_no_dispute():
    scenario = _scenario("A02")
    events = generate(scenario, nonce="test")
    retested = [e for e in events if e["previousEventId"]]

    assert len(retested) == 5
    assert {e["productSN"] for e in retested} == {
        f"{scenario['productSN']}-{i:03d}" for i in range(1, 6)
    }
    assert len({e["previousEventId"] for e in retested}) == 5


def test_event_fields_remain_schema_only_and_placeholder_types_do_not_extend_events():
    validator = _validator(EVENT_SCHEMA)
    required = set(_load(EVENT_SCHEMA)["required"])
    for path in _files():
        scenario = _load(path)
        withheld: set[str] = set()
        late: set[str] = set()
        events = generate(scenario, withheld, nonce="test", late=late)
        assert set(events[0]) == required
        if scenario["id"] != "A14":
            validator.validate(events[0])
        if scenario["id"] == "A09":
            assert events[0]["isOffline"] is True
            assert events[0]["testSpecVersion"] == "SPEC1"
        if scenario["id"] == "A10":
            assert len(events) == 2
        if scenario["id"] == "A11":
            assert scenario["injections"][0]["errorCode"] == "E101"
        if scenario["id"] == "A14":
            assert events[0]["channelCount"] == 8
            assert len(events[0]["channels"]) == 7
            assert {row["channel"] for row in events[0]["channels"]} == set(range(1, 8))
