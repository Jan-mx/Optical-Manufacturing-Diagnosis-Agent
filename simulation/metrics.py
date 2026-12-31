"""Aggregate scenario results into the four acceptance metrics."""
from __future__ import annotations

from collections import Counter


def compute(results: list[dict]) -> dict:
    """Return metrics plus a per-scenario breakdown. Zero denominators report null."""
    scenarios = len(results)
    passed = sum(r["passed"] for r in results)
    failed = sum(r["failed"] for r in results)
    by_class = Counter(r.get("classification") for r in results if r.get("classification"))
    return {
        "scenarios": scenarios,
        "assertionsPassed": passed,
        "assertionsFailed": failed,
        "assertionAccuracy": round(passed / (passed + failed), 4) if passed + failed else None,
        "scenarioAccuracy": round(sum(1 for r in results if r["failed"] == 0) / scenarios, 4) if scenarios else None,
        "classDistribution": dict(by_class),
        "perScenario": [{"id": r["scenario"], "passed": r["passed"], "failed": r["failed"],
                         "elapsed": r.get("elapsed"), "error": r.get("error")} for r in results],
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
