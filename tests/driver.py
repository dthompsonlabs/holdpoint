"""A separate process that ends itself at one chosen moment, the way a power cut would."""

import os
import sys
from pathlib import Path

import httpx

from holdpoint.config import Settings
from holdpoint.engine import Engine
from holdpoint.models import Models
from tests.fake import helpful

folder, die_at = sys.argv[1:]
settings = Settings(_env_file=None, data_dir=Path(folder), samples=False)


class Fragile(Engine):
    def passed(self, moment: str) -> None:
        if moment == die_at:
            os._exit(9)


engine = Fragile(settings, Models(settings, httpx.MockTransport(helpful)))
while engine.work():
    pass
