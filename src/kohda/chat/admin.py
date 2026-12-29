"""What admins see about Kohda: the settings, the action log, usage and cost, and its keys."""

from __future__ import annotations

from kohda.chat.presenter import fields_of, skill_title
from kohda.chat.rules import Rules, current
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.trace import traced_methods
from kohda.panel.service import ACTION as APP_ACTION
from kohda.rag.config import VOYAGE_PRICES, rag_settings
from kohda.storage.store import Store

# USD per million tokens: input, output, cache read, cache write (5-minute). For the admin estimate only.
RATES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4, 20, 0.2, 5),
    "claude-sonnet-5-5": (2, 10, 0.1, 2.5),
    "claude-haiku-5-5": (0.1, 0.5, 0.01, 0.125),
}
# USD per web search (the words it finds are billed as input tokens on top).
SEARCH_COST = 0.01


@traced_methods
class AdminService:
    def __init__(self, store: Store):
        self.store = store


    async def rules(self) -> dict:
        rules, saved = await current(self.store)
        return {**rules.model_dump(), "updatedBy": saved["updated_by"] if saved else None,
                "updatedAt": saved["updated_at"].isoformat() if saved else None}

    async def save_rules(self, caller: Caller, rules: Rules) -> dict:
        await self.store.save_rules(rules.model_dump(), caller.name)
        return await self.rules()

    async def key_status(self, days: int) -> dict:
        """Kohda's own keys (set + last 4 characters, never the key) and what it spent with each over `days` (the admin
        panel's API keys page). Voyage = embeddings + reranking; Anthropic = the rest (None when the model's price is unknown)."""
        s, r = settings(), rag_settings()
        people = (await self.usage(days))["people"]
        voyage = sum(p["ragCost"] for p in people)
        known = all(p["cost"] is not None for p in people)

        def tail(key: str) -> dict:
            key = (key or "").strip()
            return {"set": bool(key), "last4": key[-4:] if key else None}

        return {
            "anthropic": {**tail(s.anthropic_api_key), "model": s.model,
                          "costUsd": round(sum(p["cost"] - p["ragCost"] for p in people), 4) if known else None},
            "voyage": {**tail(r.voyage_api_key), "model": r.embedding_model, "enabled": r.enabled,
                       "tokens": sum(p["embeddingTokens"] + p["rerankTokens"] for p in people), "costUsd": round(voyage, 4)},
        }

    async def action_log(self) -> list[dict]:
        return [
            {"id": a["id"], "threadId": a["thread_id"], "userName": a["user_name"], "userEmail": a["user_email"],
             "tool": f"{a['method']} {a['path']}", "label": skill_title(a["skill"]), "summary": a["summary"],
             "fields": fields_of(a["body"]), "status": a["status"], "result": a["result"],
             "createdAt": a["created_at"].isoformat(), "decidedAt": a["decided_at"].isoformat() if a["decided_at"] else None}
            for a in await self.store.action_log()
        ]

    async def app_actions(self, users: list[str]) -> list[dict]:
        """An app's log for its own admins: what its people had Kohda change. Only what was done in the app is spelled
        out. Anything else (their own Gmail, say) shows that it happened, never what was in it."""
        out = []
        for a in await self.store.action_log(users=users):
            own = a["path"] == APP_ACTION
            out.append({"id": a["id"], "userName": a["user_name"], "userEmail": a["user_email"], "label": a["skill"],
                        "summary": a["summary"] if own else a["skill"], "inApp": own,
                        "fields": fields_of((a["body"] or {}).get("body")) if own else [], "status": a["status"],
                        "result": a["result"] if own else None, "createdAt": a["created_at"].isoformat(),
                        "decidedAt": a["decided_at"].isoformat() if a["decided_at"] else None})
        return out

    async def usage(self, days: int, users: list[str] | None = None) -> dict:
        s = settings()
        rate = RATES.get(s.model)
        people = []
        for r in await self.store.usage(days, users):
            p = {"name": r["name"], "email": r["email"], "questions": int(r["questions"] or 0), "input": int(r["input"] or 0),
                 "output": int(r["output"] or 0), "cacheRead": int(r["cache_read"] or 0), "cacheWrite": int(r["cache_write"] or 0),
                 "searches": int(r["searches"] or 0)}
            p["embeddingTokens"], p["rerankTokens"], p["retrievals"] = (int(r.get(k) or 0) for k in ("embedding_tokens", "rerank_tokens", "retrievals"))
            rag_cost = (p["embeddingTokens"] * VOYAGE_PRICES.get(rag_settings().embedding_model, 0)
                        + p["rerankTokens"] * VOYAGE_PRICES.get(rag_settings().rerank_model_name, 0)) / 1e6
            p["cost"] = ((p["input"] * rate[0] + p["output"] * rate[1] + p["cacheRead"] * rate[2] + p["cacheWrite"] * rate[3]) / 1e6
                         + p["searches"] * SEARCH_COST + rag_cost) if rate else None
            p["ragCost"] = rag_cost
            people.append(p)
        people.sort(key=lambda p: (-(p["cost"] or 0), -p["questions"]))
        return {
            "days": days, "model": s.model, "enabled": bool(s.anthropic_api_key), "people": people,
            "totals": {"questions": sum(p["questions"] for p in people), "actionsRun": await self.store.actions_run(days, users),
                       "searches": sum(p["searches"] for p in people),
                       "retrievals": sum(p["retrievals"] for p in people), "embeddingTokens": sum(p["embeddingTokens"] for p in people),
                       "cost": sum(p["cost"] or 0 for p in people) if rate else None},
        }
