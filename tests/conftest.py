from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from holdpoint.app import create_app
from holdpoint.config import Settings
from holdpoint.engine import Engine
from holdpoint.models import Models
from tests.fake import LATE, helpful

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def make_engine(tmp_path: Path) -> Iterator[Callable[..., Engine]]:
    made: list[Engine] = []

    def build(handler: Handler = helpful, folder: str = "data", samples: bool = False) -> Engine:
        settings = Settings(_env_file=None, data_dir=tmp_path / folder, samples=samples)
        engine = Engine(settings, Models(settings, httpx.MockTransport(handler)))
        made.append(engine)
        return engine

    yield build
    for engine in made:
        engine.close()


@pytest.fixture
def engine(make_engine: Callable[..., Engine]) -> Engine:
    return make_engine()


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    with TestClient(create_app(engine.settings, engine), base_url="http://127.0.0.1:4201") as value:
        yield value


def begin(engine: Engine, given: dict[str, str] | None = None) -> dict[str, Any]:
    """Starts a support request and works on it until it stops."""
    run_id = engine.start_run("support", "Mina", given or LATE, "lmstudio", "small-model")
    while engine.work():
        pass
    return engine.store.run(run_id)
