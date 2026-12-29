"""Ends a real process at every save and checks that the work still happens exactly once."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest

from holdpoint.engine import Engine
from holdpoint.store import LostLease
from tests.fake import LATE

STEPS = ["sort", "articles", "draft", "check", "hold"]
MOMENTS = [f"{side} {step}" for step in [*STEPS, "action"] for side in ("before", "after")]


def drive(engine: Engine, die_at: str = "never") -> int:
    command = [sys.executable, "-m", "tests.driver", str(engine.settings.data_dir), die_at]
    return subprocess.run(command, check=False, timeout=60).returncode  # noqa: S603


def end_leases(engine: Engine) -> None:
    """Stands in for the ten seconds after which a silent worker loses its run."""
    with engine.store.db.connect(write=True) as db:
        db.execute("UPDATE run SET lease_until = '2000-01-01T00:00:00+00:00' WHERE state = 'running'")


@pytest.mark.parametrize("moment", MOMENTS)
def test_a_power_cut_at_any_save_still_ends_with_one_ticket(make_engine: Callable[..., Engine], moment: str) -> None:
    engine = make_engine(folder=moment.replace(" ", "-"))
    run_id = engine.start_run("support", "Mina", LATE, "lmstudio", "small-model")
    if "action" not in moment:
        assert drive(engine, moment) == 9
        end_leases(engine)
    assert drive(engine) == 0
    run = engine.store.run(run_id)
    assert run["state"] == "waiting"
    assert engine.store.outbox() == []
    engine.decide(run["hold"]["id"], True, run["hold"]["hash"])
    if "action" in moment:
        assert drive(engine, moment) == 9
        end_leases(engine)
    assert drive(engine) == 0
    assert engine.store.run(run_id)["state"] == "done"
    assert [step["name"] for step in engine.store.run(run_id)["steps"]] == STEPS[:-1]
    assert len(engine.store.outbox()) == 1


def test_two_workers_never_hold_the_same_run(make_engine: Callable[..., Engine]) -> None:
    first, second = make_engine(), make_engine()
    first.start_run("support", "Mina", LATE, "lmstudio", "small-model")
    taken = first.store.claim(first.owner)
    assert taken is not None
    assert second.store.claim(second.owner) is None
    end_leases(first)
    assert second.store.claim(second.owner) is not None
    with pytest.raises(LostLease):
        first.store.save_step(taken["id"], first.owner, "sort", {}, 0.1)
    first.store.renew(taken["id"], first.owner)
    with pytest.raises(LostLease):
        first.store.act(taken["id"], first.owner)


def test_a_repeated_action_finds_its_receipt(engine: Engine) -> None:
    run_id = engine.start_run("support", "Mina", LATE, "lmstudio", "small-model")
    engine.work()
    hold = engine.store.run(run_id)["hold"]
    engine.decide(hold["id"], True, hold["hash"])
    engine.work()
    with engine.store.db.connect(write=True) as db:  # as if the end of the run had been lost
        db.execute("UPDATE run SET state = 'queued' WHERE id = ?", (run_id,))
    engine.work()
    assert len(engine.store.outbox()) == 1
    with engine.store.db.connect() as db:
        assert db.execute("SELECT count(*) FROM request").fetchone()[0] == 1


def test_many_approvals_at_once_count_once(engine: Engine) -> None:
    run_id = engine.start_run("support", "Mina", LATE, "lmstudio", "small-model")
    engine.work()
    hold = engine.store.run(run_id)["hold"]

    def approve(_: int) -> bool:
        try:
            engine.decide(hold["id"], True, hold["hash"])
        except Exception:
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(approve, range(8))) == 1
    while engine.work():
        pass
    assert len(engine.store.outbox()) == 1
