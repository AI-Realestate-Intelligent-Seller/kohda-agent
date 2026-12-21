"""What the sandbox is doing right now, for the chat's activity list while Kohda works (chat/service._stream).

The reply streams in pieces: a sandbox call opens (server_tool_use, name bash_code_execution or
text_editor_code_execution), its input arrives in bits (input_json_delta), then its result (…_tool_result, with a
return code). SandboxProgress reads those pieces and names the current step in plain words:

  Setting up a secure sandbox…      the first call of a question, while Anthropic makes the container (or
  Opening the sandbox…              reopens the one this chat still has)
  Installing tools in the sandbox…  pip / apt
  Running Python in the sandbox…    python …
  Running a command in the sandbox… anything else in bash
  Writing report.xlsx…              the file editor: create / edit / read a file
  Checking the results…             a result came back fine
  Fixing an error and trying again… a command failed (Claude usually tries again)
  Saving the files to your chat…    after the reply, while its files are handed over (graph/builder.py)

One line that changes, not one per call: a question can run dozens of commands.
"""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import Any

from kohda.graph.sandbox import CODE_NAMES

SETTING_UP = "Setting up a secure sandbox…"
OPENING = "Opening the sandbox…"
INSTALLING = "Installing tools in the sandbox…"
PYTHON = "Running Python in the sandbox…"
COMMAND = "Running a command in the sandbox…"
LOOKING = "Looking through the sandbox files…"
FILES = "Working on files in the sandbox…"
CHECKING = "Checking the results…"
FIXING = "Fixing an error and trying again…"
SAVING_FILES = "Saving the files to your chat…"

_COMMAND = re.compile(r'"command"\s*:\s*"((?:[^"\\]|\\.)*)')
_PATH = re.compile(r'"path"\s*:\s*"((?:[^"\\]|\\.)*)"')
_EDITOR = {"create": "Writing {name}…", "str_replace": "Editing {name}…", "insert": "Editing {name}…", "view": "Reading {name}…"}


def _bash(command: str) -> str:
    c = command.strip().lower()
    if re.search(r"\b(pip3?|uv pip|apt(-get)?|npm|conda)\s+install\b", c):
        return INSTALLING
    if re.match(r"(cd [^;&]+(&&|;)\s*)?python3?\b", c):
        return PYTHON
    if re.match(r"(ls|cat|head|tail|find|tree|wc|file|du)\b", c):
        return LOOKING
    return COMMAND


def _name(path: str) -> str:
    name = PurePosixPath(path).name.strip()
    return name if 0 < len(name) <= 48 else "a file"


class SandboxProgress:
    """Feed it each streamed piece of the reply; it returns the new step when the sandbox moves on (else None)."""

    def __init__(self, reusing: bool = False) -> None:
        self.reusing = reusing  # this chat's container is still alive: it's opened, not made
        self.first: int | None = None  # the question's first sandbox call (its index): "setting up" until it answers
        self.calls: dict[int, tuple[str, str]] = {}  # block index → (tool name, its input so far)
        self.label: str | None = None

    def feed(self, content: Any) -> str | None:
        before = self.label
        for position, b in enumerate(content if isinstance(content, list) else []):
            if not isinstance(b, dict):
                continue
            # Streamed pieces carry their block's index; a whole reply (not streamed) has the blocks in order.
            kind, index = str(b.get("type", "")), b.get("index", position)
            if kind == "server_tool_use" and b.get("name") in CODE_NAMES and isinstance(index, int):
                given = b.get("input") or {}
                self.calls[index] = (b["name"], json.dumps(given) if given else "")
                if self.first is None:
                    self.first = index
                    self.label = OPENING if self.reusing else SETTING_UP
                else:
                    self.label = self._describe(index)
            elif kind == "input_json_delta" and index in self.calls:
                name, so_far = self.calls[index]
                self.calls[index] = (name, so_far + str(b.get("partial_json") or ""))
                if index != self.first:
                    self.label = self._describe(index)
            elif kind in ("bash_code_execution_tool_result", "text_editor_code_execution_tool_result"):
                result = b.get("content") if isinstance(b.get("content"), dict) else {}
                failed = "error" in str(result.get("type", "")) or (result.get("return_code") not in (None, 0))
                self.label = FIXING if failed else CHECKING
        return self.label if self.label != before else None

    def _describe(self, index: int) -> str:
        name, so_far = self.calls[index]
        if name == "bash_code_execution":
            m = _COMMAND.search(so_far)
            return _bash(m.group(1)) if m else COMMAND
        command, path = _COMMAND.search(so_far), _PATH.search(so_far)
        template = _EDITOR.get(command.group(1)) if command else None
        if template and path:
            return template.format(name=_name(path.group(1)))
        return FILES

    def reply_done(self) -> None:
        """A reply finished: its calls are over. The next reply's first call isn't "setting up" any more."""
        self.calls.clear()
        self.label = None
        if self.first is not None:
            self.reusing, self.first = True, -1
