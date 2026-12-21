"""THEME.md at startup and GET /theme: strict checks, since every value ends up in the app's CSS."""

from __future__ import annotations

from datetime import date

import pytest
from fakes import Script, b64
from fastapi.testclient import TestClient

from kohda.theme.loader import load_theme
from kohda.theme.scan import render, scan

COLORS = {"accent": "#9C7434", "on_accent": "#FFFFFF", "accent_hover": "#7A5A26", "accent_soft": "#D9BC8C",
          "header": "#0A0A0A", "on_header": "#FFFFFF", "background": "#F7F5F1", "foreground": "#3A3833",
          "surface": "#FFFFFF", "border": "#E6E1D8", "muted": "#4F4B44"}


def write(folder, **data):
    (folder / "THEME.md").write_text(render({"light": COLORS, "locked": [], **data}, []))
    return folder


def test_no_theme_file_means_default_look(tmp_path):
    assert load_theme(tmp_path) is None


def test_a_scanned_theme_loads(tmp_path):
    fe, agent = tmp_path / "fe", tmp_path / "agent"
    (fe / "src").mkdir(parents=True)
    agent.mkdir()
    (fe / "src/index.css").write_text(":root { --primary: #2563EB; --background: #fff; --foreground: #111; --radius: .5rem; }\n"
                                      ".dark { --background: #000; --foreground: #eee; }\nbody { font-family: Inter, sans-serif; }")
    result = scan(fe, agent, today=date(2026, 12, 21))
    result.path.write_text(result.text)
    theme = load_theme(agent)
    assert theme["light"]["accent"] == "#2563EB" and theme["dark"]["background"] == "#000000"
    assert (theme["radius"], theme["font"], theme["dark_selector"]) == (".5rem", '"Inter", sans-serif', ".dark")


def test_light_only_theme(tmp_path):
    theme = load_theme(write(tmp_path, radius="0.625rem"))
    assert theme["dark"] is None and theme["dark_selector"] is None and theme["light"] == COLORS


@pytest.mark.parametrize("change, message", [
    ({"light": {**COLORS, "accent": "red"}}, "hex color"),
    ({"light": {**COLORS, "accent": "#9C7434; } body { display: none"}}, "hex color"),
    ({"light": {k: v for k, v in COLORS.items() if k != "muted"}}, "missing muted"),
    ({"light": {**COLORS, "acent": "#000000"}}, "unknown colors acent"),
    ({"light": None}, "light is missing"),
    ({"radius": "1rem; color: red"}, "radius"),
    ({"font": "Inter; } * { color: red"}, "font"),
    ({"dark": COLORS, "dark_selector": "body } * { color: red"}, "dark_selector"),
])
def test_broken_theme_stops_startup(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        load_theme(write(tmp_path, **change))


def test_broken_front_matter(tmp_path):
    (tmp_path / "THEME.md").write_text("---\nlight: [\n---\n")
    with pytest.raises(ValueError, match="valid YAML"):
        load_theme(tmp_path)


def test_theme_route(monkeypatch):
    from kohda.api.routes import system
    from kohda.main import create_app

    served = {"light": COLORS, "dark": None, "radius": "0.625rem", "font": None, "font_heading": None, "dark_selector": None}
    user = {"X-Kohda-Key": "svc-test", "X-Kohda-User": b64({"id": "u1", "name": "Sam", "email": "s@x.test", "role": "agent"})}
    with TestClient(create_app(model_factory=lambda: Script(replies=[], seen=[]))) as http:
        assert http.get("/theme").status_code == 401
        assert http.get("/theme", headers=user).json() == load_theme()  # whatever the SpaceMatch folder holds (or null)
        monkeypatch.setattr(system, "load_theme", lambda: served)
        assert http.get("/theme", headers=user).json() == served
