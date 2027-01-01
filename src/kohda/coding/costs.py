"""What a coding task cost and how long it took, step by step.

Each step the AI runs (a plan, a new plan, the build, asked-for changes, solving a conflict) is one phase:
{kind, model, startedAt, finishedAt, base, tokens, costUsd}. `base` is the session's running totals when the step
started; each sync puts what the session used since then in `tokens` and prices it from settings().model_prices (a
model not listed there: what Anthropic reports for the session). "Time taken" is the phases added up (the time the AI
actually worked); the total time runs from the task's creation to its end. A task from before this has no phases:
None, which the pages show as "—".
"""

from __future__ import annotations

from datetime import UTC, datetime

from kohda.coding.models import OPEN, Task
from kohda.core.config import settings

TOKENS = ("input", "output", "cache_read", "cache_write")
LABELS = {"plan": "Plan", "replan": "New plan", "build": "Build", "changes": "Changes", "conflicts": "Solving a conflict"}


def _at(iso: str | None) -> datetime | None:
    try:
        at = datetime.fromisoformat(iso) if iso else None
    except ValueError:
        return None
    return at.replace(tzinfo=UTC) if at and not at.tzinfo else at


def cost_of(model: str, tokens: dict, reported: float = 0.0) -> float:
    """USD for these tokens at the model's price; `reported` (Anthropic's own figure) when the model has no price or
    the session gave no token counts."""
    price = settings().model_prices.get(model)
    if not price or not any(tokens.get(k) for k in TOKENS):
        return max(reported, 0.0)
    return sum(int(tokens.get(k) or 0) * float(price.get(k) or 0) for k in TOKENS) / 1_000_000


def start(task: Task, kind: str, at: str) -> None:
    """A new step: the one before it ends here."""
    end(task, at)
    task.phases.append({"kind": kind, "model": settings().coding_model, "startedAt": at, "finishedAt": None,
                        "base": dict(task.usage), "tokens": dict.fromkeys(TOKENS, 0), "costUsd": 0.0})


def end(task: Task, at: str) -> None:
    if task.phases and not task.phases[-1].get("finishedAt"):
        task.phases[-1]["finishedAt"] = at


def finish(task: Task, at: str) -> None:
    """The task is over (merged, rejected, cancelled, failed): the total time stops."""
    end(task, at)
    task.finished_at = task.finished_at or _at(at)


def update(task: Task, usage: dict, reported: float) -> None:
    """The session's running totals, as just read: what the open step used so far, and its cost."""
    task.usage = {**{k: int(usage.get(k) or 0) for k in TOKENS}, "reported": max(reported, float(task.usage.get("reported") or 0))}
    p = task.phases[-1] if task.phases else None
    if not p or p.get("finishedAt"):
        return
    base = p.get("base") or {}
    p["tokens"] = {k: max(task.usage[k] - int(base.get(k) or 0), 0) for k in TOKENS}
    p["costUsd"] = round(cost_of(p.get("model") or "", p["tokens"], task.usage["reported"] - float(base.get("reported") or 0)), 6)


def seconds(p: dict, now: datetime | None = None) -> float:
    began, ended = _at(p.get("startedAt")), _at(p.get("finishedAt")) or now or datetime.now(UTC)
    return max((ended - began).total_seconds(), 0.0) if began else 0.0


def active_seconds(task: Task, now: datetime | None = None) -> float | None:
    """Time taken: the steps the AI ran, added up. None for a task from before this was recorded."""
    return sum(seconds(p, now) for p in task.phases) if task.phases else None


def total_seconds(task: Task, now: datetime | None = None) -> float | None:
    """From the task's creation to its end (to now while it is open). None for an older finished task."""
    if not task.phases:
        return None
    ended = task.finished_at or (now or datetime.now(UTC) if task.status in OPEN else None)
    return max((ended - task.created_at).total_seconds(), 0.0) if ended else None


def task_cost(task: Task) -> float | None:
    """The steps' costs added up; for an older task, the cost it saved, if any."""
    if task.phases:
        return round(sum(float(p.get("costUsd") or 0) for p in task.phases), 6)
    return task.cost_usd if task.cost_usd > 0 else None


def phases_json(task: Task, now: datetime | None = None) -> list[dict]:
    return [{"kind": p["kind"], "label": LABELS.get(p["kind"], p["kind"]), "model": p.get("model"),
             "startedAt": p.get("startedAt"), "finishedAt": p.get("finishedAt"), "seconds": round(seconds(p, now)),
             "inputTokens": p["tokens"].get("input", 0), "outputTokens": p["tokens"].get("output", 0),
             "cacheReadTokens": p["tokens"].get("cache_read", 0), "cacheWriteTokens": p["tokens"].get("cache_write", 0),
             "costUsd": round(float(p.get("costUsd") or 0), 4)} for p in task.phases]


def summary_json(task: Task, now: datetime | None = None) -> dict:
    """A task's cost and time, for the pages and the chat."""
    cost, active, total = task_cost(task), active_seconds(task, now), total_seconds(task, now)
    return {"costUsd": None if cost is None else round(cost, 4), "timeSeconds": None if active is None else round(active),
            "totalSeconds": None if total is None else round(total)}


def stats(tasks: list[Task], now: datetime | None = None) -> dict:
    """Totals and averages. A task without data counts as a task, never as $0 or 0s: averages are over the tasks that
    have a cost (or a time), and a total with no data at all is None."""
    costs = [c for c in (task_cost(t) for t in tasks) if c is not None]
    times = [s for s in (active_seconds(t, now) for t in tasks) if s is not None]
    by_status: dict[str, int] = {}
    for t in tasks:
        by_status[t.status] = by_status.get(t.status, 0) + 1
    return {
        "tasks": len(tasks), "merged": by_status.get("merged", 0), "byStatus": by_status,
        "costUsd": round(sum(costs), 4) if costs else None, "seconds": round(sum(times)) if times else None,
        "avgCostUsd": round(sum(costs) / len(costs), 4) if costs else None,
        "avgSeconds": round(sum(times) / len(times)) if times else None,
    }


def money(usd: float | None) -> str:
    """"$0.38", "$0.0042" under a cent, "—" without data."""
    if usd is None:
        return "—"
    if usd <= 0:
        return "$0.00"
    return f"${usd:.4f}" if usd < 0.01 else f"${usd:.2f}"


def duration(s: float | None) -> str:
    """"45s", "4m 32s", "1h 12m", "—" without data."""
    if s is None:
        return "—"
    s = round(s)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60}s"
    return f"{s // 3600}h {s % 3600 // 60}m"
