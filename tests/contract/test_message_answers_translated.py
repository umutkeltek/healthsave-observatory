"""Every sentence the server can answer about messages has a Portuguese line.

The web shows these sentences as the server wrote them. A new one without a
line in ``pt-BR.json`` would appear in English on a Portuguese page, or be told
as the words of the other service.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from notify.channels import _REASONS
from notify.service import UNREADABLE
from server.api.v2_messages import NO_KEY
from storage.timescale.messages import INTERRUPTED

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps" / "web" / "app" / "lib"
CHANNELS = ast.parse((ROOT / "packages" / "py" / "notify" / "channels.py").read_text())


def _texts(call: str) -> set[str]:
    """The sentences written out in a call, like ``Sent(False, "...")``."""
    return {
        text.value
        for node in ast.walk(CHANNELS)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == call
        for text in node.args
        if isinstance(text, ast.Constant) and isinstance(text.value, str)
    }


def _portuguese() -> dict[str, str]:
    return json.loads((WEB / "pt-BR.json").read_text())


def test_every_refused_field_has_a_portuguese_sentence():
    refusals = _texts("BadDestination") | {NO_KEY, "Choose first where messages go."}
    assert len(refusals) > 15
    assert sorted(refusals - _portuguese().keys()) == []


def test_every_own_finding_about_a_send_is_known_to_the_web():
    findings = {plain for _, plain in _REASONS} | _texts("Sent") | {UNREADABLE, INTERRUPTED}
    listed = re.search(r"OWN_ANSWERS = \[(.*?)\]", (WEB / "messages.ts").read_text(), re.S)
    known = set(re.findall(r'"([^"]+)"', listed.group(1)))
    assert sorted(findings - known) == []
    assert sorted(known - _portuguese().keys()) == []
