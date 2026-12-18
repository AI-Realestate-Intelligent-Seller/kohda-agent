"""Attached images: fitted for Claude, shown to it, and edited images shown under the reply."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fakes import AGENT, ai, call, make

from kohda.hub import client as hub_api


def png(width: int, height: int, color: str = "red") -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), color).save(out, "PNG")
    return out.getvalue()


def test_images_are_fitted_for_claude():
    import io

    from PIL import Image

    from kohda.attachments import images

    small = png(40, 30)
    assert images.fit(small, "image/png") == (small, "image/png")  # already fine: sent as it is
    data, mime = images.fit(png(4000, 1000), "image/png")
    assert mime == "image/jpeg" and Image.open(io.BytesIO(data)).size == (1568, 392)
    tiff = io.BytesIO()
    Image.new("RGB", (10, 10)).save(tiff, "TIFF")
    assert images.fit(tiff.getvalue(), "image/tiff")[1] == "image/jpeg"  # a format Claude doesn't read: converted
    assert images.fit(b"not an image", "image/png") is None


@pytest.fixture
def anthropic_files(monkeypatch):
    from kohda.attachments import images

    files: dict[str, Any] = {"uploaded": [], "deleted": [], "fetched": []}

    async def get_bytes(caller, path, max_bytes, timeout=30.0):
        files["fetched"].append(path)
        return (png(2000, 2000), "image/png") if "Abcdefghij1" in path else None

    async def upload(name, data, mime):
        files["uploaded"].append((name, mime, len(data)))
        return f"file_{len(files['uploaded'])}"

    async def forget(ids):
        files["deleted"] += ids

    monkeypatch.setattr(hub_api, "get_bytes", get_bytes)
    monkeypatch.setattr(images, "upload", upload)
    monkeypatch.setattr(images, "forget", forget)
    return files


async def test_attached_images_are_shown_to_claude(hub_calls, anthropic_files):
    svc, model, _ = make([ai(text="A red square."), ai(text="ok")])
    attachments = [{"id": "up:Abcdefghij1", "name": "ball.png", "mimeType": "image/png", "size": 9000},
                   {"id": "up:Missingxyz1", "name": "gone.jpg", "mimeType": "image/jpeg"},
                   {"id": "up:Videoclip01", "name": "tour.mp4", "mimeType": "video/mp4"}]
    view = await svc.ask(AGENT, "what is this?", None, attachments)
    question = model.seen[0][-1].content
    assert {"type": "image", "source": {"type": "file", "file_id": "file_1"}} in question
    assert any("gone.jpg: couldn't be shown" in b.get("text", "") for b in question)
    assert anthropic_files["uploaded"] == [("ball.png", "image/jpeg", anthropic_files["uploaded"][0][2])]  # 2000px: made smaller
    assert anthropic_files["fetched"] == ["/assistant/uploads/Abcdefghij1/content", "/assistant/uploads/Missingxyz1/content"]
    files = view["messages"][0]["files"]
    assert files[0] == {"name": "ball.png", "mimeType": "image/png", "id": "up:Abcdefghij1"} and "id" not in files[2]
    await svc.ask(AGENT, "and now?", view["id"])
    assert {"type": "image", "source": {"type": "file", "file_id": "file_1"}} in model.seen[1][-3].content  # sent again as it was
    await svc.delete(AGENT, view["id"], svc.graph.checkpointer)
    assert anthropic_files["deleted"] == ["file_1"]


async def test_an_edited_image_shows_under_the_reply(hub_calls, anthropic_files, monkeypatch):
    made = {"id": "up:Newimage001", "name": "ball-edited.png", "mimeType": "image/png", "size": 1200, "image": True}

    async def fake(caller, method, path, body=None):
        hub_calls.append((method, path, body))
        return True, json.dumps(made)

    monkeypatch.setattr(hub_api, "call", fake)
    edit = {"method": "POST", "path": "/assistant/images", "body": {"prompt": "Make the ball red.", "upload": "up:Abcdefghij1"},
            "summary": "Edit ball.png: make the ball red"}
    svc, _, _ = make([ai(call("load_skill", {"name": "images"}, "c1")), ai(call("api_action", edit, "c2")), ai(text="Here it is.")])
    view = await svc.ask(AGENT, "make the ball red", None, [{"id": "up:Abcdefghij1", "name": "ball.png", "mimeType": "image/png"}])
    assert view["pending"] and "images" not in view["messages"][-1]  # waits for Confirm (it costs money)
    view = await svc.confirm(AGENT, view["id"])
    assert view["messages"][-1]["images"] == [{"id": "up:Newimage001", "name": "ball-edited.png", "mimeType": "image/png"}]
    assert ("POST", "/assistant/images", edit["body"]) in hub_calls
