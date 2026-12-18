"""The agent folder: AGENT.md and skills define the assistant; the SpaceMatch agent's own rules."""

from __future__ import annotations

from kohda.agent_folder.skills import load_all
from kohda.graph.tools import clean_buttons


def test_agent_folder_defines_the_assistant(tmp_path):
    """Another business = another folder: name, app, roles, blocked paths and skills all come from the files."""
    from kohda.agent_folder import skills as sk

    (tmp_path / "skills").mkdir()
    (tmp_path / "AGENT.md").write_text(
        "---\nname: Nova\napp: the Clinic Portal\ntimezone: Europe/London\napi: {prefix: /v2}\n"
        "roles: {staff: [nurse], admin: [owner]}\nblocked:\n  - DELETE ^/patients/[^/]+$\n---\nYou are Nova, for a clinic.\n"
    )
    (tmp_path / "skills" / "patients.md").write_text(
        "---\nname: patients\ntitle: Patients\ndescription: Patient records.\nendpoints:\n"
        "  - GET /patients/{id}\n  - DELETE /patients/{id}\n---\nHow patients work.\n"
    )
    agent, found = sk.load_all(tmp_path)
    assert (agent.name, agent.app, agent.App, agent.api_prefix) == ("Nova", "the Clinic Portal", "The Clinic Portal", "/v2")
    assert agent.staff_roles == {"nurse"} and agent.admin_roles == {"owner"}
    assert agent.is_blocked("DELETE", "/patients/p1") and not agent.is_blocked("GET", "/patients/p1")
    assert list(found) == ["patients"]


def test_spacematch_agent_rules():
    from kohda.agent_folder import skills as sk

    a = sk.agent()
    assert a.name == "Kohda" and a.staff_roles == {"admin", "ops"}
    staff_all = [s.name for s in sk.visible(True)]
    assert sk.check("PATCH", "/users/me", ["profile"], False)[1] is None
    assert sk.check("PATCH", "/users/u9", ["team-admin"], True)[1] is None
    assert "not available" in (sk.check("DELETE", "/users/u9", staff_all, True)[1] or "")
    assert "not available" in (sk.check("POST", "/card-payments/start", staff_all, True)[1] or "")
    prompt = sk.system_prompt(False)
    assert prompt.startswith("You are Kohda") and "the Hub's own API" in prompt and "{app}" not in prompt
    # The database tool: reading and previewing change nothing (no card); a real change always waits for Confirm.
    assert a.is_instant("POST", "/admin-db/query") and a.is_instant("POST", "/admin-db/preview")
    assert not a.is_instant("POST", "/admin-db/execute")
    assert sk.check("POST", "/admin-db/execute", ["database"], True)[1] is None
    # A task's database change goes live with Approve (itself behind Confirm); there's no separate route for it.
    assert sk.check("GET", "/coding/tasks/t1/database", ["coding-desk"], True)[1] is None
    assert "not in any skill" in (sk.check("POST", "/coding/tasks/t1/database", ["coding-desk"], True)[1] or "")
    # Calendar: a person's own (private: never in a shared channel). Making a connect link and copying now need no
    # card; adding an event or switching copying does. The sign-in itself and opening a link are the browser's.
    cal = next(s for s in sk.visible(False) if s.name == "calendar")
    assert cal.private and not cal.staff_only
    assert a.is_instant("POST", "/connect-links") and a.is_instant("POST", "/calendar/sync")
    assert not a.is_instant("POST", "/calendar/events") and not a.is_instant("PATCH", "/calendar/me")
    assert sk.check("POST", "/calendar/events", ["calendar"], False)[1] is None
    assert sk.check("POST", "/connect-links", ["connectors"], False)[1] is None
    assert sk.check("GET", "/listings/pick", ["connectors"], False)[1] is None
    con = next(s for s in sk.visible(False) if s.name == "connectors")
    assert '"app": "google-mail", "listingId"' in con.body
    assert a.is_blocked("GET", "/calendar/connect") and a.is_blocked("GET", "/connect-links/abc")
    assert "not in any skill" in (sk.check("POST", "/admin-db/execute", [s.name for s in sk.visible(False)], False)[1] or "")


def test_spacematch_cma_hands_over_the_pdf():
    body = load_all()[1]["cma"].body
    assert "/api/v1/cma-reports/{reportId}/pdf?view=1" in body
    ok = clean_buttons({"buttons": [{"label": "Open the PDF", "open": "/api/v1/cma-reports/abc/pdf?view=1"}]})
    assert isinstance(ok, list)
