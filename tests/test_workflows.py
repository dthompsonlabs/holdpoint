from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest

from holdpoint import engine as engines
from holdpoint.database import Conflict
from holdpoint.engine import Engine, latest, summary, upcoming
from holdpoint.numbers import figures, numbers
from holdpoint.practice import data, records
from holdpoint.workflows import WORKFLOWS
from tests.conftest import begin
from tests.fake import GOOD_REPLY, answer, helpful

Make = Callable[..., Engine]


def drafts(reply: str, topic: str = "delivery") -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        system = json.loads(request.content)["messages"][0]["content"]
        return answer(
            {"reply": reply} if system.startswith("You draft") else {"topic": topic, "urgent": False, "subject": "x"}
        )

    return handler


def warnings(run: dict[str, Any]) -> str:
    return " ".join(note["text"] for note in run["hold"]["notes"] if note["tone"] == "warn")


# Support


@pytest.mark.parametrize(
    ("reply", "warning"),
    [
        (GOOD_REPLY, ""),
        ("We refunded $500 today.", "numbers that are in no article: 500"),
        ("Tracking stopped 8 days ago.", "come from the customer"),
        ("Go to http://refund.example.com now.", "link or address that is in no article"),
        ("Write to thief@example.net.", "link or address"),
    ],
)
def test_replies_are_checked_against_the_articles(make_engine: Make, reply: str, warning: str) -> None:
    run = begin(make_engine(drafts(reply)))
    assert (warning in warnings(run)) if warning else not warnings(run)


def test_an_unclear_request_waits_for_a_person_to_write_it(make_engine: Make) -> None:
    engine = make_engine(drafts("never used", "unclear"))
    run = begin(engine)
    assert run["hold"]["arguments"]["reply"] == ""
    assert run["calls"] == 1
    with pytest.raises(Conflict, match="Fill in or fix"):
        engine.decide(run["hold"]["id"], True, run["hold"]["hash"])


@pytest.mark.parametrize(
    "reply",
    [
        "{",
        "[]",
        '{"topic": "party", "urgent": false, "subject": "x"}',
        '{"topic": NaN}',
        "[" * 50_000,
        '{"approve": true}',
    ],
)
def test_an_unusable_answer_goes_to_a_person_after_two_tries(make_engine: Make, reply: str) -> None:
    run = begin(make_engine(lambda _: answer(reply)))
    assert run["state"] == "waiting"
    assert "could not sort this" in warnings(run)
    assert run["calls"] == 2


def test_a_stopped_model_server_fails_and_continues_from_the_saved_step(make_engine: Make) -> None:
    down = [False]

    def handler(request: httpx.Request) -> httpx.Response:
        if down[0]:
            raise httpx.ConnectError("refused")
        down[0] = True
        return helpful(request)

    engine = make_engine(handler)
    run = begin(engine)
    assert (run["state"], run["reason"]) == ("failed", "LM Studio is not running")
    assert [step["name"] for step in run["steps"]] == ["sort", "articles"]
    down[0] = False
    engine.retry(run["id"])
    engine.work()
    again = engine.store.run(run["id"])
    assert (again["state"], again["calls"]) == ("waiting", 1)


def test_limits_stop_a_run(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engines, "CALLS_PER_RUN", 1)
    assert "limit of 1 AI calls" in begin(engine)["reason"]
    monkeypatch.setattr(engines, "CALLS_PER_RUN", 6)
    monkeypatch.setattr(engines, "CALLS_PER_DAY", 1)
    assert "Today's limit" in begin(engine)["reason"]
    monkeypatch.setattr(engines, "SECONDS_PER_RUN", -60)
    assert "minutes" in begin(engine)["reason"]
    monkeypatch.setattr("holdpoint.store.MAX_WAITING_RUNS", 0)
    with pytest.raises(Conflict, match="unfinished"):
        begin(engine)


def test_a_program_error_is_kept_out_of_the_reason(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine.models, "ask", lambda *_: 1 / 0)
    assert "ZeroDivision" not in begin(engine)["reason"]


def test_an_older_workflow_version_does_not_continue(engine: Engine) -> None:
    engine.store.add_run("support", 0, "Old", {"customer": "x", "text": "y"})
    engine.work()
    assert "changed after the run began" in engine.store.runs()[0]["reason"]


# Vendor document


def terms(**changes: dict[str, str]) -> dict[str, Any]:
    none = {"value": "not found", "quote": ""}
    keys = ("notice_days", "renews", "price_rise", "payment_days", "data_sharing", "liability_cap")
    return {"vendor": "Acme", **dict.fromkeys(keys, none), **changes}


def review(make_engine: Make, reply: dict[str, Any], text: str) -> dict[str, dict[str, Any]]:
    engine = make_engine(lambda _: answer(reply))
    run_id = engine.start_run(
        "vendor", "Acme", {"title": "Acme", "text": text, "breaks": [text.index("|")]}, "ollama", "m"
    )
    engine.work()
    run = engine.store.run(run_id)
    return {row["key"]: row for row in run["steps"][1]["result"]["terms"]} | {"hold": run["hold"]}


def test_only_terms_with_real_quotes_are_kept(make_engine: Make) -> None:
    text = "Cancel with ninety days of notice.| Fees may rise by 8% a year.\nInvoices are due in 14 days."
    reply = terms(
        notice_days={"value": "90 days", "quote": '"Cancel with ninety days of  notice."'},
        price_rise={"value": "3", "quote": "Fees may rise by 8% a year."},
        payment_days={"value": "14", "quote": "Invoices are due in 14 days."},
        renews={"value": "yes", "quote": "It renews every year without end."},
    )
    got = review(make_engine, reply, text)
    assert (got["notice_days"]["value"], got["notice_days"]["page"]) == ("90 days", 1)
    assert (got["payment_days"]["raw"], got["payment_days"]["page"]) == ("14", 2)
    assert {got[key]["state"] for key in ("price_rise", "renews")} == {"unproven"}
    assert got["data_sharing"]["state"] == "missing"
    concerns = got["hold"]["arguments"]["concerns"]
    assert "Cancelling needs more than 60 days of notice" in concerns
    assert "We would have less than 30 days to pay" in concerns
    assert "Yearly price rise: ask the vendor" in concerns


# Weekly summary


def test_totals_match_a_separate_count() -> None:
    rows = records(date(2026, 1, 14))
    start, end = date(2026, 1, 5), date(2026, 1, 12)

    class Ctx:
        given = {"week": "2026-01-05"}  # noqa: RUF012
        results: dict[str, Any] = {}  # noqa: RUF012

        def requests(self, before: date) -> list[Any]:
            return [
                {"topic": topic, "opened_on": a.isoformat(), "closed_on": b.isoformat() if b else None}
                for topic, a, b in rows
                if a < before
            ]

    got = WORKFLOWS["summary"].steps[0].run(Ctx())  # type: ignore[arg-type]
    assert got["opened"] == len([1 for _, opened, _ in rows if start <= opened < end])
    assert got["closed"] == len([1 for _, _, closed in rows if closed and start <= closed < end])
    assert got["still_open"] == len(rows) - len([1 for _, _, closed in rows if closed and closed < end])
    assert sum(got["topics"].values()) == got["opened"]


@pytest.mark.parametrize(
    ("body", "problem"),
    [
        ("{opened} in, {closed} out, {still_open} left.", ""),
        ("{opened} in, {closed} out, {still_open} left, up 12 percent.", "number of its own"),
        ("{opened} in, {closed} out, {still_open} left, twice as many.", "number of its own"),
        ("{opened} in, {closed} out, {still_open} left. {__class__}", "placeholder that doesn't exist"),
        ("{opened} in, {closed} out.", "left out a main figure"),
        ("{{opened}} {closed} {still_open}", "placeholder that doesn't exist"),
    ],
)
def test_the_model_cannot_write_a_number(make_engine: Make, body: str, problem: str) -> None:
    engine = make_engine(lambda _: answer({"subject": "Week", "body": body}))
    engine.store.add_requests(records(date(2026, 1, 14)))
    flow, _, title, given = summary(date(2026, 1, 5))
    run_id = engine.start_run(flow, title, given, "lmstudio", "m")
    engine.work()
    run = engine.store.run(run_id)
    filled = run["steps"][2]["result"]
    assert problem in filled["problem"] if problem else not filled["problem"]
    counted = run["steps"][0]["result"]
    assert figures(filled["body"]) <= {str(value) for value in counted.values() if isinstance(value, int)}
    assert "{" not in filled["body"]


def test_a_quiet_week_needs_no_model(engine: Engine) -> None:
    flow, _, title, given = summary(date(2026, 1, 5))
    run_id = engine.start_run(flow, title, given, None, "")
    engine.work()
    assert "Opened this week: 0" in engine.store.run(run_id)["hold"]["arguments"]["body"]


# Schedules


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.mark.parametrize(
    ("zone", "time", "sunday", "due"),
    [
        ("America/New_York", "02:30", "2026-03-08", "2026-03-08T07:30"),  # 2:30 is skipped, so 3:30 is used
        ("America/New_York", "01:30", "2026-11-01", "2026-11-01T05:30"),  # 1:30 happens twice, the first counts
        ("Europe/London", "01:30", "2026-03-29", "2026-03-29T01:30"),
        ("Europe/London", "01:30", "2026-10-25", "2026-10-25T00:30"),
    ],
)
def test_a_schedule_runs_once_when_clocks_change(engine: Engine, zone: str, time: str, sunday: str, due: str) -> None:
    engine.store.add_schedule(6, time, zone, None, "")
    with engine.store.db.connect(write=True) as db:
        db.execute("UPDATE schedule SET created_at = ?", (f"{sunday}T00:00:00+00:00",))
    assert latest(6, time, zone, utc(f"{sunday}T23:00")).astimezone(UTC) == utc(due)
    started = [
        engine.start_due(utc(f"{sunday}T{hour:02}:{minute:02}")) for hour in range(24) for minute in (0, 15, 30, 45)
    ]
    assert sum(started) == 1
    assert upcoming(6, time, zone, utc(f"{sunday}T23:00")) > utc(f"{sunday}T23:00")


def test_weeks_missed_while_closed_become_one_run(engine: Engine) -> None:
    engine.store.add_schedule(0, "09:00", "Asia/Kolkata", None, "")
    with engine.store.db.connect(write=True) as db:
        db.execute("UPDATE schedule SET created_at = '2026-01-01T00:00:00+00:00'")
    assert engine.start_due(utc("2026-02-20T00:00")) == 1
    assert engine.start_due(utc("2026-02-20T00:01")) == 0
    assert engine.store.runs()[0]["title"] == "Week of February 9, 2026"


# Examples


def test_every_example_works_without_a_model(make_engine: Make) -> None:
    engine = make_engine(lambda _: pytest.fail("no model may be called"), samples=True)
    engine.seed()
    engine.seed()
    for index, item in enumerate(data("examples.json")):
        if not item["start"]:
            engine.start_run(item["workflow"], f"{index}", item["input"], None, "", True)
    while engine.work():
        pass
    assert {run["state"] for run in engine.store.runs()} == {"waiting"}
    assert len(engine.store.runs()) == len(data("examples.json")) + 1


def test_every_trend_has_a_recorded_summary(make_engine: Make) -> None:
    for opened, before, closed in [(20, before, closed) for before in (14, 20, 26) for closed in (15, 20, 24)]:

        class Ctx:
            results = {"count": {"opened": opened, "opened_before": before, "closed": closed}}  # noqa: RUF012

            def ask(self, system: str, user: str, _: object) -> dict[str, Any]:
                assert engines.recording_key(system, user) in data("recordings.json")["replies"]
                return {}

        WORKFLOWS["summary"].steps[1].run(Ctx())  # type: ignore[arg-type]


# Found in the security review


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("one hundred twenty days", {"120"}),
        ("ninety (90) days", {"90"}),
        ("Forty-five days", {"45"}),
        ("one hundred and five", {"105"}),
        ("two million three hundred thousand", {"2300000"}),
        ("$1,200.", {"1200"}),
        ("nothing here", set()),
    ],
)
def test_numbers_are_read_from_words_and_digits(text: str, found: set[str]) -> None:
    assert numbers(text) == found


@pytest.mark.parametrize(
    "reply",
    [
        "We will refund USD-500.",
        "We will refund five hundred dollars.",
        "Go to www.evil-pay.com/login",
        "See HTTPS://EVIL.EXAMPLE",
        "Pay at evil-pay.com",
    ],
)
def test_ways_around_the_reply_check_are_caught(make_engine: Make, reply: str) -> None:
    assert "in no article" in warnings(begin(make_engine(drafts(reply))))


def test_a_long_run_of_symbols_is_checked_quickly(make_engine: Make) -> None:
    started = time.perf_counter()
    begin(make_engine(drafts("@" * 6000)))
    assert time.perf_counter() - started < 5


def test_hidden_characters_never_reach_the_hold_point(make_engine: Make) -> None:
    engine = make_engine(drafts("Refund \u202e005\u202c\u200b now\ufeff"))
    run = begin(engine)
    assert run["hold"]["arguments"]["reply"] == "Refund 005 now"
    edited = run["hold"]["arguments"] | {"reply": "Hi\u202e there"}
    engine.change(run["hold"]["id"], edited)
    assert engine.store.run(run["id"])["hold"]["arguments"]["reply"] == "Hi there"


def test_a_full_queue_does_not_block_approved_work(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    run = begin(engine)
    engine.store.add_schedule(0, "09:00", "UTC", None, "")
    monkeypatch.setattr("holdpoint.store.MAX_WAITING_RUNS", 1)
    assert engine.start_due(datetime(2100, 1, 5, tzinfo=UTC)) == 0
    engine.decide(run["hold"]["id"], True, run["hold"]["hash"])
    engine.work()
    assert engine.store.run(run["id"])["state"] == "done"


def test_a_change_drops_the_old_check_results(engine: Engine) -> None:
    run = begin(engine)
    engine.change(run["hold"]["id"], run["hold"]["arguments"])
    same = engine.store.run(run["id"])["hold"]
    assert same["notes"] == run["hold"]["notes"]
    engine.change(same["id"], same["arguments"] | {"reply": "We owe you $900."})
    assert [note["tone"] for note in engine.store.run(run["id"])["hold"]["notes"]] == ["warn"]


def test_repeating_the_customers_order_number_is_fine(make_engine: Make) -> None:
    engine = make_engine(drafts("Order Q\u201131077 is on its way."))
    assert not warnings(begin(engine, {"customer": "Mina", "text": "Where is order Q-31077?"}))
    assert "no article: 40000" in warnings(begin(engine, {"customer": "Mina", "text": "Where is it?"})).replace(
        "31077", "40000"
    )
