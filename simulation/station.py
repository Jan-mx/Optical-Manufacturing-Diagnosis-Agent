"""Local simulated station. Only raw observations are visible to the read-only service."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


class Station:
    def __init__(self, order, events, folder=Path("/station")):
        self.order = order
        self.path = folder / (order + ".json")
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE queue(id TEXT PRIMARY KEY, data TEXT, attempts INT, state TEXT, timeout INT)")
        for e in events:
            self.db.execute("INSERT OR IGNORE INTO queue VALUES(?,?,0,'pending',0)",
                            (e["eventId"], json.dumps(e)))

    def record(self, eid, state, timeout=False):
        self.db.execute("UPDATE queue SET state=?, attempts=attempts+1, timeout=? WHERE id=?",
                        (state, int(timeout), eid))

    def publish(self, *, stale=False, previous=(), change=None):
        self.db.commit()
        tests, queue = [], []
        for eid, data, attempts, state, timeout in self.db.execute("SELECT * FROM queue"):
            event = json.loads(data)
            fact = {k: event[k] for k in ("eventId", "productSN", "processCode", "routeVisit",
                    "previousEventId", "baseVersion", "testResult", "testTime", "deviceId", "ruleVersion", "attemptNo")}
            tests.append(dict(fact, readings=[r["value"] for r in event["channels"]]))
            queue.append(dict(eventId=eid, attempts=attempts, state=state, timedOut=bool(timeout)))
        at = datetime.now(timezone.utc) - timedelta(minutes=10 if stale else 0)
        data = dict(order=self.order, tests=tests, queue=queue, observedAt=at.isoformat(),
                    previousMissing=list(previous), change=change)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self.path)
        return data
