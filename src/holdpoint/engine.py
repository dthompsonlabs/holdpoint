"""The worker that moves runs forward one saved step at a time, and stops at every hold point."""

from __future__ import annotations

import contextlib
import hashlib
import logging
import threading
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ValidationError

from holdpoint.config import Settings
from holdpoint.database import Conflict, new_id
from holdpoint.models import ModelError, Models, Place
from holdpoint.practice import data, monday, records
from holdpoint.store import LostLease, Store
from holdpoint.workflows import ACTIONS, WORKFLOWS

CALLS_PER_RUN = 6
CALLS_PER_DAY = 300
SECONDS_PER_RUN = 900
RENEW_EVERY = 3.0
log = logging.getLogger("holdpoint")


class Stopped(Exception):
    """The run can't go on. The message is shown to the person."""


def recording_key(system: str, user: str) -> str:
    return hashlib.sha256(f"{system}\n\n{user}".encode()).hexdigest()[:24]


class Session:
    """What one run may use: its input, its finished steps, and a model that answers in a fixed shape."""

    def __init__(self, engine: Engine, run: dict[str, Any]) -> None:
        self.given: dict[str, Any] = run["input"]
        self.results = engine.store.results(run["id"])
        self._engine, self._run = engine, run

    def requests(self, before: date) -> list[Any]:
        return self._engine.store.requests(before)

    def _text(self, system: str, user: str, reply: type[BaseModel]) -> str:
        if self._run["place"] is None:
            saved = data("recordings.json")["replies"].get(recording_key(system, user))
            if saved is None:
                raise Stopped("There is no recorded AI reply for this. Choose a model on this computer to run it.")
            return str(saved["text"])
        if limit := self._engine.store.count_call(self._run["id"], self._engine.owner, CALLS_PER_RUN, CALLS_PER_DAY):
            raise Stopped(limit)
        try:
            place = cast(Place, self._run["place"])
            return self._engine.models.ask(place, self._run["model"], system, user, reply.model_json_schema()).text
        except ModelError as error:
            raise Stopped(str(error)) from None

    def ask(self, system: str, user: str, reply: type[BaseModel]) -> dict[str, Any]:
        """Two tries for a usable answer. After that a person takes over, so this returns the problem instead of failing."""
        for _ in range(2):
            try:
                return reply.model_validate_json(self._text(system, user, reply)).model_dump()
            except ValidationError:
                if self._run["place"] is None:
                    break
        return {"problem": "its answer wasn't in the right form"}


class Engine:
    def __init__(self, settings: Settings, models: Models | None = None) -> None:
        self.settings = settings
        self.store = Store(settings.data_dir)
        self.models = models or Models(settings)
        self.owner = new_id()
        self._working_on = ""
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []

    def passed(self, moment: str) -> None:
        """Called just before and after every save. Tests replace it to end the process at each of these moments."""

    # One run

    def work(self) -> bool:
        """Moves one ready run forward until it waits or ends. False when nothing was ready."""
        run = self.store.claim(self.owner)
        if run is None:
            return False
        self._working_on = run["id"]
        try:
            self._advance(run)
        except LostLease:
            pass  # stopped by the person, or taken over after this worker looked dead
        except Stopped as error:
            self._fail(run["id"], str(error))
        except Exception:
            log.exception("A run failed")
            self._fail(run["id"], "Something went wrong inside Holdpoint. Your terminal has the details.")
        finally:
            self._working_on = ""
        return True

    def _fail(self, run_id: str, reason: str) -> None:
        with contextlib.suppress(LostLease):
            self.store.fail(run_id, self.owner, reason)

    def _advance(self, run: dict[str, Any]) -> None:
        flow, run_id = WORKFLOWS[run["workflow"]], run["id"]
        if self.store.approved(run_id):
            self.passed("before action")
            self.store.act(run_id, self.owner)
            self.passed("after action")
            return
        if run["version"] != flow.version:
            raise Stopped("This workflow changed after the run began. Start a new run.")
        session, spent = Session(self, run), float(run["seconds"])
        for step in flow.steps:
            if step.name in session.results:
                continue
            if spent > SECONDS_PER_RUN:
                raise Stopped(f"This run reached its limit of {SECONDS_PER_RUN // 60} minutes")
            started = time.perf_counter()
            result = step.run(session)
            took = time.perf_counter() - started
            self.passed(f"before {step.name}")
            self.store.save_step(run_id, self.owner, step.name, result, took)
            self.passed(f"after {step.name}")
            session.results[step.name] = result
            spent += took
        arguments, notes = flow.propose(session)
        self.passed("before hold")
        self.store.hold(run_id, self.owner, flow.action, arguments, notes)
        self.passed("after hold")

    # Requests from the interface

    def start_run(
        self, workflow: str, title: str, given: dict[str, Any], place: Place | None, model: str, example: bool = False
    ) -> str:
        run_id = self.store.add_run(workflow, WORKFLOWS[workflow].version, title, given, place, model, example)
        self._wake.set()
        return str(run_id)

    def decide(self, hold_id: str, accept: bool, seen: str) -> None:
        if accept:
            hold = self.store.open_hold(hold_id)
            self._checked(hold["action"], hold["arguments"])
        self.store.decide(hold_id, accept, seen)
        self._wake.set()

    def change(self, hold_id: str, arguments: dict[str, Any]) -> str:
        return self.store.replace(hold_id, self._checked(self.store.open_hold(hold_id)["action"], arguments))

    @staticmethod
    def _checked(action: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            return ACTIONS[action].model_validate(arguments).model_dump()
        except ValidationError as error:
            first = error.errors()[0]
            field = str(first["loc"][0]) if first["loc"] else "action"
            raise Conflict(f"Fill in or fix this first: {field}") from None

    def retry(self, run_id: str) -> None:
        self.store.retry(run_id)
        self._wake.set()

    # Schedules

    def start_due(self, at: datetime | None = None) -> int:
        """Starts each schedule's latest due moment once. Moments missed while the app was closed become one run, not many."""
        at, started = at or datetime.now(UTC), 0
        for item in self.store.schedules():
            due = latest(item["weekday"], item["time"], item["zone"], at)
            if due.astimezone(UTC) <= datetime.fromisoformat(item["created_at"]):
                continue
            week = monday(due.date()) - timedelta(days=7)
            key = f"{item['id']}:{due.date().isoformat()}"
            with contextlib.suppress(Conflict):  # too many unfinished runs: this one starts once there is room
                started += bool(self.store.add_run(*summary(week), item["place"], item["model"], schedule_key=key))
        return started

    # Life cycle

    def seed(self) -> None:
        """Loads the practice records and starts the examples, which use recorded AI replies."""
        if not self.settings.samples or not self.store.once("seeded"):
            return
        today = date.today()
        self.store.add_requests(records(today))
        for item in data("examples.json"):
            if item.get("start"):
                self.start_run(item["workflow"], item["title"], item["input"], None, "", True)
        workflow, version, title, given = summary(monday(today) - timedelta(days=7))
        self.store.add_run(workflow, version, title, given, example=True)

    def start(self) -> None:
        self.seed()
        self._threads = [threading.Thread(target=target, daemon=True) for target in (self._loop, self._keep_lease)]
        for thread in self._threads:
            thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.store.expire()
                self.start_due()
                while not self._stop.is_set() and self.work():
                    pass
            except Exception:
                log.exception("The worker had a problem and will try again")
            self._wake.wait(1)
            self._wake.clear()

    def _keep_lease(self) -> None:
        while not self._stop.wait(RENEW_EVERY):
            try:
                self.store.renew(self._working_on, self.owner)
            except Exception:
                log.exception("The lease could not be renewed")

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        self.models.close()
        for thread in self._threads:
            thread.join(timeout=5)


def summary(week: date) -> tuple[str, int, str, dict[str, Any]]:
    title = f"Week of {week.strftime('%B')} {week.day}, {week.year}"
    return "summary", WORKFLOWS["summary"].version, title, {"week": week.isoformat()}


def _moment(day: date, time_text: str, zone: str) -> datetime:
    """That wall-clock time in that place. A time that clocks skip moves forward. A time that happens twice uses the first."""
    hour, minute = map(int, time_text.split(":"))
    local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=ZoneInfo(zone))
    return local.astimezone(UTC).astimezone(ZoneInfo(zone))


def latest(weekday: int, time_text: str, zone: str, at: datetime) -> datetime:
    today = at.astimezone(ZoneInfo(zone)).date()
    day = today - timedelta(days=(today.weekday() - weekday) % 7)
    due = _moment(day, time_text, zone)
    return due if due <= at else _moment(day - timedelta(days=7), time_text, zone)


def upcoming(weekday: int, time_text: str, zone: str, at: datetime) -> datetime:
    day = latest(weekday, time_text, zone, at).date() + timedelta(days=7)
    return _moment(day, time_text, zone)
