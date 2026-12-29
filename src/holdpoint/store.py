"""What is saved, and the rules for changing it. Every change of state happens here, inside one transaction."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from holdpoint.database import Conflict, Database, NotFound, new_id, now

APPROVAL_HOURS = 24
LEASE_SECONDS = 10
MAX_WAITING_RUNS = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS run (
  id TEXT PRIMARY KEY, workflow TEXT NOT NULL, version INTEGER NOT NULL, title TEXT NOT NULL, input TEXT NOT NULL,
  place TEXT, model TEXT NOT NULL DEFAULT '', example INTEGER NOT NULL DEFAULT 0, schedule_key TEXT UNIQUE,
  state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','running','waiting','done','failed','stopped')),
  reason TEXT NOT NULL DEFAULT '', calls INTEGER NOT NULL DEFAULT 0, seconds REAL NOT NULL DEFAULT 0,
  owner TEXT, lease_until TEXT, created_at TEXT NOT NULL, finished_at TEXT
);
CREATE INDEX IF NOT EXISTS run_state ON run (state, created_at);
CREATE TABLE IF NOT EXISTS step (
  run_id TEXT NOT NULL REFERENCES run ON DELETE CASCADE, name TEXT NOT NULL, result TEXT NOT NULL,
  seconds REAL NOT NULL, finished_at TEXT NOT NULL, PRIMARY KEY (run_id, name)
);
CREATE TABLE IF NOT EXISTS hold (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES run ON DELETE CASCADE, action TEXT NOT NULL,
  arguments TEXT NOT NULL, hash TEXT NOT NULL, notes TEXT NOT NULL, changed INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting','approved','refused','expired','replaced','stopped')),
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_hold ON hold (run_id) WHERE state IN ('waiting','approved');
CREATE TABLE IF NOT EXISTS decision (
  hold_id TEXT PRIMARY KEY REFERENCES hold ON DELETE CASCADE, accept INTEGER NOT NULL, hash TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS receipt (
  key TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES run, hold_id TEXT NOT NULL REFERENCES hold, hash TEXT NOT NULL,
  action TEXT NOT NULL, arguments TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS request (
  id TEXT PRIMARY KEY, topic TEXT NOT NULL, opened_on TEXT NOT NULL, closed_on TEXT, run_id TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS schedule (
  id TEXT PRIMARY KEY, weekday INTEGER NOT NULL, time TEXT NOT NULL, zone TEXT NOT NULL, place TEXT, model TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, run_id TEXT NOT NULL REFERENCES run ON DELETE CASCADE, event TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_run ON audit (run_id);
CREATE TABLE IF NOT EXISTS call (id INTEGER PRIMARY KEY, day TEXT NOT NULL, run_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mark (name TEXT PRIMARY KEY);
"""


class LostLease(Exception):
    """Another worker owns this run now, so this one must stop touching it."""


def fingerprint(run_id: str, action: str, arguments: dict[str, Any]) -> str:
    """The same run, action and arguments always give the same hash. Any difference gives another."""
    text = json.dumps([run_id, action, arguments], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def later(seconds: float) -> str:
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def _log(db: sqlite3.Connection, run_id: str, event: str, detail: str = "") -> None:
    db.execute("INSERT INTO audit (at, run_id, event, detail) VALUES (?, ?, ?, ?)", (now(), run_id, event, detail))


def _run(db: sqlite3.Connection, run_id: str) -> sqlite3.Row:
    row: sqlite3.Row | None = db.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise NotFound("That run does not exist")
    return row


class Store:
    def __init__(self, folder: Path) -> None:
        self.db = Database(folder, SCHEMA)

    # Runs

    def add_run(
        self, workflow: str, version: int, title: str, given: dict[str, Any], place: str | None = None, model: str = "",
        example: bool = False, schedule_key: str | None = None,
    ) -> str | None:  # fmt: skip
        """Returns None when this scheduled moment already has its run."""
        run_id = new_id()
        with self.db.connect(write=True) as db:
            if schedule_key and db.execute("SELECT 1 FROM run WHERE schedule_key = ?", (schedule_key,)).fetchone():
                return None
            waiting = db.execute("SELECT count(*) FROM run WHERE state IN ('queued','running','waiting')").fetchone()[0]
            if waiting >= MAX_WAITING_RUNS:
                raise Conflict(f"{MAX_WAITING_RUNS} runs are unfinished. Decide on some before starting more.")
            db.execute(
                "INSERT INTO run (id, workflow, version, title, input, place, model, example, schedule_key, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, workflow, version, title, json.dumps(given), place, model, int(example), schedule_key, now()),
            )
            _log(db, run_id, "Started", "By schedule" if schedule_key else "")
        return run_id

    def claim(self, owner: str) -> dict[str, Any] | None:
        """Takes the oldest run that is ready, or one whose worker stopped renewing its lease."""
        with self.db.connect(write=True) as db:
            row = db.execute(
                "SELECT * FROM run WHERE state = 'queued' OR (state = 'running' AND lease_until < ?) ORDER BY created_at, rowid LIMIT 1",
                (now(),),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE run SET state = 'running', owner = ?, lease_until = ? WHERE id = ?",
                (owner, later(LEASE_SECONDS), row["id"]),
            )
            if row["state"] == "running":
                _log(db, row["id"], "Continued after an interruption")
            return dict(row) | {"input": json.loads(row["input"])}

    def renew(self, run_id: str, owner: str) -> None:
        with self.db.connect(write=True) as db:
            db.execute(
                "UPDATE run SET lease_until = ? WHERE id = ? AND state = 'running' AND owner = ?",
                (later(LEASE_SECONDS), run_id, owner),
            )

    @staticmethod
    def _owned(db: sqlite3.Connection, run_id: str, owner: str) -> None:
        if not db.execute(
            "SELECT 1 FROM run WHERE id = ? AND owner = ? AND state = 'running'", (run_id, owner)
        ).fetchone():
            raise LostLease

    def results(self, run_id: str) -> dict[str, dict[str, Any]]:
        with self.db.connect() as db:
            return {
                row["name"]: json.loads(row["result"])
                for row in db.execute("SELECT name, result FROM step WHERE run_id = ? ORDER BY rowid", (run_id,))
            }

    def save_step(self, run_id: str, owner: str, name: str, result: dict[str, Any], seconds: float) -> None:
        with self.db.connect(write=True) as db:
            self._owned(db, run_id, owner)
            db.execute(
                "INSERT INTO step (run_id, name, result, seconds, finished_at) VALUES (?, ?, ?, ?, ?)",
                (run_id, name, json.dumps(result), seconds, now()),
            )
            db.execute("UPDATE run SET seconds = seconds + ? WHERE id = ?", (seconds, run_id))

    def count_call(self, run_id: str, owner: str, per_run: int, per_day: int) -> str:
        """Counts a model call before it is made, so a crash can't hide one. Returns a reason when a limit is reached."""
        day = now()[:10]
        with self.db.connect(write=True) as db:
            self._owned(db, run_id, owner)
            if _run(db, run_id)["calls"] >= per_run:
                return f"This run reached its limit of {per_run} AI calls"
            if db.execute("SELECT count(*) FROM call WHERE day = ?", (day,)).fetchone()[0] >= per_day:
                return f"Today's limit of {per_day} AI calls was reached"
            db.execute("UPDATE run SET calls = calls + 1 WHERE id = ?", (run_id,))
            db.execute("INSERT INTO call (day, run_id) VALUES (?, ?)", (day, run_id))
        return ""

    def fail(self, run_id: str, owner: str, reason: str) -> None:
        with self.db.connect(write=True) as db:
            self._owned(db, run_id, owner)
            db.execute(
                "UPDATE run SET state = 'failed', reason = ?, finished_at = ?, owner = NULL WHERE id = ?",
                (reason, now(), run_id),
            )
            _log(db, run_id, "Failed", reason)

    def retry(self, run_id: str) -> None:
        with self.db.connect(write=True) as db:
            if _run(db, run_id)["state"] != "failed":
                raise Conflict("Only a failed run can be tried again")
            db.execute(
                "UPDATE run SET state = 'queued', reason = '', calls = 0, seconds = 0, finished_at = NULL WHERE id = ?",
                (run_id,),
            )
            _log(db, run_id, "Tried again", "Finished steps are kept")

    def stop(self, run_id: str) -> None:
        with self.db.connect(write=True) as db:
            row = _run(db, run_id)
            if row["state"] not in {"queued", "running", "waiting"}:
                raise Conflict("That run has already finished")
            self._finish(db, run_id, "stopped", "You stopped it")
            db.execute(
                "UPDATE hold SET state = 'stopped' WHERE run_id = ? AND state IN ('waiting','approved')", (run_id,)
            )

    @staticmethod
    def _finish(db: sqlite3.Connection, run_id: str, state: str, reason: str) -> None:
        db.execute(
            "UPDATE run SET state = ?, reason = ?, finished_at = ?, owner = NULL WHERE id = ?",
            (state, reason, now(), run_id),
        )
        _log(db, run_id, "Finished" if state == "done" else "Stopped", reason)

    # Hold points

    def hold(
        self, run_id: str, owner: str, action: str, arguments: dict[str, Any], notes: list[dict[str, str]]
    ) -> None:
        with self.db.connect(write=True) as db:
            self._owned(db, run_id, owner)
            self._add_hold(db, run_id, action, arguments, notes, False)
            db.execute("UPDATE run SET state = 'waiting', owner = NULL WHERE id = ?", (run_id,))
            _log(db, run_id, "Stopped at the hold point", "Waiting for you")

    @staticmethod
    def _add_hold(
        db: sqlite3.Connection,
        run_id: str,
        action: str,
        arguments: dict[str, Any],
        notes: list[dict[str, str]],
        changed: bool,
    ) -> str:
        identity = new_id()
        db.execute(
            "INSERT INTO hold (id, run_id, action, arguments, hash, notes, changed, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (identity, run_id, action, json.dumps(arguments), fingerprint(run_id, action, arguments), json.dumps(notes), int(changed),
             now(), later(APPROVAL_HOURS * 3600)),
        )  # fmt: skip
        return identity

    @staticmethod
    def _hold(db: sqlite3.Connection, hold_id: str) -> sqlite3.Row:
        row: sqlite3.Row | None = db.execute("SELECT * FROM hold WHERE id = ?", (hold_id,)).fetchone()
        if row is None:
            raise NotFound("That request for approval does not exist")
        return row

    def open_hold(self, hold_id: str) -> dict[str, Any]:
        with self.db.connect() as db:
            row = self._hold(db, hold_id)
            return dict(row) | {"arguments": json.loads(row["arguments"])}

    def expire(self) -> None:
        with self.db.connect(write=True) as db:
            for row in db.execute(
                "SELECT id, run_id FROM hold WHERE state = 'waiting' AND expires_at <= ?", (now(),)
            ).fetchall():
                db.execute("UPDATE hold SET state = 'expired' WHERE id = ?", (row["id"],))
                _log(db, row["run_id"], "Request for approval expired", f"No answer in {APPROVAL_HOURS} hours")

    def decide(self, hold_id: str, accept: bool, seen: str) -> None:
        """One decision counts. It must name the exact action that was on the screen."""
        with self.db.connect(write=True) as db:
            row = self._hold(db, hold_id)
            if row["state"] != "waiting":
                raise Conflict("This was already decided, changed or stopped. Look at it again.")
            if row["expires_at"] <= now():
                raise Conflict("This request expired. Ask again to see the action as it is now.")
            actual = fingerprint(row["run_id"], row["action"], json.loads(row["arguments"]))
            if seen != row["hash"] or actual != row["hash"]:
                raise Conflict("The action isn't the one you were shown, so nothing was done. Look at it again.")
            db.execute(
                "INSERT INTO decision (hold_id, accept, hash, at) VALUES (?, ?, ?, ?)",
                (hold_id, int(accept), seen, now()),
            )
            db.execute("UPDATE hold SET state = ? WHERE id = ?", ("approved" if accept else "refused", hold_id))
            if accept:
                db.execute("UPDATE run SET state = 'queued' WHERE id = ?", (row["run_id"],))
                _log(db, row["run_id"], "You approved the action", seen[:12])
            else:
                _log(db, row["run_id"], "You refused the action", seen[:12])
                self._finish(db, row["run_id"], "stopped", "You refused the action")

    def replace(self, hold_id: str, arguments: dict[str, Any] | None = None) -> str:
        """Changed details, or a request that ran out of time, always need a new approval."""
        with self.db.connect(write=True) as db:
            row = self._hold(db, hold_id)
            newest = db.execute(
                "SELECT id FROM hold WHERE run_id = ? ORDER BY rowid DESC LIMIT 1", (row["run_id"],)
            ).fetchone()["id"]
            if (
                _run(db, row["run_id"])["state"] != "waiting"
                or row["state"] not in {"waiting", "expired"}
                or newest != hold_id
            ):
                raise Conflict("This was already decided, changed or stopped. Look at it again.")
            if row["state"] == "waiting":
                db.execute("UPDATE hold SET state = 'replaced' WHERE id = ?", (hold_id,))
            changed, notes = bool(row["changed"]), json.loads(row["notes"])
            if arguments is not None and arguments != json.loads(row["arguments"]):
                changed, notes = (
                    True,
                    [{"tone": "warn", "text": "You changed this after the checks ran, so read it through once more"}],
                )
            _log(
                db,
                row["run_id"],
                "You changed the action" if arguments is not None else "Asked again",
                "It needs a new approval",
            )
            return self._add_hold(
                db,
                row["run_id"],
                row["action"],
                arguments or json.loads(row["arguments"]),
                notes,
                changed,
            )

    # The action

    def approved(self, run_id: str) -> dict[str, Any] | None:
        with self.db.connect() as db:
            row = db.execute("SELECT * FROM hold WHERE run_id = ? AND state = 'approved'", (run_id,)).fetchone()
            return dict(row) | {"arguments": json.loads(row["arguments"])} if row else None

    def act(self, run_id: str, owner: str) -> None:
        """Does the approved action once. The action, its receipt and the end of the run are saved together or not at all."""
        with self.db.connect(write=True) as db:
            self._owned(db, run_id, owner)
            row = db.execute(
                "SELECT h.*, d.hash AS agreed, d.at AS agreed_at FROM hold h JOIN decision d ON d.hold_id = h.id AND d.accept = 1 "
                "WHERE h.run_id = ? AND h.state = 'approved'",
                (run_id,),
            ).fetchone()
            arguments = json.loads(row["arguments"]) if row else {}
            if row is None or fingerprint(run_id, row["action"], arguments) != row["agreed"]:
                self._finish(db, run_id, "failed", "The action doesn't match its approval, so nothing was done")
                return
            if datetime.fromisoformat(row["agreed_at"]) + timedelta(hours=APPROVAL_HOURS) <= datetime.now(UTC):
                db.execute("UPDATE hold SET state = 'expired' WHERE id = ?", (row["id"],))
                db.execute("UPDATE run SET state = 'waiting', owner = NULL WHERE id = ?", (run_id,))
                _log(db, run_id, "The approval was too old to use", "Nothing was done")
                return
            key = f"{run_id}:{row['action']}"
            added = db.execute(
                "INSERT INTO receipt (key, run_id, hold_id, hash, action, arguments, at) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                (key, run_id, row["id"], row["agreed"], row["action"], row["arguments"], now()),
            ).rowcount
            if added and row["action"] == "create_ticket":
                db.execute(
                    "INSERT INTO request (id, topic, opened_on, run_id) VALUES (?, ?, ?, ?)",
                    (new_id(), arguments["topic"], now()[:10], run_id),
                )
            self._finish(db, run_id, "done", "")

    # Reading

    def runs(self, state: str | None = None, workflow: str | None = None) -> list[dict[str, Any]]:
        with self.db.connect() as db:
            rows = db.execute(
                "SELECT id, workflow, title, model, place, example, state, reason, seconds, created_at, finished_at, schedule_key IS NOT NULL AS scheduled "
                "FROM run WHERE (? IS NULL OR state = ?) AND (? IS NULL OR workflow = ?) ORDER BY created_at DESC, rowid DESC LIMIT 200",
                (state, state, workflow, workflow),
            )
            return [dict(row) for row in rows]

    def run(self, run_id: str) -> dict[str, Any]:
        with self.db.connect() as db:
            row = dict(_run(db, run_id))
            steps = [
                dict(item) | {"result": json.loads(item["result"])}
                for item in db.execute(
                    "SELECT name, result, seconds, finished_at FROM step WHERE run_id = ? ORDER BY rowid", (run_id,)
                )
            ]
            hold = db.execute("SELECT * FROM hold WHERE run_id = ? ORDER BY rowid DESC LIMIT 1", (run_id,)).fetchone()
            audit = [
                dict(item)
                for item in db.execute("SELECT at, event, detail FROM audit WHERE run_id = ? ORDER BY id", (run_id,))
            ]
            receipt = db.execute("SELECT key, hash, at FROM receipt WHERE run_id = ?", (run_id,)).fetchone()
        for private in ("owner", "lease_until", "schedule_key"):
            row.pop(private)
        shown = (
            dict(hold) | {"arguments": json.loads(hold["arguments"]), "notes": json.loads(hold["notes"])}
            if hold
            else None
        )
        return row | {
            "input": json.loads(row["input"]), "steps": steps, "hold": shown, "audit": audit, "receipt": dict(receipt) if receipt else None,
        }  # fmt: skip

    def waiting(self) -> list[dict[str, Any]]:
        with self.db.connect() as db:
            rows = db.execute(
                "SELECT r.id, r.workflow, r.title, r.example, h.action, h.state, h.created_at, h.expires_at, h.notes FROM run r "
                "JOIN hold h ON h.rowid = (SELECT max(rowid) FROM hold WHERE run_id = r.id) "
                "WHERE r.state = 'waiting' ORDER BY r.created_at, r.rowid"
            )
            return [dict(row) | {"notes": json.loads(row["notes"])} for row in rows]

    def outbox(self) -> list[dict[str, Any]]:
        with self.db.connect() as db:
            rows = db.execute(
                "SELECT r.key, r.run_id, r.hash, r.action, r.arguments, r.at, d.at AS approved_at, h.changed, run.title, run.workflow, run.example "
                "FROM receipt r JOIN decision d ON d.hold_id = r.hold_id JOIN hold h ON h.id = r.hold_id JOIN run ON run.id = r.run_id "
                "ORDER BY r.at DESC, r.rowid DESC LIMIT 200"
            )
            return [dict(row) | {"arguments": json.loads(row["arguments"])} for row in rows]

    # Practice records and schedules

    def once(self, name: str) -> bool:
        """True the first time it is asked about a name."""
        with self.db.connect(write=True) as db:
            return bool(db.execute("INSERT INTO mark (name) VALUES (?) ON CONFLICT DO NOTHING", (name,)).rowcount)

    def add_requests(self, rows: list[tuple[str, date, date | None]]) -> None:
        with self.db.connect(write=True) as db:
            db.executemany(
                "INSERT INTO request (id, topic, opened_on, closed_on) VALUES (?, ?, ?, ?)",
                [
                    (new_id(), topic, opened.isoformat(), closed.isoformat() if closed else None)
                    for topic, opened, closed in rows
                ],
            )

    def requests(self, before: date) -> list[sqlite3.Row]:
        with self.db.connect() as db:
            return db.execute(
                "SELECT topic, opened_on, closed_on FROM request WHERE opened_on < ?", (before.isoformat(),)
            ).fetchall()

    def add_schedule(self, weekday: int, time: str, zone: str, place: str | None, model: str) -> str:
        identity = new_id()
        with self.db.connect(write=True) as db:
            if db.execute("SELECT count(*) FROM schedule").fetchone()[0] >= 20:
                raise Conflict("There can be 20 schedules. Remove one first.")
            db.execute(
                "INSERT INTO schedule VALUES (?, ?, ?, ?, ?, ?, ?)",
                (identity, weekday, time, zone, place, model, now()),
            )
        return identity

    def schedules(self) -> list[dict[str, Any]]:
        with self.db.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM schedule ORDER BY weekday, time")]

    def remove_schedule(self, identity: str) -> None:
        with self.db.connect(write=True) as db:
            if not db.execute("DELETE FROM schedule WHERE id = ?", (identity,)).rowcount:
                raise NotFound("That schedule does not exist")
