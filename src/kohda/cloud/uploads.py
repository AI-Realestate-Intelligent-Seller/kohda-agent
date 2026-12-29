"""Files in standalone Kohda, kept in its own database (cloud.uploads). The engine reaches them through
storage/uploads.py like it reaches the Hub's; app.start puts CloudUploads in place.

A chat's Caller id is "<workspace id>:<user id>", so a file is only ever read back by the same person in the same
workspace."""

from __future__ import annotations

from kohda.cloud.repository import CloudRepo
from kohda.core.caller import Caller
from kohda.storage.uploads import Purpose

MAX_BYTES = 20 * 1024 * 1024  # a file
WORKSPACE_BYTES = 300 * 1024 * 1024  # all of a workspace's files (the database is small for now)


def owner(caller: Caller) -> tuple[str, str] | None:
    workspace_id, _, user_id = caller.id.partition(":")
    return (workspace_id, user_id) if workspace_id and user_id else None


class CloudUploads:
    def __init__(self, repo: CloudRepo):
        self.repo = repo

    async def read(self, caller: Caller, upload_id: str, purpose: Purpose, max_bytes: int) -> tuple[bytes, str] | None:
        who = owner(caller)
        found = await self.repo.upload_data(upload_id, *who) if who else None
        if not found or found[0].size > max_bytes:
            return None
        return found[1], found[0].mime_type

    async def name(self, caller: Caller, upload_id: str) -> str | None:
        who = owner(caller)
        found = await self.repo.upload_data(upload_id, *who) if who else None
        return found[0].name if found else None

    async def save(self, caller: Caller, name: str, mime: str, data: bytes) -> dict | None:
        who = owner(caller)
        if not who or len(data) > MAX_BYTES or await self.repo.uploads_size(who[0]) + len(data) > WORKSPACE_BYTES:
            return None
        up = await self.repo.add_upload(who[0], who[1], "kohda", name, mime, data)
        return {"id": up.id, "name": up.name, "mimeType": up.mime_type, "size": up.size}
