import asyncio
import json
import sqlite3
import time
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner
import app
import cli
import engine


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.db"
    engine.init(path)
    return path


def spread():
    return [(str(i), 100, f"a{i}", "gateway", "failure") for i in range(8)]


def success(ts=101, origin="gateway"):
    return (f"ok{ts}", ts, "a0", origin, "success")


@pytest.mark.parametrize(
    "ts,origin,expected", [(400, "gateway", 1), (401, "gateway", 0), (101, "other", 0)]
)
def test_window_and_link(db, ts, origin, expected):
    assert (
        engine.commit(db, "real", spread() + [success(ts, origin)])["alerts"]
        == expected
    )


def test_duplicate_and_order(db):
    rows = spread() + [success()]
    engine.commit(db, "real", rows)
    result = engine.commit(db, "real", rows + [("fresh", 99, "a", "b", "success")])
    assert (result["duplicates"], result["late"], result["alerts"]) == (9, 1, 0)
    assert engine.snapshot(db, "demo")["totals"]["accepted"] == 0


def test_quiet_period(db):
    result = engine.commit(db, "real", spread() + [success(), success(102)])
    assert (result["alerts"], result["suppressed"]) == (1, 1)
    assert (
        engine.commit(
            db,
            "real",
            [(i + "b", 700, a, o, v) for i, t, a, o, v in spread()] + [success(701)],
        )["alerts"]
        == 1
    )


def test_atomic_rollback(db):
    with pytest.raises(ValueError):
        engine.commit(db, "real", spread() + [("bad",)])
    assert engine.commit(db, "real", spread())["accepted"] == 8


def test_expiration(db):
    engine.commit(db, "real", spread() + [success(), success(31 * 86400)])
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 1
    assert not engine.snapshot(db, "real")["cases"]


def test_demo(db):
    result = asyncio.run(engine.ingest(db, engine.simulation(400), "demo", 0))
    assert result["alerts"] == 20
    assert {c["rule"] for c in engine.snapshot(db, "demo")["cases"]} == {
        "Distributed failures",
        "Account spread",
    }


def test_parser():
    valid = dict(id="a", account="u", origin="o", outcome="failure", ts=123)
    for change in [
        dict(ts=True),
        dict(ts=int(time.time()) + 1000),
        dict(id="<x>"),
        dict(outcome="login"),
        dict(origin=[]),
    ]:
        assert engine.parse(json.dumps(valid | change).encode()) is None
    assert engine.parse(b"\xff") is None


def test_file_cli(db, tmp_path):
    path = tmp_path / "log.jsonl"
    path.write_bytes(b"x" * 20000 + b"\n" + b"\n".join(engine.simulation(20)))
    run = CliRunner().invoke(
        cli.cli,
        ["ingest", "--file", str(path), "--db", str(db), "--json", "--rate", "0"],
    )
    assert run.exit_code == 2
    counts = json.loads(run.stdout)
    assert (counts["accepted"], counts["invalid"], counts["alerts"]) == (20, 1, 1)


def test_dashboard(db, monkeypatch):
    monkeypatch.setattr(app, "DB", db)
    with TestClient(app.app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/report?stream=unknown").status_code == 422
        engine.commit(db, "real", spread() + [success()])
        page = client.get("/")
        assert "gateway" in page.text and page.headers["cache-control"] == "no-store"
        partial = client.get(
            "/?rule=Distributed%20failures", headers={"HX-Request": "true"}
        )
        assert "<html" not in partial.text and "No matching cases" in partial.text
        assert client.get("/api/report").json()["cases"][0]["breadth"] == 8


def test_empty_and_nonqualifying(db):
    assert asyncio.run(engine.ingest(db, [], "real", 100))["accepted"] == 0
    assert engine.commit(db, "real", spread()[:7] + [success()])["alerts"] == 0


def test_precedence(db):
    rows = spread() + [(f"add{i}", 100, "a0", f"edge{i}", "failure") for i in range(5)]
    assert engine.commit(db, "real", rows + [success()])["alerts"] == 1
    assert engine.snapshot(db, "real")["cases"][0]["rule"] == "Distributed failures"
