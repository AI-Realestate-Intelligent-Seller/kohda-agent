"""Changes in an app through its REST API, from a fixed list of named actions (Follow Up Boss, Lofty, dotloop, GitHub).

Each Action says exactly which request it makes and which fields it takes, so the model can't make up a request, and the
Confirm card shows the action's name, what it is on, and every field. There are no deletes in these lists on purpose."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from kohda.connectors.http import ToolError, call, fail, text

ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")  # one piece of a path: a number, or GitHub's owner and repo names
Change = tuple[str, Callable[[Any, dict], Awaitable[tuple[bool, str]]], Callable[[dict], str | None]]


@dataclass(frozen=True)
class Action:
    method: str
    path: str  # its {names} are what the change is on, given in `on`
    fields: tuple[str, ...]  # what `data` may hold; () = anything (dotloop's loop details, which have sections)
    required: tuple[str, ...] = ()
    hint: str = ""

    @property
    def on(self) -> list[str]:
        return re.findall(r"\{(\w+)\}", self.path)


def tool(name: str, app: str, actions: dict[str, Action], more: str = "") -> dict[str, Any]:
    def line(title: str, a: Action) -> str:
        fields = ", ".join(f"{f}*" if f in a.required else f for f in a.fields) or "the fields to change"
        return f"\n- {title}: on {{{', '.join(a.on)}}}; data {{{fields}}}. {a.hint}" if a.on else f"\n- {title}: data {{{fields}}}. {a.hint}"

    return {
        "name": name,
        "description": f"Change something in the person's {app}, as them. Nothing happens yet: they see it on a Confirm card. "
        f"Look the record up first and use its real id; say who or what it is in the summary. {more}Actions (* = needed):"
        + "".join(line(t, a) for t, a in actions.items()),
        "input_schema": {"type": "object", "properties": {
            "action": {"type": "string", "enum": list(actions)},
            "on": {"type": "object", "description": "The ids the action names", "additionalProperties": {"type": ["string", "integer"]}},
            "data": {"type": "object", "description": "The fields to set"},
            "summary": {"type": "string", "description": "One plain sentence for the Confirm card, with the person's or record's name"}},
            "required": ["action", "data", "summary"]},
    }


def change(provider: str, api: Callable[[], str], actions: dict[str, Action], label: str,
           headers: dict[str, str] | None = None) -> Change:
    """The tool's entry in CHANGES: (card label, run it, check it)."""

    def check(args: dict) -> str | None:
        a = actions.get(str(args.get("action")))
        if not a:
            return f"action must be one of: {', '.join(actions)}."
        on, data = args.get("on") or {}, args.get("data")
        if not isinstance(on, dict) or not isinstance(data, dict) or not data:
            return "Give data: an object with the fields to set."
        wrong = [n for n in a.on if not ID.match(str(on.get(n) or "")) or ".." in str(on.get(n))]
        if wrong or set(on) - set(a.on):
            return f"{args['action']} needs on: {', '.join(a.on) or 'nothing'}."
        missing = [f for f in a.required if data.get(f) in (None, "", [])]
        if missing:
            return f"{args['action']} also needs: {', '.join(missing)}."
        extra = sorted(set(data) - set(a.fields)) if a.fields else []
        return f"{args['action']} doesn't take: {', '.join(extra)}. It takes: {', '.join(a.fields)}." if extra else None

    async def run(caller: Any, args: dict) -> tuple[bool, str]:
        if problem := check(args):
            return False, problem
        a = actions[args["action"]]
        path = a.path.format(**{k: str(v) for k, v in (args.get("on") or {}).items()})
        try:
            res = await call(caller, provider, a.method, f"{api()}{path}", json=args["data"], headers=headers or {})
        except ToolError as e:
            return False, str(e)
        if res.status_code not in (200, 201, 202, 204):
            return False, str(fail(res, args["action"]))
        try:
            body = res.json() if res.content else {}
        except ValueError:
            body = {}
        if isinstance(body, dict) and body.get("message") and body.get("code") not in (None, 0, 200, "0", "200"):
            return False, f"{args['action']} failed: {str(body['message'])[:300]}"  # Lofty can say 200 for a refusal
        return True, text({"done": args["action"], "answer": body})[:4000]

    return label, run, check
