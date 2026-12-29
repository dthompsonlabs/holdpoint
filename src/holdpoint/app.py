"""The web API behind the pages."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, available_timezones

from fastapi import APIRouter, FastAPI, Path, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from holdpoint.config import Settings
from holdpoint.database import Conflict
from holdpoint.documents import Unreadable, clean, read
from holdpoint.engine import CALLS_PER_DAY, CALLS_PER_RUN, SECONDS_PER_RUN, Engine, summary, upcoming
from holdpoint.practice import COMPANY, data, monday
from holdpoint.server import build
from holdpoint.store import APPROVAL_HOURS
from holdpoint.workflows import WORKFLOWS

PathId = Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]
PlaceName = Literal["lmstudio", "ollama"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class WithModel(Input):
    place: PlaceName
    model: str = Field(min_length=1, max_length=200)


class Support(WithModel):
    customer: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=6000)


class Vendor(WithModel):
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(default="", max_length=60_000)
    file: str = Field(default="", max_length=14_000_000)
    file_name: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _one_source(self) -> Vendor:
        if not self.text and not self.file:
            raise ValueError("Add a file or paste the text")
        return self


class Example(Input):
    index: int = Field(ge=0, le=100)


class Week(Input):
    place: PlaceName | None = None
    model: str = Field(default="", max_length=200)


class Schedule(Week):
    weekday: int = Field(ge=0, le=6)
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    zone: str = Field(max_length=60)

    @field_validator("zone")
    @classmethod
    def _real_zone(cls, value: str) -> str:
        if value not in available_timezones():
            raise ValueError("choose a time zone from the list")
        return value


class Decision(Input):
    accept: bool
    hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class Change(Input):
    arguments: dict[str, Any] = Field(max_length=10)


def _describe() -> list[dict[str, Any]]:
    examples = [item | {"index": index} for index, item in enumerate(data("examples.json"))]
    return [
        {
            "id": flow.id, "name": flow.name, "about": flow.about, "action": flow.action, "action_label": flow.action_label,
            "steps": [{"name": step.name, "label": step.label, "by": step.by} for step in flow.steps],
            "examples": [{"index": item["index"], "title": item["title"]} for item in examples if item["workflow"] == flow.id],
        }
        for flow in WORKFLOWS.values()
    ]  # fmt: skip


def _document(body: Vendor) -> dict[str, Any]:
    if not body.file:
        return {"title": body.title, "text": clean(body.text), "breaks": []}
    try:
        content = read(body.file_name, base64.b64decode(body.file, validate=True))
    except binascii.Error:
        raise Conflict("The file arrived damaged. Try again.") from None
    except Unreadable as error:
        raise Conflict(str(error)) from None
    return {"title": body.title, "text": content.text, "breaks": content.breaks}


def _run_routes(api: APIRouter, engine: Engine) -> None:
    store = engine.store

    @api.get("/waiting")
    def waiting() -> list[dict[str, Any]]:
        return store.waiting()

    @api.get("/runs")
    def runs(
        state: Literal["queued", "running", "waiting", "done", "failed", "stopped"] | None = None,
        workflow: Literal["support", "vendor", "summary"] | None = None,
    ) -> list[dict[str, Any]]:
        return store.runs(state, workflow)

    @api.get("/runs/{identity}")
    def run(identity: PathId) -> dict[str, Any]:
        return store.run(identity)

    @api.get("/runs/{identity}/record.json")
    def record(identity: PathId) -> Response:
        name = {"content-disposition": f'attachment; filename="holdpoint-{identity[:8]}.json"'}
        return Response(json.dumps(store.run(identity), indent=2), media_type="application/json", headers=name)

    @api.post("/runs/support", status_code=201)
    def start_support(body: Support) -> dict[str, str]:
        given = {"customer": body.customer, "text": clean(body.text)}
        return {"id": engine.start_run("support", body.customer, given, body.place, body.model)}

    @api.post("/runs/vendor", status_code=201)
    def start_vendor(body: Vendor) -> dict[str, str]:
        return {"id": engine.start_run("vendor", body.title, _document(body), body.place, body.model)}

    @api.post("/runs/summary", status_code=201)
    def start_summary(body: Week) -> dict[str, str]:
        flow, _, title, given = summary(monday(date.today()) - timedelta(days=7))
        return {
            "id": engine.start_run(flow, title, given, body.place if body.model else None, body.model, not body.model)
        }

    @api.post("/runs/example", status_code=201)
    def start_example(body: Example) -> dict[str, str]:
        items = data("examples.json")
        if body.index >= len(items):
            raise Conflict("That example does not exist")
        item = items[body.index]
        return {"id": engine.start_run(item["workflow"], item["title"], item["input"], None, "", True)}

    @api.post("/runs/{identity}/stop", status_code=204)
    def stop(identity: PathId) -> None:
        store.stop(identity)

    @api.post("/runs/{identity}/retry", status_code=204)
    def retry(identity: PathId) -> None:
        engine.retry(identity)


def routes(engine: Engine) -> APIRouter:
    api = APIRouter()
    store = engine.store
    _run_routes(api, engine)

    @api.get("/about")
    def about() -> dict[str, Any]:
        saved = data("recordings.json")
        return {
            "company": COMPANY, "workflows": _describe(), "recorded": {key: saved[key] for key in ("model", "computer", "date")},
            "limits": {"calls_per_run": CALLS_PER_RUN, "calls_per_day": CALLS_PER_DAY, "minutes": SECONDS_PER_RUN // 60, "approval_hours": APPROVAL_HOURS},
            "zones": sorted(zone for zone in available_timezones() if "/" in zone and not zone.startswith(("Etc/", "SystemV/", "US/"))),
        }  # fmt: skip

    @api.get("/models")
    def models() -> list[dict[str, Any]]:
        return engine.models.available()

    @api.post("/holds/{identity}/decide", status_code=204)
    def decide(identity: PathId, body: Decision) -> None:
        engine.decide(identity, body.accept, body.hash)

    @api.put("/holds/{identity}")
    def change(identity: PathId, body: Change) -> dict[str, str]:
        return {"id": engine.change(identity, body.arguments)}

    @api.post("/holds/{identity}/again")
    def again(identity: PathId) -> dict[str, str]:
        return {"id": store.replace(identity)}

    @api.get("/outbox")
    def outbox() -> list[dict[str, Any]]:
        return store.outbox()

    @api.get("/schedules")
    def schedules() -> list[dict[str, Any]]:
        now = datetime.now(UTC)
        return [
            {key: item[key] for key in ("id", "weekday", "time", "zone", "model")}
            | {"next": upcoming(item["weekday"], item["time"], item["zone"], now).astimezone(UTC).isoformat()}
            for item in store.schedules()
        ]

    @api.post("/schedules", status_code=201)
    def add_schedule(body: Schedule) -> dict[str, str]:
        ZoneInfo(body.zone)
        return {
            "id": store.add_schedule(body.weekday, body.time, body.zone, body.place if body.model else None, body.model)
        }

    @api.delete("/schedules/{identity}", status_code=204)
    def remove_schedule(identity: PathId) -> None:
        store.remove_schedule(identity)

    return api


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or Settings()
    core = engine or Engine(settings)
    return build(settings, routes(core), core.start, core.close)
