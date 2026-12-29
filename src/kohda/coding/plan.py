"""The plan's own questions, so the person can answer each in a box, and what goes back to the AI."""

from __future__ import annotations

import re

MAX_QUESTIONS = 8
MAX_REQUEST = 20_000  # a request with everything asked since
_LABEL = re.compile(r"^(what you'll get|where|how i'll build it|questions|assumptions|size)\s*:\s*(.*)$", re.IGNORECASE)
_NONE = re.compile(r"^(none|no questions?|nothing|n/?a)\b[\s.!]*(at this (time|point)|for now|right now)?[\s.!]*$", re.IGNORECASE)


def questions_in(plan: str | None) -> list[str]:
    """The lines under "Questions:" (agent.plan_request asks for them so). [] when the AI has none."""
    out: list[str] = []
    inside = False
    for raw in (plan or "").replace("’", "'").splitlines():
        line = raw.strip()
        label = _LABEL.match(re.sub(r"^#+\s*|\*\*", "", line))
        if label:
            inside = label.group(1).lower() == "questions"
            line = label.group(2).strip()
        if not inside or not line:
            continue
        item = re.match(r"^(?:[-*•]|\d+[.)])\s+(.*)$", line)
        text = (item.group(1) if item else line).replace("**", "").strip()
        if _NONE.match(text):
            continue
        if item or label or not out:
            out.append(text)
        else:  # a long question goes on to the next line
            out[-1] = f"{out[-1]} {text}"
    return [q[:500] for q in out if q][:MAX_QUESTIONS]


def answers_text(answers: list[tuple[str, str]]) -> str:
    """What the person answered, for the AI. Those left empty are its own to decide."""
    lines = [f"- {q}\n  Answer: {a.strip() or 'Your choice: use your assumption.'}" for q, a in answers]
    return "Answers to the plan's questions (settled, don't ask them again):\n" + "\n".join(lines)
