"""The X-Kohda-Channel header is trusted only with the service key."""

from __future__ import annotations

import json


def test_channel_header_is_trusted_only_from_node(monkeypatch):
    from fakes import Script
    from fastapi.testclient import TestClient

    from kohda.main import create_app

    app = create_app(model_factory=lambda: Script(replies=[], seen=[]))
    import base64

    def b64(v):
        return base64.urlsafe_b64encode(json.dumps(v).encode()).decode().rstrip("=")

    with TestClient(app) as client:
        h = {"X-Kohda-Key": "svc-test", "X-Kohda-User": b64({"id": "ua", "email": "ann@spacematch.test", "role": "agent", "name": "Ann"})}
        r = client.get("/admin/rag/status", headers={**h, "X-Kohda-Channel": "slack_channel"})
        assert r.status_code == 403  # not an admin, whatever the channel
        r = client.get("/admin/rag/status", headers={"X-Kohda-Key": "wrong", "X-Kohda-User": h["X-Kohda-User"]})
        assert r.status_code == 401
