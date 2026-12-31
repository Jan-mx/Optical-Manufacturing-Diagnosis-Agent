"""Offline labels stay local. Send only query and permitted scope to search."""
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import mean
from time import monotonic

import httpx

from .replay import API


def score(chapters, hits):
    relevant = set(chapters)
    if not relevant:
        raise ValueError("Empty relevance set")
    top = [h["chunk_id"] for h in hits[:5]]
    return (len(relevant.intersection(top)) / len(relevant),
            next((1 / i for i, key in enumerate(top, 1) if key in relevant), 0))


def main():
    data = Path("/app/simulation/ground-truth/retrieval.json").read_bytes()
    cases = json.loads(data)
    if len(cases) < 60:
        raise ValueError("Expected at least 60 private queries")
    headers = {"X-Gateway":os.environ["DIAGNOSIS_TOKEN"], "X-OMDA-Client":"workbench"}
    results, versions, channels, clarifications = [], set(), set(), 0
    start = monotonic()
    with httpx.Client(headers=headers, timeout=30, trust_env=False) as client:
        client.get(API + "/scopes").raise_for_status()
        for row in cases:
            answer = client.post(API + "/knowledge/search",
                                 json=dict(query=row["query"], **row["filters"])).raise_for_status().json()
            if answer.get("index_version"):
                versions.add(answer["index_version"])
            elif answer["status"] == "clarify":
                clarifications += 1
            else:
                raise RuntimeError("No active index")
            channels.update(answer.get("channels") or [])
            results.append(score(row["chapters"], answer.get("hits", [])))
    if len(versions) != 1 or None in versions:
        raise RuntimeError("Missing or changed index during evaluation")
    print(json.dumps(dict(dataset=sha256(data).hexdigest()[:16], queries=len(results),
                          index=versions.pop(), channels=sorted(channels), clarifications=clarifications,
                          recallAt5=mean(x for x,_ in results), mrrAt5=mean(y for _,y in results),
                          misses=[i for i,(x,_) in enumerate(results,1) if not x],
                          elapsed=round(monotonic()-start,2))))


if __name__ == "__main__":
    main()
