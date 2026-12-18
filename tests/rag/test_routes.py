"""The memories and Knowledge admin routes, per person and per role."""

from __future__ import annotations

from rag_support import ADMIN, AGENT_A, needs_db, rag_app

from kohda.rag.access import scope_of


@needs_db()
async def test_memory_routes_are_per_person(env):
    r = env["rag"]
    note, _ = await r.memories.add(scope_of(AGENT_A), "Prefers drafts in Urdu")
    async with rag_app() as http:
        ann, bob = {"X-Who": "ann"}, {"X-Who": "bob"}
        assert [m["content"] for m in (await http.get("/memories", headers=ann)).json()["items"]] == ["Prefers drafts in Urdu"]
        assert (await http.get("/memories", headers=bob)).json()["items"] == []
        assert (await http.patch(f"/memories/{note}", json={"content": "hijacked"}, headers=bob)).status_code == 404
        assert (await http.delete(f"/memories/{note}", headers=bob)).status_code == 404
        refused = await http.patch(f"/memories/{note}", json={"content": "my password is hunter2-Secret!"}, headers=ann)
        assert refused.status_code == 404  # no secrets as memories, even by editing
        assert (await http.patch(f"/memories/{note}", json={"content": "Prefers drafts in English"}, headers=ann)).status_code == 200
        assert (await http.get("/memories", headers=ann)).json()["items"][0]["content"] == "Prefers drafts in English"
        assert (await http.post("/feedback", json={"threadId": "t1", "rating": 1}, headers=ann)).json() == {"ok": True}
        assert (await http.delete(f"/memories/{note}", headers=ann)).status_code == 200
        assert (await http.get("/memories", headers=ann)).json()["items"] == []


@needs_db()
async def test_admin_knowledge_routes(env):
    import base64

    async with rag_app() as http:
        dee, olive, ann = {"X-Who": "dee"}, {"X-Who": "olive"}, {"X-Who": "ann"}
        for who in (ann, olive):  # agents and ops never reach the admin routes
            assert (await http.get("/admin/rag/status", headers=who)).status_code == 403
            assert (await http.get("/admin/rag/documents", headers=who)).status_code == 403
        text = "# Parking at the office\n\nVisitors park in the Lot B garage; validate tickets at the front desk."
        up = await http.post("/admin/rag/documents/upload", headers=dee, json={
            "title": "Office parking", "filename": "parking.md", "mimeType": "text/markdown",
            "contentBase64": base64.b64encode(text.encode()).decode(), "visibility": "staff"})
        assert up.status_code == 200 and up.json()["status"] == "created" and up.json()["chunks"] >= 1
        doc = up.json()["document"]
        fake_pdf = await http.post("/admin/rag/documents/upload", headers=dee, json={
            "title": "Not a PDF", "filename": "x.pdf", "mimeType": "application/pdf", "contentBase64": base64.b64encode(b"hello").decode()})
        assert fake_pdf.status_code == 400
        bad_name = await http.post("/admin/rag/documents/upload", headers=dee, json={
            "title": "Script", "filename": "run.sh", "mimeType": "text/plain", "contentBase64": base64.b64encode(b"echo").decode()})
        assert bad_name.status_code == 422

        r = env["rag"]
        park = "where do visitors park"
        assert "Lot B" in (await r.retriever.search(scope_of(ADMIN), park, log=False)).context
        assert "Lot B" not in (await r.retriever.search(scope_of(ADMIN, "slack_channel"), park, log=False)).context  # staff-only: not in a shared channel, even for an admin
        # An agent asking Kohda can't get the staff-only upload.
        assert not (await env["rag"].retriever.search(scope_of(AGENT_A), "where do visitors park", log=False)).hits

        listed = (await http.get("/admin/rag/documents", headers=dee)).json()["items"]
        assert any(d["id"] == doc and d["title"] == "Office parking" for d in listed)
        status = (await http.get("/admin/rag/status", headers=dee)).json()
        assert status["active"] and status["stats"]["documents"] >= 1
        assert (await http.delete(f"/admin/rag/documents/{doc}", headers=dee)).status_code == 200
        assert "Lot B" not in (await r.retriever.search(scope_of(ADMIN), park, log=False)).context
        for gone in ("/admin/rag/jobs", "/admin/rag/retrievals", "/admin/rag/knowledge-bases"):  # left to the kohda-rag command line
            assert (await http.get(gone, headers=dee)).status_code in (404, 405)
