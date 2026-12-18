"""skills: the agent folder's skills/*.md bodies and the AGENT.md sections listed under rag_sections.
Staff-only skills stay staff-only."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator

from kohda.agent_folder.skills import load_all
from kohda.rag.ingestion.sources.base import SourceDoc


def _sections(body: str) -> dict[str, str]:
    """Top-level (# ) sections of a Markdown body, by heading."""
    out: dict[str, str] = {}
    current = None
    for line in body.split("\n"):
        m = re.match(r"^#\s+(.+)$", line)
        if m:
            current = m.group(1).strip()
            out[current] = ""
        elif current:
            out[current] += line + "\n"
    return out


async def skills_docs(_: dict) -> AsyncIterator[SourceDoc]:
    agent, skills = load_all()
    for s in skills.values():
        # The endpoint list stays in the skill (it's what the tools enforce); the body explains the area.
        yield SourceDoc(identifier=f"skill:{s.name}", title=f"{agent.App} help: {s.title}", document_type="skill",
                        text=f"# {s.title}\n\n{s.description}\n\n{s.body}", metadata={"module": s.name, "origin": "kohda skill file"},
                        visibility="staff" if s.staff_only else "org")
    for title, text in _sections(agent.persona).items():
        if title in agent.rag_sections and text.strip():
            yield SourceDoc(identifier=f"agent:{title}", title=f"{agent.App}: {title}", document_type="skill",
                            text=f"# {title}\n\n{text.strip()}", metadata={"module": "navigation", "origin": "AGENT.md"})
