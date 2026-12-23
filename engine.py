"""Ordered authentication telemetry with atomic, replay-safe batch commits."""

import asyncio
import json
import re
import sqlite3
import time
from contextlib import closing
from itertools import islice
from pathlib import Path

LIMIT = 4096
WINDOW = 300
TOKEN = re.compile(r"[a-zA-Z0-9_.:-]{1,96}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS totals(
 stream TEXT PRIMARY KEY, watermark INTEGER DEFAULT 0, accepted INTEGER DEFAULT 0,
 invalid INTEGER DEFAULT 0, duplicates INTEGER DEFAULT 0, late INTEGER DEFAULT 0,
 failures INTEGER DEFAULT 0, suppressed INTEGER DEFAULT 0, alerts INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events(
 stream TEXT, id TEXT, ts INTEGER, account TEXT, origin TEXT, outcome TEXT,
 PRIMARY KEY(stream,id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS expiry ON events(stream,ts);
CREATE INDEX IF NOT EXISTS by_account ON events(stream,account,outcome,ts,origin);
CREATE INDEX IF NOT EXISTS by_origin ON events(stream,origin,outcome,ts,account);
CREATE TABLE IF NOT EXISTS cases(
 seq INTEGER PRIMARY KEY, stream TEXT, ts INTEGER, rule TEXT, account TEXT,
 origin TEXT, failures INTEGER, breadth INTEGER, event TEXT
);
CREATE INDEX IF NOT EXISTS recent ON cases(stream,seq);
CREATE INDEX IF NOT EXISTS cooldown ON cases(stream,rule,account,ts);
"""


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA cache_size=-8192")
    return db


def init(path):
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        with db:
            db.executemany(
                "INSERT OR IGNORE INTO totals(stream) VALUES(?)", [("real",), ("demo",)]
            )


def parse(line):
    try:
        if len(line) > LIMIT:
            return None
        obj = json.loads(line.decode("utf8"))
        if type(obj) is not dict:
            return None
        ts = obj["ts"]
        if type(ts) is not int or not 0 < ts <= time.time() + 60:
            return None
        keys = [obj[k] for k in ("id", "account", "origin")]
        if not all(type(x) is str and TOKEN.fullmatch(x) for x in keys):
            return None
        if obj["outcome"] not in ("failure", "success"):
            return None
        return keys[0], ts, keys[1], keys[2], obj["outcome"]
    except (ValueError, KeyError, RecursionError):
        return None


def lines(path):
    with Path(path).open("rb") as source:
        while raw := source.readline(LIMIT + 1):
            if len(raw) > LIMIT:
                while raw and not raw.endswith(b"\n"):
                    raw = source.readline(LIMIT + 1)
                yield b""
            else:
                yield raw


def simulation(count):
    prefix = time.time_ns()
    for i in range(count):
        group, j = divmod(i, 20)
        account = f"user-{prefix}-{group}"
        origin = f"edge-{prefix}-{group}"
        if j < 8:
            if group % 2:
                origin += f"-{j % 4}"
            else:
                account += f"-{j}"
        elif j == 8:
            if group % 2:
                origin += "-0"
            else:
                account += "-0"
        elif j > 8:
            account = f"regular-{j}"
        yield json.dumps(
            dict(
                id=f"{prefix}-{i}",
                ts=int(time.time()),
                account=account,
                origin=origin,
                outcome="failure" if j < 8 else "success",
            )
        ).encode()


def correlate(db, stream, event, ts, account, origin):
    args = (stream, account, ts - WINDOW)
    n, width, matched = db.execute(
        """SELECT count(*),count(DISTINCT origin),max(origin=?)
      FROM events WHERE stream=? AND account=? AND outcome='failure' AND ts>=?""",
        (origin, *args),
    ).fetchone()
    if not matched:
        return 0, 0
    if n >= 6 and width >= 3:
        rule = "Distributed failures"
    else:
        n, width = db.execute(
            """SELECT count(*),count(DISTINCT account) FROM events
          WHERE stream=? AND origin=? AND outcome='failure' AND ts>=?""",
            (stream, origin, ts - WINDOW),
        ).fetchone()
        if width < 8:
            return 0, 0
        rule = "Account spread"
    if db.execute(
        "SELECT 1 FROM cases WHERE stream=? AND rule=? AND account=? AND ts>? LIMIT 1",
        (stream, rule, account, ts - 600),
    ).fetchone():
        return 0, 1
    db.execute(
        "INSERT INTO cases VALUES(NULL,?,?,?,?,?,?,?,?)",
        (stream, ts, rule, account, origin, n, width, event),
    )
    return 1, 0


def commit(path, stream, batch):
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        clock = db.execute(
            "SELECT watermark FROM totals WHERE stream=?", (stream,)
        ).fetchone()[0]
        accepted = invalid = duplicates = late = failures = suppressed = alerts = 0
        for row in batch:
            if row is None:
                invalid += 1
                continue
            event, ts, account, origin, outcome = row
            if ts < clock - 86400:
                late += 1
                continue
            if not db.execute(
                "INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)", (stream, *row)
            ).rowcount:
                duplicates += 1
                continue
            if ts < clock:
                db.execute(
                    "DELETE FROM events WHERE stream=? AND id=?", (stream, event)
                )
                late += 1
                continue
            clock = ts
            accepted += 1
            if outcome == "failure":
                failures += 1
            else:
                added, quiet = correlate(db, stream, event, ts, account, origin)
                alerts += added
                suppressed += quiet
        db.execute(
            "DELETE FROM events WHERE stream=? AND ts<?", (stream, clock - 86400)
        )
        db.execute(
            "DELETE FROM cases WHERE stream=? AND ts<?", (stream, clock - 30 * 86400)
        )
        db.execute(
            """UPDATE totals SET watermark=?, accepted=accepted+?, invalid=invalid+?,
          duplicates=duplicates+?, late=late+?, failures=failures+?, suppressed=suppressed+?,
          alerts=alerts+? WHERE stream=?""",
            (
                clock,
                accepted,
                invalid,
                duplicates,
                late,
                failures,
                suppressed,
                alerts,
                stream,
            ),
        )
        return dict(
            accepted=accepted,
            invalid=invalid,
            duplicates=duplicates,
            late=late,
            failures=failures,
            suppressed=suppressed,
            alerts=alerts,
        )


def snapshot(path, stream, rule="all"):
    with closing(connect(path)) as db, db:
        db.execute("BEGIN")
        totals = dict(
            db.execute("SELECT * FROM totals WHERE stream=?", (stream,)).fetchone()
        )
        rows = db.execute(
            """SELECT * FROM cases WHERE stream=? AND (?='all' OR rule=?)
             ORDER BY seq DESC LIMIT 50""",
            (stream, rule, rule),
        )
        return dict(totals=totals, cases=[dict(r) for r in rows])


async def ingest(path, source, stream, rate, progress=lambda n: None):
    await asyncio.to_thread(init, path)
    queue = asyncio.Queue(maxsize=4)
    size = min(256, max(1, rate // 4)) if rate else 256
    it = iter(source)
    result = dict(
        accepted=0, invalid=0, duplicates=0, late=0, failures=0, suppressed=0, alerts=0
    )

    async def produce():
        while True:
            batch = await asyncio.to_thread(
                lambda: [parse(x) for x in islice(it, size)]
            )
            await queue.put(batch)
            if not batch:
                break

    async def consume():
        deadline = 0
        while batch := await queue.get():
            if rate:
                await asyncio.sleep(max(0, deadline - time.monotonic()))
                deadline = time.monotonic() + len(batch) / rate
            counts = await asyncio.to_thread(commit, path, stream, batch)
            for k, v in counts.items():
                result[k] = result.get(k, 0) + v
            progress(len(batch))

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(produce())
        tasks.create_task(consume())
    return result
