"""The narrator with the real LiteLLM, against a small server on this machine.

The other narrator tests replace the library. These two stand for what it does
by itself, which changes from version to version: whom it calls, and which part
of Ollama's answer it hands on as the text.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("litellm")

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r"""
import asyncio, json, socket, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

asked, budgets = [], []


class Ollama(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        answer = {}
        if self.path == "/api/generate":
            budgets.append(body["options"]["num_predict"])
            answer = {"model": body["model"], "done": True, "done_reason": "stop"}
            if len(budgets) == 1:
                answer |= {"response": "", "thinking": "I should mention sleep."}
                answer |= {"prompt_eval_count": 9, "eval_count": budgets[0]}
            else:
                answer |= {"response": "You slept 7.2 hours on average."}
                answer |= {"prompt_eval_count": 9, "eval_count": 12}
        data = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


server = ThreadingHTTPServer(("127.0.0.1", 0), Ollama)
threading.Thread(target=server.serve_forever, daemon=True).start()
look_up = socket.getaddrinfo


def noted(host, *args, **kwargs):
    if host not in (None, "127.0.0.1"):
        asked.append(str(host))
        raise socket.gaierror(f"not in this test: {host}")
    return look_up(host, *args, **kwargs)


socket.getaddrinfo = noted
from analysis.config import LLMConfig
from analysis.llm.client import HealthLLMClient

config = LLMConfig(
    provider="ollama",
    model="qwen3:8b",
    base_url=f"http://127.0.0.1:{server.server_port}",
    max_tokens=500,
)
narrator = HealthLLMClient(config)
result = asyncio.run(narrator.generate_insight("- Sleep: 7.2 h", insight_type="daily_briefing"))
print("RESULT " + json.dumps({"asked": asked, "budgets": budgets, "text": result.narrative}))
"""


@pytest.fixture(scope="module")
def run() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LITELLM_", "LLM_"))}
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    line = next((x for x in done.stdout.splitlines() if x.startswith("RESULT ")), None)
    assert line, done.stderr[-2000:]
    return json.loads(line.removeprefix("RESULT "))


def test_the_library_calls_nobody_but_the_configured_model(run):
    assert run["asked"] == []


def test_ollamas_thinking_is_never_the_brief(run):
    assert run["budgets"] == [500, 2000]
    assert "You slept 7.2 hours on average." in run["text"]
    assert "I should mention" not in run["text"]
