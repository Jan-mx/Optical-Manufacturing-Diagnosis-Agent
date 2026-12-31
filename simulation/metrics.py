"""Aggregate scenario results into the acceptance metrics."""
from __future__ import annotations

import csv
import io
import math
from collections import Counter

__all__ = ["compute", "render_csv", "render_markdown"]

_REQUIRED_FIELDS = ("scenario", "passed", "failed")
_SUMMARY_FIELDS = (
    "scenarios", "validScenarios", "fixtureErrors", "assertionsPassed",
    "assertionsFailed", "assertionAccuracy", "scenarioAccuracy",
    "diagnosisScenarios", "diagnosisConfirmed", "diagnosisCorrect",
    "diagnosisAccuracy", "evidenceScenarios", "confirmedFacts",
    "supportedFacts", "evidenceCoverage", "toolScenarios", "toolCalls",
    "toolSuccesses", "toolSuccessRate", "latencyScenarios", "latencyTotal",
    "latencyAverage", "latencyP50", "latencyP95", "latencyMax",
    "tokenScenarios", "tokensTotal", "tokensAverage", "costScenarios",
    "costTotal", "costAverage",
)
_CSV_ROW_FIELDS = (
    "scenario", "runId", "status", "classification", "passed", "failed",
    "elapsed", "diagnosisCorrect", "confirmed", "supported", "toolCalls",
    "toolSuccess", "tokens", "cost", "error",
)
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def compute(results: list[dict]) -> dict:
    """Return metrics plus a per-scenario breakdown. Zero denominators are null.

    Optional result inputs: status ("fixture_error" is counted separately and
    excluded from all aggregate metrics), diagnosisCorrect, confirmed,
    supported, toolCalls, toolSuccess, tokens, cost. Diagnosis accuracy uses
    one sample per valid diagnosisCorrect bool; evidence coverage uses all
    confirmed facts. Latency is in seconds.
    """
    _validate_results(results)
    valid_results = [r for r in results if r.get("status") != "fixture_error"]
    scenarios = len(results)
    valid_scenarios = len(valid_results)
    passed = sum(result["passed"] for result in valid_results)
    failed = sum(result["failed"] for result in valid_results)
    by_class = Counter(result.get("classification") for result in valid_results
                       if result.get("classification"))

    diagnosis_total = diagnosis_correct = diagnosis_scenarios = 0
    evidence_total = evidence_supported = evidence_scenarios = 0
    tool_calls = tool_successes = tool_scenarios = 0
    latency: list[int | float] = []
    tokens: list[int | float] = []
    costs: list[int | float] = []
    fixture_errors = scenarios - valid_scenarios

    for result in valid_results:
        correct = result.get("diagnosisCorrect")
        if correct is not None and not isinstance(correct, bool):
            raise TypeError("diagnosisCorrect must be bool or None")
        confirmed = _number(result.get("confirmed"))
        if isinstance(correct, bool):
            diagnosis_total += confirmed
            diagnosis_scenarios += 1
            diagnosis_correct += int(correct)
        if correct is not None:
            evidence_total += confirmed
            evidence_supported += _number(result.get("supported"))
            evidence_scenarios += 1
        if result.get("toolCalls") is not None:
            tool_scenarios += 1
            tool_calls += _number(result.get("toolCalls"))
            tool_successes += _number(result.get("toolSuccess"))
        for field, values in (("elapsed", latency), ("tokens", tokens),
                              ("cost", costs)):
            if result.get(field) is not None:
                values.append(_number(result.get(field)))
    ordered_latency = sorted(latency)
    latency_metrics = {
        "scenarios": len(ordered_latency),
        "total": _total(ordered_latency),
        "average": _mean(sum(ordered_latency), len(ordered_latency)),
        "p50": _percentile(ordered_latency, 0.50),
        "p95": _percentile(ordered_latency, 0.95),
        "max": ordered_latency[-1] if ordered_latency else None,
    }
    token_metrics = {
        "scenarios": len(tokens),
        "total": _total(tokens),
        "average": _mean(sum(tokens), len(tokens)),
    }
    cost_metrics = {
        "scenarios": len(costs),
        "total": _total(costs),
        "average": _mean(sum(costs), len(costs)),
    }
    # Each valid diagnosisCorrect bool contributes one sample; confirmed is descriptive.
    diagnosis_metrics = {
        "scenarios": diagnosis_scenarios,
        "confirmed": diagnosis_total,
        "correct": diagnosis_correct,
        "accuracy": _ratio(diagnosis_correct, diagnosis_scenarios),
    }
    evidence_metrics = {
        "scenarios": evidence_scenarios,
        "confirmed": evidence_total,
        "supported": evidence_supported,
        "coverage": _ratio(evidence_supported, evidence_total),
    }
    tool_metrics = {
        "scenarios": tool_scenarios,
        "calls": tool_calls,
        "successes": tool_successes,
        "successRate": _ratio(tool_successes, tool_calls),
    }
    scalar_metrics = {
        "scenarios": scenarios,
        "validScenarios": valid_scenarios,
        "fixtureErrors": fixture_errors,
        "assertionsPassed": passed,
        "assertionsFailed": failed,
        "assertionAccuracy": _ratio(passed, passed + failed),
        "scenarioAccuracy": _ratio(
            sum(1 for r in valid_results if r["failed"] == 0), valid_scenarios),
        "diagnosisScenarios": diagnosis_metrics["scenarios"],
        "diagnosisConfirmed": diagnosis_metrics["confirmed"],
        "diagnosisCorrect": diagnosis_metrics["correct"],
        "diagnosisAccuracy": diagnosis_metrics["accuracy"],
        "evidenceScenarios": evidence_metrics["scenarios"],
        "confirmedFacts": evidence_metrics["confirmed"],
        "supportedFacts": evidence_metrics["supported"],
        "evidenceCoverage": evidence_metrics["coverage"],
        "toolScenarios": tool_metrics["scenarios"],
        "toolCalls": tool_metrics["calls"],
        "toolSuccesses": tool_metrics["successes"],
        "toolSuccessRate": tool_metrics["successRate"],
        "latencyScenarios": latency_metrics["scenarios"],
        "latencyTotal": latency_metrics["total"],
        "latencyAverage": latency_metrics["average"],
        "latencyP50": latency_metrics["p50"],
        "latencyP95": latency_metrics["p95"],
        "latencyMax": latency_metrics["max"],
        "tokenScenarios": token_metrics["scenarios"],
        "tokensTotal": token_metrics["total"],
        "tokensAverage": token_metrics["average"],
        "costScenarios": cost_metrics["scenarios"],
        "costTotal": cost_metrics["total"],
        "costAverage": cost_metrics["average"],
    }
    return {
        **scalar_metrics,
        "classDistribution": dict(by_class),
        "diagnosis": diagnosis_metrics,
        "evidence": evidence_metrics,
        "tools": tool_metrics,
        "latency": latency_metrics,
        "tokens": token_metrics,
        "cost": cost_metrics,
        "perScenario": [
            {
                "id": result["scenario"],
                "passed": result["passed"],
                "failed": result["failed"],
                "elapsed": result.get("elapsed"),
                "error": result.get("error"),
                "runId": result.get("runId"),
                "status": result.get("status"),
                "classification": result.get("classification"),
                "diagnosisCorrect": result.get("diagnosisCorrect"),
                "confirmed": result.get("confirmed"),
                "supported": result.get("supported"),
                "toolCalls": result.get("toolCalls"),
                "toolSuccess": result.get("toolSuccess"),
                "tokens": result.get("tokens"),
                "cost": result.get("cost"),
            }
            for result in results
        ],
    }


def render_markdown(metrics: dict, results: list[dict]) -> str:
    lines = ["# 评测报告", "",
             f"- 场景数：{metrics['scenarios']}",
             f"- 断言通过：{metrics['assertionsPassed']}",
             f"- 断言失败：{metrics['assertionsFailed']}",
             f"- 断言准确率：{metrics['assertionAccuracy']}",
             f"- 场景全过率：{metrics['scenarioAccuracy']}", "",
             "| 场景 | 通过 | 失败 | 耗时(s) | 错误 |", "| --- | ---: | ---: | ---: | --- |"]
    for r in results:
        lines.append(f"| {r['scenario']} | {r['passed']} | {r['failed']} | {r.get('elapsed', '-')} | {r.get('error', '') or ''} |")
    return "\n".join(lines) + "\n"


def render_csv(summary: dict, results: list[dict]) -> str:
    """Render summary scalars and per-scenario rows as CSV.

    Cells that a spreadsheet could treat as formulas are prefixed with an
    apostrophe; LF endings keep exported reports stable across platforms.
    """
    if not isinstance(summary, dict):
        raise TypeError("summary must be a dict")
    _validate_results(results)
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["metric", "value"])
    for field in _SUMMARY_FIELDS:
        writer.writerow([field, _csv_value(summary.get(field))])
    writer.writerow([])
    writer.writerow(_CSV_ROW_FIELDS)
    for result in results:
        writer.writerow([_csv_value(result.get(field)) for field in _CSV_ROW_FIELDS])
    return output.getvalue()


def _validate_results(results: list[dict]) -> None:
    for index, result in enumerate(results):
        if not isinstance(result, dict):
            raise TypeError(f"results[{index}] must be a dict")
        for field in _REQUIRED_FIELDS:
            if field not in result:
                raise KeyError(f"results[{index}] is missing required field: {field}")


def _number(value) -> int | float:
    if value is None:
        return 0
    if isinstance(value, bool):
        raise TypeError("expected a number, got bool")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"non-finite metric value: {value}")
        return value
    raise TypeError(f"expected a number, got {type(value).__name__}")


def _ratio(numerator: int | float, denominator: int | float) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _mean(total: int | float, count: int) -> float | None:
    return round(total / count, 4) if count else None


def _total(values: list[int | float]) -> float | None:
    return round(sum(values), 4) if values else None


def _percentile(values: list[int | float], fraction: float) -> float | None:
    """Linear interpolation over an already sorted list, rounded to 4 places."""
    if not values:
        return None
    position = (len(values) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return round(values[lower], 4)
    weight = position - lower
    value = values[lower] * (1 - weight) + values[upper] * weight
    return round(value, 4)


def _csv_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"non-finite metric value: {value}")
        text = str(value)
    elif isinstance(value, str):
        text = value
    else:
        raise TypeError(f"unsupported CSV value type: {type(value).__name__}")
    if text[:1] in _FORMULA_PREFIXES:
        return "'" + text
    return text
