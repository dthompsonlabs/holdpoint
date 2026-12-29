"""The made-up company the examples come from, and its practice records."""

from __future__ import annotations

import json
from datetime import date, timedelta
from functools import cache
from importlib import resources
from typing import Any

COMPANY = "Quillback Outdoor"
TOPICS = ["billing", "delivery", "returns", "account", "product"]
TEAM = "ops-team@example.com"
# Opened and closed in the two weeks before the first start: topic, days before this Monday it opened, days it stayed open.
RECORDS = [
    ("delivery", 14, 2), ("delivery", 14, 1), ("billing", 13, 3), ("returns", 13, 2), ("product", 12, 5), ("delivery", 12, 1),
    ("account", 12, 1), ("returns", 11, 4), ("delivery", 11, 2), ("billing", 11, 9), ("product", 10, 3), ("returns", 10, 1),
    ("delivery", 10, None), ("account", 9, 1), ("billing", 8, 2), ("returns", 8, 6), ("delivery", 7, 1), ("delivery", 7, 2),
    ("billing", 7, 3), ("delivery", 7, None), ("returns", 6, 2), ("delivery", 6, 1), ("product", 6, 4), ("delivery", 6, 3),
    ("account", 5, 1), ("delivery", 5, None), ("billing", 5, 2), ("returns", 5, 3), ("delivery", 4, 1), ("delivery", 4, 2),
    ("product", 4, None), ("returns", 4, 1), ("delivery", 3, 2), ("billing", 3, 2), ("account", 3, 1), ("delivery", 3, None),
    ("returns", 2, None), ("delivery", 1, None), ("delivery", 1, None),
]  # fmt: skip


@cache
def data(name: str) -> Any:
    return json.loads(resources.files("holdpoint").joinpath("data", name).read_text(encoding="utf-8"))


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def records(today: date) -> list[tuple[str, date, date | None]]:
    start = monday(today)
    return [
        (
            topic,
            start - timedelta(days=ago),
            None if took is None else start - timedelta(days=ago) + timedelta(days=took),
        )
        for topic, ago, took in RECORDS
    ]
