"""A coding task and its states."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from kohda.coding.plan import questions_in

Status = Literal["planning", "plan_ready", "building", "ready", "merged", "rejected", "failed", "cancelled"]
WORKING: tuple[Status, ...] = ("planning", "building")  # the AI is busy: the page polls and Kohda syncs
OPEN: tuple[Status, ...] = ("planning", "plan_ready", "building", "ready")  # not finished yet
MAX_LOG = 200


@dataclass
class Task:
    id: str
    workspace_id: str
    project_id: str
    number: int
    created_by: str | None
    title: str
    details: str
    status: Status
    base_branch: str
    branch: str
    created_at: datetime
    updated_at: datetime
    session_id: str | None = None
    plan_file: str | None = None
    plan: str | None = None
    summary: str | None = None
    files: list[dict] = field(default_factory=list)
    log: list[dict] = field(default_factory=list)
    events_since: str | None = None
    output_id: str | None = None
    head_sha: str | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    merged_sha: str | None = None
    cost_usd: float = 0.0
    error: str | None = None
    extra: list[dict] = field(default_factory=list)  # the project's other repos: [{repo, baseBranch, headSha, prNumber, ...}]
    ends_project: bool = False  # it takes the chatbot out of the code: merging it deletes the project (projects/removal.py)
    phases: list[dict] = field(default_factory=list)  # each step the AI ran, with its tokens, cost and times (costs.py)
    usage: dict = field(default_factory=dict)  # the session's running totals, as last read
    finished_at: datetime | None = None  # merged, rejected, cancelled or failed

    def note(self, at: str, text: str) -> None:
        if self.log and self.log[-1]["text"] == text:
            return
        self.log.append({"at": at, "text": text})
        del self.log[:-MAX_LOG]

    def as_json(self) -> dict:
        from kohda.coding import costs

        return {
            "id": self.id, "projectId": self.project_id, "number": self.number, "title": self.title,
            "details": self.details, "status": self.status, "baseBranch": self.base_branch, "branch": self.branch,
            "plan": self.plan, "questions": questions_in(self.plan) if self.status == "plan_ready" else [], "summary": self.summary, "files": self.files, "log": self.log,
            "headSha": self.head_sha, "prNumber": self.pr_number, "prUrl": self.pr_url, "mergedSha": self.merged_sha,
            "repos": self.extra, "error": self.error, "createdBy": self.created_by,
            "endsProject": self.ends_project, **costs.summary_json(self), "reportedCostUsd": round(self.cost_usd, 4),
            "phases": costs.phases_json(self), "finishedAt": self.finished_at.isoformat() if self.finished_at else None,
            "createdAt": self.created_at.isoformat(), "updatedAt": self.updated_at.isoformat(),
        }
