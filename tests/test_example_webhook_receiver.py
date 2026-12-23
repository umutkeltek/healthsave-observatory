"""Starts examples/webhook-receiver as a person would and sends it made-up readings."""

import contextlib
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "examples/webhook-receiver/healthsave-receiver.py"
KEY = "made-up-key-for-this-test"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _ask(base, path, body=None, key=KEY):
    data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
    request = urllib.request.Request(base + path, data, {"x-api-key": key} if key else {})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


@contextlib.contextmanager
def _receiver(folder, **settings):
    port = _free_port()
    unwanted = {"WEBHOOK_URL", "SHEET_URL", "INFLUX_URL"}
    env = {k: v for k, v in os.environ.items() if k not in unwanted}
    env |= {"API_KEY": KEY, "PORT": str(port), "DB_FILE": str(folder / "test.db"), **settings}
    with (folder / "receiver.log").open("a") as log:
        process = subprocess.Popen([sys.executable, str(SCRIPT)], env=env, stdout=log, stderr=log)
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                assert _ask(base, "/api/health", key=None) == (200, {"status": "ok"})
                break
            except OSError:
                if process.poll() is not None or time.monotonic() > deadline:
                    pytest.fail((folder / "receiver.log").read_text())
                time.sleep(0.05)
        yield base
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.fixture
def webhook():
    """A stand-in for the address the person chose; it keeps what it was sent."""
    received = queue.Queue()

    class Hook(BaseHTTPRequestHandler):
        def do_POST(self):
            received.put(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/hook", received
    server.shutdown()
    server.server_close()


def _batch(metric, samples, **more):
    return {"metric": metric, "batch_index": 0, "total_batches": 1, "samples": samples, **more}


def _heart(name, minute, value):
    return {
        "uuid": name,
        "date": f"2026-03-04T08:{minute:02d}:00Z",
        "qty": value,
        "unit": "count/min",
        "source": "Test Watch",
    }


def _steps(value):
    return {
        "date": "2026-03-04T00:00:00Z",
        "localDate": "2026-03-04",
        "qty": value,
        "unit": "count",
        "aggregation": "day_total",
    }


def test_it_does_not_start_without_a_key(tmp_path):
    env = {**os.environ, "API_KEY": "", "DB_FILE": str(tmp_path / "test.db")}
    result = subprocess.run(
        [sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20
    )
    assert result.returncode != 0
    assert "Choose a key first" in result.stderr


def test_it_refuses_a_wrong_key_and_a_body_it_cannot_read(tmp_path):
    good = _batch("heart_rate", [_heart("a", 1, 60)])
    with _receiver(tmp_path) as base:
        for key in (None, "wrong"):
            assert _ask(base, "/api/v2/apple/batch", good, key=key)[0] == 401
            assert _ask(base, "/api/apple/status", key=key)[0] == 401
            assert _ask(base, "/days", key=key)[0] == 401
        for body in (b"not json", b"[]", b'{"samples": []}'):
            assert _ask(base, "/api/v2/apple/batch", body)[0] == 422
        assert _ask(base, "/api/apple/status") == (200, {})


def test_it_stores_replaces_deletes_and_passes_on(tmp_path, webhook):
    url, received = webhook
    with _receiver(tmp_path) as base:

        def send(body):
            status, answer = _ask(base, "/api/v2/apple/batch", body)
            assert (status, answer["status"]) == (200, "processed")

        readings = [_heart("a", 1, 60), _heart("b", 2, 70), _heart("c", 3, 200)]
        send(_batch("heart_rate", readings))
        send(_batch("heart_rate", readings))
        send(_batch("step_count", [_steps(1000)]))
        send(_batch("step_count", [_steps(4000)]))
        send(_batch("heart_rate", [], deletions=[{"uuid": "c"}]))
        # A late copy does not bring the deleted reading back, even with another value.
        send(_batch("heart_rate", [*readings[:2], _heart("c", 3, 201)]))

        status, counts = _ask(base, "/api/apple/status")
        assert status == 200
        assert {name: entry["count"] for name, entry in counts.items()} == {
            "heart_rate": 2,
            "step_count": 1,
        }
        expected = {"heart_rate": 65, "step_count": 4000}
        status, days = _ask(base, "/days?from=2026-03-01")
        assert [(d["day"], d["values"]) for d in days] == [("2026-03-04", expected)]
        assert _ask(base, "/days?from=2026-03-05") == (200, [])

    # Started again with an address to pass data on to: what was stored before goes there too.
    with _receiver(tmp_path, WEBHOOK_URL=url) as base:
        rows = received.get(timeout=20)["rows"]
        assert {(r["metric"], r["id"]): (r["value"], r["deleted"]) for r in rows} == {
            ("heart_rate", "a"): (60, False),
            ("heart_rate", "b"): (70, False),
            ("heart_rate", "c"): (200, True),
            ("step_count", "step_count:2026-03-04"): (4000, False),
        }
        assert next(r for r in rows if r["id"] == "a")["sample"] == readings[0]

        # Only the change follows, not everything again.
        assert _ask(base, "/api/v2/apple/batch", _batch("step_count", [_steps(5000)]))[0] == 200
        rows = received.get(timeout=20)["rows"]
        assert [(r["metric"], r["value"]) for r in rows] == [("step_count", 5000)]


def test_a_night_seen_by_two_devices_counts_once(tmp_path):
    def sleep(name, start, end, source):
        return {
            "uuid": name,
            "startDate": start,
            "endDate": end,
            "value": "Core",
            "source": source,
        }

    night = [
        sleep("s1", "2026-03-03T23:00:00Z", "2026-03-04T03:00:00Z", "Test Watch"),
        sleep("s2", "2026-03-04T01:00:00Z", "2026-03-04T05:00:00Z", "Test Phone"),
    ]
    with _receiver(tmp_path) as base:
        assert _ask(base, "/api/v2/apple/batch", _batch("sleep_analysis", night))[0] == 200
        status, days = _ask(base, "/days")
        assert [(d["day"], d["values"]) for d in days] == [("2026-03-04", {"sleep": 6.0})]
