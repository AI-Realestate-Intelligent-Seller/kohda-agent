"""The coding desk from a project chat. Kohda never pushes code itself: a change to the code becomes a coding task
(plan → build → pull request → preview → Approve), the same task the project page shows.

coding_status reads at once (everyone in the workspace). coding_start and coding_decide are changes: they wait for
Confirm, and only the workspace's owners and admins get them."""

from __future__ import annotations

from typing import Any

from kohda.coding import costs, migrations
from kohda.coding import service as desk
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.projects.github_source import valid_branch

ACTION = "kohda:coding"  # the Proposal path of a confirmed coding change (graph/builder.py runs it with run_action)
READS = ("coding_status",)
DECISIONS = ("build", "approve", "reject", "cancel", "changes", "replan")

STATUS_TOOL = {
    "name": "coding_status",
    "description": "This project's coding tasks: with no number, the recent ones; with a number, that task in full (its "
    "plan, progress, summary, pull request, checks, whether there is a preview to open on its card, and its time taken and cost, step by step). Use it to follow a task the person started.",
    "input_schema": {"type": "object", "properties": {"number": {"type": "integer", "description": "The task's number"}}},
}
START_TOOL = {
    "name": "coding_start",
    "description": "Start a coding task in this project: the way to change its code (you can't push or paste edits). "
    "A sealed AI developer reads the repository and writes a plan; the person then builds it, reviews a pull request "
    "and a preview, and approves the merge. Waits for Confirm.",
    "input_schema": {"type": "object", "properties": {
        "title": {"type": "string", "description": "What should change, in a short line"},
        "details": {"type": "string", "description": "Everything the person said about it: who it's for, how it should "
                    "work, what done looks like, files or screens you found in the code"},
        "base_branch": {"type": "string", "description": "Only if the person named one: the branch to start from and "
                        "merge into. Otherwise leave it out (the project's branch)."},
        "summary": {"type": "string", "description": "One line for the Confirm card"},
    }, "required": ["title", "summary"]},
}
DECIDE_TOOL = {
    "name": "coding_decide",
    "description": "Move a coding task on, when the person says so: build (the plan is ready), approve (merge the pull "
    "request), reject (close it), cancel, changes (ask the AI to change its work; give text) or replan (change the plan; "
    "text = only what should be different, or their answers to its questions: the first request stays part of it)."
    " Waits for Confirm.",
    "input_schema": {"type": "object", "properties": {
        "number": {"type": "integer"}, "action": {"type": "string", "enum": list(DECISIONS)},
        "text": {"type": "string", "description": "For changes and replan"},
        "summary": {"type": "string", "description": "One line for the Confirm card"},
    }, "required": ["number", "action", "summary"]},
}
LABELS = {"coding_start": "Start a coding task", "coding_decide": "Coding task"}


def manager(caller: Caller) -> bool:
    """Workspace owners and admins; in an app's chat, an app user whose verified email is one of them."""
    return caller.role in ("owner", "admin") or bool(caller.coder)


def as_member(caller: Caller) -> Caller:
    """Who the coding desk acts as: in an app's chat, the owner or admin the person is (their GitHub)."""
    if caller.channel != "panel":
        return caller
    ws = caller.id.partition(":")[0]
    return Caller(id=f"{ws}:{caller.coder}", name=caller.name, email=caller.email, role=caller.coder_role or "member",
                  headers={}, channel="web")


def tools_for(caller: Caller) -> list[dict[str, Any]]:
    return [STATUS_TOOL, START_TOOL, DECIDE_TOOL] if manager(caller) else [STATUS_TOOL]


def problem(name: str, args: dict, caller: Caller) -> str | None:
    """Checked before the Confirm card is shown."""
    if not manager(caller):
        return "Only the workspace's owner or admins can start or decide coding tasks."
    if name == "coding_start":
        if len(str(args.get("title") or "").strip()) < 3:
            return "Give the task a title."
        branch = str(args.get("base_branch") or "").strip()
        if branch and not valid_branch(branch):
            return "That isn't a valid branch name."
        return None
    if args.get("action") not in DECISIONS:
        return f"action must be one of {', '.join(DECISIONS)}."
    if args.get("action") in ("changes", "replan") and len(str(args.get("text") or "").strip()) < 3:
        return "Say what should change (text)."
    if not isinstance(args.get("number"), int):
        return "Give the task's number."
    return None


def _link(caller: Caller, project_id: str) -> str:
    ws = caller.id.partition(":")[0]
    return f"{settings().web_url.rstrip('/')}/w/{ws}/projects/{project_id}"


def _follow(caller: Caller, project_id: str) -> str:
    """Where the person watches a task: a live card, under the reply or in the Slack thread."""
    if caller.channel in ("web", "panel"):
        return ("A live card under your reply shows the plan, progress and preview, with the buttons to build, approve, "
                "ask for changes or reject, and a box for each question the plan has. Point them to it; never send them to another page or tell them to check back.")
    if caller.channel in ("slack_dm", "slack_channel"):
        return ("A live card in this Slack thread, right after your reply, shows the plan, progress and preview. Owners and admins "
                "decide with its buttons (build, approve, ask for changes, reject). Point them to it, don't repeat the plan, and "
                "never tell them to check back.")
    return f"Follow it with coding_status or on the project page: {_link(caller, project_id)}"


async def status(caller: Caller, project_id: str, args: dict) -> tuple[str, bool]:
    try:
        project = await desk.find(caller, project_id)
        number = args.get("number")
        if not number:
            tasks = await desk.repo().list(project.id)
            if not tasks:
                return "This project has no coding tasks yet.", False
            return "\n".join(f"#{t.number} {t.title}: {t.status} · time taken {costs.duration(costs.active_seconds(t))}"
                             f" · cost {costs.money(costs.task_cost(t))}" + (f" · PR {t.pr_url}" if t.pr_url else "")
                             for t in tasks[:15]), False
        task = await desk.sync(await desk.by_number(project.id, int(number)), project, force=True)
        out = {k: v for k, v in task.as_json().items() if k not in ("id", "projectId", "createdBy", "files")}
        out["log"] = [line["text"] for line in task.log[-12:]]
        out["files"] = [f"{f['status']} {f['path']}" for f in task.files[:60]]
        out["timeTaken"], out["totalTime"], out["cost"] = (costs.duration(costs.active_seconds(task)),
                                                           costs.duration(costs.total_seconds(task)),
                                                           costs.money(costs.task_cost(task)))
        out["phases"] = [f"{p['label']}: {costs.duration(p['seconds'])}, {costs.money(p['costUsd'])}" for p in out["phases"]]
        out.update(await desk.extras(task, project))
        out["follow"] = _follow(caller, project.id)
        return str(out), False
    except KohdaError as e:
        return e.message, True


async def run_action(caller: Caller, body: dict) -> tuple[bool, str]:
    """A confirmed change: body = {"tool", "args", "project"}."""
    args, project_id = body.get("args") or {}, str(body.get("project") or "")
    if not manager(caller):
        return False, "Only the workspace's owner or admins can do this."
    asked, caller = caller, as_member(caller)
    try:
        project = await desk.find(caller, project_id)
        if not manager(caller):
            return False, "Only the workspace's owner or admins can do this."
        follow = _follow(asked, project.id)
        if body.get("tool") == "coding_start":
            ws, _, user = caller.id.partition(":")
            task = await desk.create(ws, project, caller, user, str(args["title"]).strip()[:200],
                                     str(args.get("details") or "").strip()[:20_000],
                                     str(args.get("base_branch") or "").strip() or None)
            if task.status == "failed":
                return False, task.error or "The task didn't start."
            return True, (f"Task #{task.number} started: the AI is reading the code and writing a plan (a few "
                          f"minutes). It will merge into {task.base_branch}. {follow}")
        task = await desk.by_number(project.id, int(args["number"]))
        action, text = args["action"], str(args.get("text") or "").strip()
        if action == "build":
            task = await desk.build(task, project)
        elif action == "replan":
            task = await desk.replan(task, project, text)
        elif action == "changes":
            task = await desk.ask_changes(task, text)
        elif action == "approve":
            task = await desk.approve(task, project, caller)
        elif action == "reject":
            task = await desk.reject(task, project, caller)
        else:
            task = await desk.cancel(task)
        if action == "approve" and task.status == "building":
            return True, (f"Task #{task.number} isn't merged yet: newer code clashes with it. The AI is solving the conflict now; "
                          f"then it's ready to approve again. {follow}")
        if action == "approve" and task.ends_project and not await desk.repo().get(project.id, task.id):
            return True, f"Task #{task.number} is merged: the chatbot is out of the code, and the project is deleted from Kohda."
        database = migrations.note(task, project) if action == "approve" else ""
        return True, f"Task #{task.number} is now {task.status.replace('_', ' ')}. {database + ' ' if database else ''}{follow}"
    except KohdaError as e:
        return False, e.message
