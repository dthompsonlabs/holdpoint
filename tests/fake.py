"""A stand-in model server, kept apart from the web framework so test processes start fast."""

from __future__ import annotations

import json
from typing import Any

import httpx

LATE = {"customer": "Mina", "text": "My tent is late. Tracking stopped 8 days ago."}
GOOD_REPLY = "Tracking has not changed for 7 days, so we will send a replacement. Please confirm your address."


def answer(content: Any) -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content)
    return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})


def helpful(request: httpx.Request) -> httpx.Response:
    """A stand-in model server that gives a sensible answer for each step."""
    if request.method == "GET":
        return httpx.Response(200, json={"data": [{"id": "small-model"}, {"id": "embed-1"}]})
    system = json.loads(request.content)["messages"][0]["content"]
    if system.startswith("You sort"):
        return answer({"topic": "delivery", "urgent": False, "subject": "Late tent"})
    if system.startswith("You draft"):
        return answer({"reply": GOOD_REPLY})
    return answer({"subject": "This week", "body": "{opened} opened, {closed} closed, {still_open} open."})
