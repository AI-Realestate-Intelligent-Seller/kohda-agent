"""What the Hub answers is trimmed for the model without cutting what matters."""

from __future__ import annotations

import json

from kohda.hub import client as hub_api


def test_single_result_link_survives_trimming():
    """A signed file link is one long word: it must reach the model whole, or it can't hand the file over."""
    url = "https://storage.example/report.pdf?X-Sig=" + "a" * 600
    assert json.loads(hub_api.compact({"status": "ready", "url": url}))["url"] == url
    assert json.loads(hub_api.compact({"items": [{"url": url}]}))["items"][0]["url"] == "(long value omitted)"


def test_long_lists_are_not_cut_short():
    assert len(json.loads(hub_api.compact({"items": [{"id": i} for i in range(90)]}))["items"]) == 90
