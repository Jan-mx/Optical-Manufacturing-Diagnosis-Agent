"""Tests for acceptance metrics aggregation and report rendering."""
from __future__ import annotations

import csv
import io

import pytest

from simulation.metrics import compute, render_csv, render_markdown


def _result(**overrides) -> dict:
    base = {"scenario": "A01", "passed": 4, "failed": 1, "elapsed": 2.0}
    base.update(overrides)
    return base


def test_compute_keeps_legacy_shape():
    results = [
        {"scenario": "A01", "passed": 4, "failed": 1, "elapsed": 1.0,
         "classification": "retest_only"},
        {"scenario": "A02", "passed": 5, "failed": 0, "elapsed": 2.0,
         "classification": "no_difference"},
    ]
    metrics = compute(results)
    assert metrics["scenarios"] == 2
    assert metrics["assertionsPassed"] == 9
    assert metrics["assertionsFailed"] == 1
    assert metrics["assertionAccuracy"] == 0.9
    assert metrics["scenarioAccuracy"] == 0.5
    assert metrics["classDistribution"] == {"retest_only": 1, "no_difference": 1}
    assert metrics["perScenario"][0]["id"] == "A01"
    assert metrics["perScenario"][0]["error"] is None


def test_compute_without_results_reports_null_rates():
    metrics = compute([])
    assert metrics["scenarios"] == 0
    assert metrics["assertionAccuracy"] is None
    assert metrics["scenarioAccuracy"] is None
    assert metrics["diagnosis"]["accuracy"] is None
    assert metrics["evidence"]["coverage"] is None
    assert metrics["tools"]["successRate"] is None
    assert metrics["latency"]["p95"] is None
    assert metrics["tokens"]["total"] is None
    assert metrics["cost"]["total"] is None
    assert metrics["fixtureErrors"] == 0
    assert metrics["validScenarios"] == 0


def test_compute_evidence_coverage_includes_wrong_diagnoses():
    results = [_result(diagnosisCorrect=False, confirmed=3, supported=2)]
    assert compute(results)["evidence"] == {
        "scenarios": 1, "confirmed": 3, "supported": 2, "coverage": 0.6667}


def test_compute_diagnosis_uses_valid_bool_samples():
    results = [
        _result(diagnosisCorrect=True, confirmed=3),
        _result(diagnosisCorrect=False, confirmed=2),
        _result(diagnosisCorrect=True, confirmed=1),
        _result(diagnosisCorrect=None, confirmed=9),
    ]
    assert compute(results)["diagnosis"] == {
        "scenarios": 3, "confirmed": 6, "correct": 2, "accuracy": 0.6667}


def test_compute_evidence_coverage_uses_all_confirmed_facts():
    results = [
        _result(diagnosisCorrect=True, confirmed=2, supported=2),
        _result(diagnosisCorrect=True, confirmed=1, supported=0),
        _result(diagnosisCorrect=False, confirmed=4, supported=4),
    ]
    assert compute(results)["evidence"] == {
        "scenarios": 3, "confirmed": 7, "supported": 6, "coverage": 0.8571}


def test_compute_tool_success_rate_ignores_missing_calls():
    results = [
        _result(toolCalls=4, toolSuccess=3),
        _result(toolCalls=1, toolSuccess=1),
        _result(toolCalls=0, toolSuccess=0),
    ]
    assert compute(results)["tools"] == {
        "scenarios": 3, "calls": 5, "successes": 4, "successRate": 0.8}


def test_compute_tool_metrics_without_calls_are_null():
    metrics = compute([_result()])
    assert metrics["tools"] == {
        "scenarios": 0, "calls": 0, "successes": 0, "successRate": None}


def test_compute_latency_percentiles_and_totals():
    results = [_result(elapsed=float(value)) for value in range(1, 11)]
    latency = compute(results)["latency"]
    assert latency["scenarios"] == 10
    assert latency["total"] == 55.0
    assert latency["average"] == 5.5
    assert latency["p50"] == 5.5
    assert latency["p95"] == 9.55
    assert latency["max"] == 10.0


def test_compute_latency_skips_missing_values():
    latency = compute([_result(elapsed=None), _result(elapsed=4.0)])["latency"]
    assert latency["scenarios"] == 1
    assert latency["average"] == 4.0


def test_compute_token_and_cost_totals():
    results = [
        _result(tokens=100, cost=0.5),
        _result(tokens=50, cost=0.25),
        _result(),
    ]
    metrics = compute(results)
    assert metrics["tokens"] == {"scenarios": 2, "total": 150, "average": 75.0}
    assert metrics["cost"] == {"scenarios": 2, "total": 0.75, "average": 0.375}


def test_compute_fixture_errors_are_counted_separately():
    results = [
        _result(passed=4, failed=0, diagnosisCorrect=True, confirmed=3,
                supported=3, toolCalls=4, toolSuccess=4, tokens=100, cost=0.5),
        _result(status="fixture_error", passed=0, failed=2,
                diagnosisCorrect=True, confirmed=10, supported=10,
                toolCalls=10, toolSuccess=0, tokens=999, cost=99.0,
                elapsed=99.0),
    ]
    metrics = compute(results)
    assert metrics["scenarios"] == 2
    assert metrics["validScenarios"] == 1
    assert metrics["fixtureErrors"] == 1
    assert metrics["assertionsPassed"] == 4
    assert metrics["assertionsFailed"] == 0
    assert metrics["assertionAccuracy"] == 1.0
    assert metrics["scenarioAccuracy"] == 1.0
    assert metrics["diagnosis"] == {
        "scenarios": 1, "confirmed": 3, "correct": 1, "accuracy": 1.0}
    assert metrics["evidence"] == {
        "scenarios": 1, "confirmed": 3, "supported": 3, "coverage": 1.0}
    assert metrics["tools"] == {
        "scenarios": 1, "calls": 4, "successes": 4, "successRate": 1.0}
    assert metrics["latency"]["scenarios"] == 1
    assert metrics["latency"]["total"] == 2.0
    assert metrics["tokens"]["total"] == 100
    assert metrics["cost"]["total"] == 0.5
    assert metrics["perScenario"][1]["status"] == "fixture_error"
    assert metrics["perScenario"][1]["confirmed"] == 10


def test_compute_zero_denominators_report_none():
    metrics = compute([_result(diagnosisCorrect=False, confirmed=0,
                               toolCalls=2, toolSuccess=0)])
    assert metrics["diagnosis"]["accuracy"] == 0.0
    assert metrics["evidence"]["coverage"] is None
    assert metrics["tools"]["successRate"] == 0.0


def test_compute_rejects_invalid_metric_types():
    with pytest.raises(TypeError):
        compute([_result(diagnosisCorrect="true")])
    with pytest.raises(TypeError):
        compute([_result(diagnosisCorrect=1)])
    with pytest.raises(TypeError):
        compute([_result(confirmed="3")])
    with pytest.raises(KeyError):
        compute([{key: value for key, value in _result().items()
                  if key != "scenario"}])


def test_render_markdown_keeps_legacy_report():
    metrics = compute([_result()])
    report = render_markdown(metrics, [_result()])
    assert report.startswith("# 评测报告")
    assert "- 场景数：1" in report
    assert "| A01 | 4 | 1 | 2.0 |  |" in report


def test_render_csv_reports_summary_and_rows():
    results = [_result(scenario="A01", passed=4, failed=1, elapsed=1.0,
                       diagnosisCorrect=True, confirmed=2, supported=1,
                       toolCalls=3, toolSuccess=2, tokens=120, cost=0.5)]
    rows = list(csv.reader(io.StringIO(render_csv(compute(results), results))))
    blank = rows.index([])
    summary = {row[0]: row[1] for row in rows[:blank]}
    assert summary["scenarios"] == "1"
    assert summary["assertionAccuracy"] == "0.8"
    assert summary["diagnosisAccuracy"] == "1.0"
    assert summary["evidenceCoverage"] == "0.5"
    assert summary["toolSuccessRate"] == "0.6667"
    assert summary["fixtureErrors"] == "0"
    header = rows[blank + 1]
    row = rows[blank + 2]
    assert header[0] == "scenario"
    assert row[0] == "A01"
    assert row[header.index("diagnosisCorrect")] == "TRUE"
    assert row[header.index("supported")] == "1"
    assert row[header.index("cost")] == "0.5"


def test_render_csv_neutralizes_formula_prefixes():
    results = [
        _result(scenario="=SUM(A1:A2)"),
        _result(scenario="A02", error="@IMPORT\tevil"),
        _result(scenario="A03", error="+1"),
        _result(scenario="A04", error="-1+1"),
    ]
    rows = list(csv.reader(io.StringIO(render_csv(compute(results), results))))
    assert [row[0] for row in rows[-4:]] == [
        "'=SUM(A1:A2)", "A02", "A03", "A04"]
    assert [row[-1] for row in rows[-4:]] == [
        "", "'@IMPORT\tevil", "'+1", "'-1+1"]


def test_render_csv_rejects_non_scalar_summary_values():
    with pytest.raises(TypeError):
        render_csv({"scenarios": {"nested": 1}}, [])


def test_render_csv_uses_unix_newlines():
    text = render_csv(compute([]), [])
    assert text.endswith("\n")
    assert "\r" not in text
