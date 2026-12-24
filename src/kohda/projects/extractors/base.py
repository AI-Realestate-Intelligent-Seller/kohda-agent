"""What every extractor shares: which files it wants, and line numbers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Extractor:
    name: str
    wants: Callable[[str], bool]  # file path → read it?
    run: Callable[[str, str], list[Any]]  # (path, text) → findings


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def ext(*suffixes: str) -> Callable[[str], bool]:
    return lambda path: path.lower().endswith(suffixes)


def join_paths(prefix: str, path: str) -> str:
    """'/api' + '/tasks/:id' → '/api/tasks/:id'; '' + 'tasks' → '/tasks'."""
    joined = "/".join(p.strip("/") for p in (prefix, path) if p and p.strip("/"))
    return "/" + joined
