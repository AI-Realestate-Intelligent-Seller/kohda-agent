"""Unpacking GitHub's archive of a commit, safely, keeping only what Kohda may read.

Only regular files are written: no links, devices or folders from the archive itself, no absolute paths, no "..".
Secret files (.env, keys, …: core/secrets.py) are never written at all; neither are binaries, files over the size
limit, or anything past the entry and total-size limits (when set; 0 = no limit). GitHub puts everything under one top folder
(owner-repo-sha/), which is dropped."""

from __future__ import annotations

import tarfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from kohda.core.secrets import excluded


class ArchiveError(Exception):
    """A sentence for the person: why the archive can't be used."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Limits:
    max_entries: int  # 0 = no limit
    max_total_bytes: int  # 0 = no limit
    max_file_bytes: int


@dataclass
class Unpacked:
    root: Path
    kept: int = 0
    bytes: int = 0
    skipped_secret: int = 0
    skipped_binary: int = 0
    skipped_large: int = 0
    skipped_other: int = 0  # links, devices, unsafe names
    examples: dict[str, list[str]] = field(default_factory=dict)  # a few skipped paths per reason, for the review page

    def note(self, reason: str, path: str) -> None:
        bucket = self.examples.setdefault(reason, [])
        if len(bucket) < 10:
            bucket.append(path)

    def as_json(self) -> dict:
        return {"filesKept": self.kept, "bytesKept": self.bytes, "skippedSecret": self.skipped_secret,
                "skippedBinary": self.skipped_binary, "skippedLarge": self.skipped_large, "skippedOther": self.skipped_other,
                "skippedExamples": self.examples}


def safe_relative(name: str) -> str | None:
    """The path inside the repo (top folder dropped), or None when it isn't a plain relative path."""
    p = PurePosixPath(name.replace("\\", "/"))
    if p.is_absolute() or any(part in ("..", "") for part in p.parts):
        return None
    parts = p.parts[1:]  # GitHub's owner-repo-sha/ folder
    if not parts or any(part.startswith("/") or ":" in part for part in parts):
        return None
    return "/".join(parts)


def looks_binary(head: bytes) -> bool:
    if b"\0" in head:
        return True
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as e:
        return e.start < len(head) - 4  # a character cut at the end of the sample is fine
    return False


def unpack(archive: Path, dest: Path, limits: Limits) -> Unpacked:
    out = Unpacked(root=dest)
    entries = 0
    try:
        with tarfile.open(archive, mode="r:gz") as tar:
            for member in tar:
                entries += 1
                if limits.max_entries and entries > limits.max_entries:
                    raise ArchiveError("repo_too_large", f"The repository has more than {limits.max_entries:,} files and "
                                                         "folders, the most Kohda reads.")
                if member.isdir():
                    continue
                rel = safe_relative(member.name)
                if rel is None or not member.isfile():
                    if member.name.count("/") or member.issym() or member.islnk():
                        out.skipped_other += 1
                        out.note("other", member.name.split("/", 1)[-1])
                    continue
                if excluded(rel):
                    out.skipped_secret += 1
                    out.note("secret or build", rel)
                    continue
                if member.size > limits.max_file_bytes:
                    out.skipped_large += 1
                    out.note("large", rel)
                    continue
                if limits.max_total_bytes and out.bytes + member.size > limits.max_total_bytes:
                    raise ArchiveError("repo_too_large", f"The repository's files come to more than "
                                                         f"{limits.max_total_bytes // (1 << 20)} MB, the most Kohda reads.")
                source = tar.extractfile(member)
                if source is None:
                    out.skipped_other += 1
                    continue
                data = source.read(limits.max_file_bytes + 1)
                if looks_binary(data[:8000]):
                    out.skipped_binary += 1
                    continue
                target = dest.joinpath(*rel.split("/"))
                if not target.resolve().is_relative_to(dest.resolve()):
                    out.skipped_other += 1
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                out.kept += 1
                out.bytes += len(data)
    except (tarfile.TarError, EOFError, OSError) as e:
        raise ArchiveError("bad_archive", f"GitHub's archive couldn't be read ({e.__class__.__name__}). Try again.") from e
    return out
