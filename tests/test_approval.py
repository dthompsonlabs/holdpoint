from __future__ import annotations

import json

import pytest

from holdpoint.database import Conflict, NotFound
from holdpoint.engine import Engine
from tests.conftest import begin

OLD = "2000-01-01T00:00:00+00:00"


def edit(engine: Engine, sql: str, *values: object) -> None:
    with engine.store.db.connect(write=True) as db:
        db.execute(sql, values)


def test_nothing_happens_without_an_approval(engine: Engine) -> None:
    run = begin(engine)
    assert run["state"] == "waiting"
    assert not engine.work()
    assert engine.store.outbox() == []


def test_an_approval_must_name_the_exact_action(engine: Engine) -> None:
    hold = begin(engine)["hold"]
    with pytest.raises(Conflict, match="isn't the one you were shown"):
        engine.decide(hold["id"], True, "0" * 64)
    edit(engine, "UPDATE hold SET arguments = replace(arguments, 'replacement', 'yacht')")
    with pytest.raises(Conflict, match="isn't the one you were shown"):
        engine.decide(hold["id"], True, hold["hash"])


def test_an_action_changed_after_approval_is_not_done(engine: Engine) -> None:
    run = begin(engine)
    engine.decide(run["hold"]["id"], True, run["hold"]["hash"])
    edit(engine, "UPDATE hold SET arguments = replace(arguments, 'replacement', 'yacht')")
    engine.work()
    after = engine.store.run(run["id"])
    assert (after["state"], engine.store.outbox()) == ("failed", [])
    assert "doesn't match its approval" in after["reason"]


def test_a_change_needs_its_own_approval(engine: Engine) -> None:
    run = begin(engine)
    old = run["hold"]
    engine.change(old["id"], old["arguments"] | {"subject": "Lost tent"})
    with pytest.raises(Conflict, match="already decided, changed"):
        engine.decide(old["id"], True, old["hash"])
    new = engine.store.run(run["id"])["hold"]
    assert new["hash"] != old["hash"]
    assert new["changed"] == 1
    engine.decide(new["id"], True, new["hash"])
    engine.work()
    assert engine.store.outbox()[0]["arguments"]["subject"] == "Lost tent"


@pytest.mark.parametrize(
    "change",
    [
        {"topic": "party"},
        {"reply": " "},
        {"extra": 1},
        {"sources": ["x"] * 9},
        {"urgent": "maybe"},
        {"subject": "x" * 200},
    ],
)
def test_a_change_goes_through_the_same_checks(engine: Engine, change: dict[str, object]) -> None:
    hold = begin(engine)["hold"]
    with pytest.raises(Conflict, match="Fill in or fix this first"):
        engine.change(hold["id"], hold["arguments"] | change)


def test_a_request_expires_and_can_be_asked_again(engine: Engine) -> None:
    run = begin(engine)
    hold = run["hold"]
    edit(engine, "UPDATE hold SET expires_at = ?", OLD)
    with pytest.raises(Conflict, match="expired"):
        engine.decide(hold["id"], True, hold["hash"])
    engine.store.expire()
    assert engine.store.waiting()[0]["state"] == "expired"
    engine.store.replace(hold["id"])
    new = engine.store.run(run["id"])["hold"]
    assert new["arguments"] == hold["arguments"]
    with pytest.raises(Conflict):
        engine.store.replace(hold["id"])
    engine.decide(new["id"], True, new["hash"])
    engine.work()
    assert len(engine.store.outbox()) == 1


def test_an_old_approval_is_not_used_after_a_long_break(engine: Engine) -> None:
    run = begin(engine)
    engine.decide(run["hold"]["id"], True, run["hold"]["hash"])
    edit(engine, "UPDATE decision SET at = ?", OLD)
    engine.work()
    after = engine.store.run(run["id"])
    assert (after["state"], after["hold"]["state"], engine.store.outbox()) == ("waiting", "expired", [])


def test_refusing_and_stopping_end_the_run(engine: Engine) -> None:
    refused, stopped = begin(engine), begin(engine)
    engine.decide(refused["hold"]["id"], False, refused["hold"]["hash"])
    engine.store.stop(stopped["id"])
    assert not engine.work()
    assert {engine.store.run(run["id"])["state"] for run in (refused, stopped)} == {"stopped"}
    with pytest.raises(Conflict, match="already"):
        engine.decide(stopped["hold"]["id"], True, stopped["hold"]["hash"])
    with pytest.raises(Conflict):
        engine.store.stop(stopped["id"])
    with pytest.raises(Conflict):
        engine.retry(stopped["id"])


def test_a_run_stopped_after_approval_does_nothing(engine: Engine) -> None:
    run = begin(engine)
    engine.decide(run["hold"]["id"], True, run["hold"]["hash"])
    engine.store.stop(run["id"])
    assert not engine.work()
    assert engine.store.outbox() == []


def test_the_record_tells_the_whole_story(engine: Engine) -> None:
    run = begin(engine)
    engine.decide(run["hold"]["id"], True, run["hold"]["hash"])
    engine.work()
    events = [row["event"] for row in engine.store.run(run["id"])["audit"]]
    assert events == ["Started", "Stopped at the hold point", "You approved the action", "Finished"]
    done = engine.store.outbox()[0]
    assert done["hash"] == run["hold"]["hash"]
    assert json.dumps(done["arguments"]) == json.dumps(run["hold"]["arguments"])
    with pytest.raises(NotFound):
        engine.store.run("0" * 32)
