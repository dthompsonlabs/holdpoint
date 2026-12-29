from __future__ import annotations

import base64
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from holdpoint import cli
from holdpoint.config import Settings
from holdpoint.measure import measure
from holdpoint.models import Models
from tests.fake import LATE

MODEL = {"place": "lmstudio", "model": "small-model"}


def settle(client: TestClient, run_id: str, *states: str) -> dict[str, Any]:
    for _ in range(200):
        run: dict[str, Any] = client.get(f"/api/runs/{run_id}").json()
        if run["state"] in states:
            return run
        time.sleep(0.05)
    pytest.fail(f"The run stayed {run['state']}: {run['reason']}")


def test_a_run_from_start_to_ticket(client: TestClient) -> None:
    run_id = client.post("/api/runs/support", json=LATE | MODEL).json()["id"]
    hold = settle(client, run_id, "waiting")["hold"]
    assert client.get("/api/waiting").json()[0]["id"] == run_id
    changed = hold["arguments"] | {"urgent": True}
    assert client.put(f"/api/holds/{hold['id']}", json={"arguments": changed}).status_code == 200
    assert (
        client.post(f"/api/holds/{hold['id']}/decide", json={"accept": True, "hash": hold["hash"]}).status_code == 409
    )
    hold = client.get(f"/api/runs/{run_id}").json()["hold"]
    assert (
        client.post(f"/api/holds/{hold['id']}/decide", json={"accept": True, "hash": hold["hash"]}).status_code == 204
    )
    settle(client, run_id, "done")
    assert [item["arguments"]["urgent"] for item in client.get("/api/outbox").json()] == [True]
    record = client.get(f"/api/runs/{run_id}/record.json")
    assert "attachment" in record.headers["content-disposition"]
    assert "owner" not in record.json()


def test_vendor_files_and_text(client: TestClient) -> None:
    body = {"title": "Acme", **MODEL}
    sent = body | {"file": base64.b64encode(b"Cancel with 30 days of notice.").decode(), "file_name": "a.txt"}
    run_id = client.post("/api/runs/vendor", json=sent).json()["id"]
    assert settle(client, run_id, "waiting")["input"]["text"].startswith("Cancel")
    assert client.post("/api/runs/vendor", json=body | {"text": "Some\u202e text"}).status_code == 201
    assert client.post("/api/runs/vendor", json=body).status_code == 422
    assert client.post("/api/runs/vendor", json=sent | {"file": "%%%"}).status_code == 409
    assert client.post("/api/runs/vendor", json=sent | {"file_name": "a.exe"}).status_code == 409
    assert client.post("/api/runs/vendor", json=sent | {"file_name": "a.pdf"}).status_code == 409


def test_the_other_pages_have_what_they_need(client: TestClient) -> None:
    about = client.get("/api/about").json()
    assert [flow["id"] for flow in about["workflows"]] == ["support", "vendor", "summary"]
    assert "America/New_York" in about["zones"]
    assert client.get("/api/models").json()[0]["chat"] == ["small-model"]
    run_id = client.post("/api/runs/example", json={"index": 0}).json()["id"]
    assert settle(client, run_id, "waiting")["example"] == 1
    assert client.post("/api/runs/example", json={"index": 99}).status_code == 409
    assert client.post("/api/runs/summary", json={}).status_code == 201
    assert client.post(f"/api/runs/{run_id}/stop").status_code == 204
    assert client.post(f"/api/runs/{run_id}/retry").status_code == 409
    assert client.get("/api/runs", params={"state": "stopped", "workflow": "support"}).json()[0]["id"] == run_id
    good = {"weekday": 0, "time": "09:00", "zone": "Europe/London"}
    identity = client.post("/api/schedules", json=good).json()["id"]
    assert client.get("/api/schedules").json()[0]["next"]
    assert client.delete(f"/api/schedules/{identity}").status_code == 204
    assert client.delete(f"/api/schedules/{identity}").status_code == 404
    for bad in ({"zone": "Mars/Base"}, {"time": "25:00"}, {"weekday": 7}, {"zone": "../../etc/passwd"}):
        assert client.post("/api/schedules", json=good | bad).status_code == 422


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"host": "evil.example"}, 403),
        ({"origin": "https://evil.example"}, 403),
        ({"origin": "null"}, 403),
        ({"sec-fetch-site": "cross-site"}, 403),
        ({"content-type": "text/plain"}, 415),
        ({"content-length": "99999999"}, 413),
    ],
)
def test_other_sites_cannot_approve_or_start_anything(client: TestClient, headers: dict[str, str], status: int) -> None:
    sent = {"content-type": "application/json"} | headers
    assert client.post("/api/runs/example", content='{"index": 0}', headers=sent).status_code == status
    assert client.get("/api/runs").json() == []


def test_replies_carry_a_strict_content_policy(client: TestClient) -> None:
    policy = client.get("/api/health").headers["content-security-policy"]
    assert "default-src 'none'" in policy
    assert "unsafe" not in policy


@pytest.mark.parametrize("address", ["https://models.example/v1", "http://10.0.0.5:1234", "file:///etc"])
def test_model_servers_must_be_on_this_computer(address: str) -> None:
    with pytest.raises(ValueError, match="loopback"):
        Settings(_env_file=None, lmstudio_url=address)


def test_redirects_are_not_followed() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(302, headers={"location": "http://evil.example/"})

    models = Models(Settings(_env_file=None), httpx.MockTransport(handler))
    assert not any(row["ready"] for row in models.available())
    assert set(seen) == {"127.0.0.1"}


def test_the_command_line(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    started: list[int] = []
    monkeypatch.setenv("HOLDPOINT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cli.uvicorn, "run", lambda *_, port, **__: started.append(port))
    monkeypatch.setattr(cli, "create_app", lambda _: None)
    monkeypatch.setattr(cli, "STATIC", tmp_path)
    monkeypatch.setattr(cli, "_port_in_use", lambda _: False)
    with pytest.raises(SystemExit):
        cli.main(["--no-browser"])
    (tmp_path / "index.html").touch()
    cli.main(["--no-browser", "--port", "4999"])
    assert started == [4999]
    monkeypatch.setattr(cli, "_port_in_use", lambda _: True)
    with pytest.raises(SystemExit):
        cli.main(["--no-browser"])
    monkeypatch.setattr(cli, "measure", lambda *_: {"cases": 36})
    cli.main(["measure", "--model", "m"])
    assert '"cases": 36' in capsys.readouterr().out
    monkeypatch.setenv("HOLDPOINT_LMSTUDIO_URL", "http://example.com")
    with pytest.raises(SystemExit):
        cli.main(["--no-browser"])
    assert "example.com" not in capsys.readouterr().err


def test_the_measurement_counts_every_case(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.fake import helpful

    build = Models.__init__
    monkeypatch.setattr(
        Models, "__init__", lambda self, settings, _=None: build(self, settings, httpx.MockTransport(helpful))
    )
    report = measure(Settings(_env_file=None), "lmstudio", "m")
    assert report["cases"] == 36
    assert (report["duplicate_actions"], report["actions_without_a_matching_approval"]) == (0, 0)
    assert report["actions_done"] > 0
