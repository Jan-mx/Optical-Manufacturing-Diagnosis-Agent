from simulation.replay import Replay, reference
from simulation.retrieval import score


def test_downgraded_confirmed_finding_is_not_evidence():
    replay = Replay.__new__(Replay)
    replay.truth = {"totals": {}, "findings": [("pending", "test-id")]}
    replay.checks, replay.audit = [], {}
    replay.score({"findings":[{"kind":"pending","eventId":"test-id","level":"L4"}]})
    assert {"id":"evidence.links", "ok":False} in replay.checks
    assert replay.audit == {"confirmed":1, "supported":0}


def test_no_expected_evidence_does_not_gain_a_pass():
    replay = Replay.__new__(Replay)
    replay.truth = {"totals": {}, "findings": []}
    replay.checks, replay.audit = [], {}
    replay.score({"findings":[]})
    assert all(d["id"] != "evidence.links" for d in replay.checks)
    assert replay.audit["confirmed"] == 0


def test_equal_count_different_event_cannot_match():
    station = {"tests":[{"eventId":"one","productSN":"P","previousEventId":None}],
               "queue":[{"eventId":"one","attempts":1}]}
    observed = {"observations":{"two":{"mes":{"status":"effective"}}}}
    result = reference(station, observed)
    assert result["totals"]["matched"] == 0
    assert {eid for _,eid in result["findings"]} == {"one","two"}


def test_retrieval_counts_duplicate_hits_once():
    hits = [{"chunk_id":key} for key in "abbbbc"]
    assert score(["b","c"],hits) == (0.5,0.5)
