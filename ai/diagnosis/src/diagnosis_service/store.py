import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect():
    db = sqlite3.connect(os.getenv("DIAGNOSIS_DB", "diagnosis.db"), timeout=5)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize():
    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS tasks(
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, source TEXT NOT NULL,
                workOrderId TEXT NOT NULL, question TEXT NOT NULL,
                createdAt TEXT NOT NULL, status TEXT NOT NULL,
                report TEXT, snapshot TEXT);
            CREATE INDEX IF NOT EXISTS tasks_by_owner ON tasks(owner, createdAt);
            CREATE TABLE IF NOT EXISTS steps(
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                task TEXT NOT NULL REFERENCES tasks(id), data TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS steps_by_task ON steps(task,seq);
        """)
        # One local ASGI worker owns the job loop. Never resume with a new cutoff silently.
        for row in db.execute("SELECT id FROM tasks WHERE status='running'").fetchall():
            finish(db, row["id"], "failed", "服务已重启，请重新发起核对。")


def create(owner, request):
    task_id = str(uuid4())
    with connect() as db:
        db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,'running',NULL,NULL)",
                   (task_id, owner, request.source, request.workOrderId, request.question, now()))
    return task_id


def find(owner, task_id):
    with connect() as db:
        row = db.execute("SELECT * FROM tasks WHERE id=? AND owner=?", (task_id, owner)).fetchone()
    if not row:
        raise KeyError(task_id)
    return dict(row)


def history(owner):
    with connect() as db:
        return [dict(r) for r in db.execute("""
            SELECT id,source,workOrderId,question,createdAt,status
            FROM tasks WHERE owner=? ORDER BY createdAt DESC LIMIT 40""", (owner,))]


def append(db, task_id, data):
    db.execute("INSERT INTO steps(task,data) VALUES(?,?)",
               (task_id, json.dumps({"at": now(), **data}, ensure_ascii=False)))


def step(task_id, label, tool=None, started=None, **detail):
    with connect() as db:
        append(db, task_id, {"type": "progress", "label": label, "tool": tool,
               "elapsedMs": round((time.monotonic() - started) * 1000) if started else None, **detail})


def finish(db, task_id, status, label, report=None, snapshot=None):
    db.execute("UPDATE tasks SET status=?, report=?, snapshot=? WHERE id=?",
               (status, json.dumps(report), json.dumps(snapshot), task_id))
    append(db, task_id, {"type": status, "label": label})


def events(task_id, after=0):
    with connect() as db:
        return [{"seq": r["seq"], **json.loads(r["data"])} for r in db.execute(
            "SELECT seq,data FROM steps WHERE task=? AND seq>? ORDER BY seq", (task_id, after))]
