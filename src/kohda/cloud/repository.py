"""Where standalone Kohda keeps people, sessions and workspaces: Postgres (the `cloud` schema, made by
`uv run kohda-cloud migrate`), or memory for tests and quick local runs without a database."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from psycopg.types.json import Jsonb

from kohda.cloud.models import (Connection, ConnectorProvider, Invite, InviteRole, Member, Tokens, Profile, Role, Upload, UploadSource, User, Workspace, new_id,
                                now)
from kohda.core.trace import traced_methods

TOUCH_EVERY = timedelta(minutes=10)  # how often a session's last_seen_at is written


class CloudRepo(Protocol):
    async def ready(self) -> str | None: ...
    async def sign_in(self, profile: Profile) -> User: ...
    async def user(self, user_id: str) -> User | None: ...
    async def add_session(self, user_id: str, token_hash: str, expires_at: datetime, user_agent: str | None) -> None: ...
    async def session_user(self, token_hash: str) -> User | None: ...
    async def end_session(self, token_hash: str) -> None: ...
    async def workspaces(self, user_id: str) -> list[Workspace]: ...
    async def workspace(self, workspace_id: str, user_id: str) -> Workspace | None: ...
    async def create_workspace(self, user_id: str, name: str) -> Workspace: ...
    async def rename_workspace(self, workspace_id: str, name: str) -> None: ...
    async def members(self, workspace_id: str) -> list[Member]: ...
    async def add_upload(self, workspace_id: str, user_id: str, source: UploadSource, name: str, mime: str, data: bytes) -> Upload: ...
    async def upload_data(self, upload_id: str, workspace_id: str, user_id: str) -> tuple[Upload, bytes] | None: ...
    async def uploads(self, workspace_id: str, user_id: str, source: UploadSource | None, limit: int) -> list[Upload]: ...
    async def uploads_size(self, workspace_id: str) -> int: ...
    async def workspace_settings(self, workspace_id: str) -> dict: ...
    async def save_workspace_settings(self, workspace_id: str, data: dict) -> None: ...
    async def add_invite(self, workspace_id: str, email: str, role: InviteRole, token_hash: str, invited_by: str,
                         expires_at: datetime) -> Invite: ...
    async def invites(self, workspace_id: str) -> list[Invite]: ...
    async def invite_by_token(self, token_hash: str) -> Invite | None: ...
    async def revoke_invite(self, workspace_id: str, invite_id: str) -> bool: ...
    async def accept_invite(self, invite: Invite, user_id: str) -> None: ...
    async def set_role(self, workspace_id: str, user_id: str, role: Role) -> None: ...
    async def remove_member(self, workspace_id: str, user_id: str) -> None: ...
    async def save_connection(self, workspace_id: str, user_id: str, provider: ConnectorProvider, account: str, scopes: str,
                              tokens: Tokens, key: str) -> None: ...
    async def connections(self, workspace_id: str, user_id: str) -> list[Connection]: ...
    async def connection_tokens(self, workspace_id: str, user_id: str, provider: str, key: str) -> Tokens | None: ...
    async def update_access(self, workspace_id: str, user_id: str, provider: str, access: str, expires_at: datetime | None,
                            key: str) -> None: ...
    async def delete_connection(self, workspace_id: str, user_id: str, provider: str) -> bool: ...


UPLOAD_COLUMNS = "id, name, mime_type, size, source, created_at"

INVITE_SELECT = ("select i.id, i.workspace_id, w.name as workspace_name, i.email, i.role, u.name as invited_by, i.created_at,"
                 " i.expires_at, i.accepted_at from cloud.invites i join cloud.workspaces w on w.id = i.workspace_id"
                 " left join cloud.users u on u.id = i.invited_by")


def _invite(row: dict) -> Invite:
    return Invite(id=row["id"], workspace_id=row["workspace_id"], workspace_name=row["workspace_name"], email=row["email"],
                  role=row["role"], invited_by=row["invited_by"], created_at=row["created_at"], expires_at=row["expires_at"],
                  accepted_at=row["accepted_at"])


def _upload(row: dict) -> Upload:
    return Upload(id=row["id"], name=row["name"], mime_type=row["mime_type"], size=int(row["size"]), source=row["source"],
                  created_at=row["created_at"])


def _user(row: dict) -> User:
    return User(id=row["id"], email=row["email"], name=row["name"], avatar_url=row.get("avatar_url"),
                panel_project=row.get("panel_project_id"), app_role=row.get("app_role") or "",
                email_verified=bool(row.get("email_verified")))


# ---------------------------------------------------------------- Postgres


@traced_methods
class PostgresCloudRepo:
    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def _one(self, sql: str, *args: Any) -> dict | None:
        rows = await self._all(sql, *args)
        return rows[0] if rows else None

    async def ready(self) -> str | None:
        """None when the cloud schema is there; otherwise what to do."""
        from kohda.cloud import migrate

        async with self.pool.connection() as conn:
            done = await migrate.applied(conn)
        missing = [f.stem for f in migrate.pending_files() if f.stem not in done]
        if not missing:
            return None
        if not done:
            return "The cloud tables are missing: run `uv run kohda-cloud migrate`."
        return f"Database migrations are pending ({', '.join(missing)}): run `uv run kohda-cloud migrate`."

    async def sign_in(self, profile: Profile) -> User:
        async with self.pool.connection() as conn, conn.transaction():
            cur = await conn.execute("select user_id from cloud.identities where provider = %s and subject = %s",
                                     (profile.provider, profile.subject))
            found = await cur.fetchone()
            user_id = found["user_id"] if found else None
            if not user_id:
                cur = await conn.execute("select id from cloud.users where lower(email) = lower(%s) and kind = 'member'", (profile.email,))
                same = await cur.fetchone()
                user_id = same["id"] if same else new_id("usr")
                if not same:
                    await conn.execute("insert into cloud.users (id, email, name, avatar_url) values (%s, %s, %s, %s)",
                                       (user_id, profile.email, profile.name, profile.avatar_url))
                await conn.execute("insert into cloud.identities (provider, subject, user_id, email) values (%s, %s, %s, %s)",
                                   (profile.provider, profile.subject, user_id, profile.email))
            cur = await conn.execute(
                "update cloud.users set name = coalesce(nullif(%s, ''), name), avatar_url = coalesce(%s, avatar_url),"
                " last_sign_in_at = now(), updated_at = now() where id = %s returning id, email, name, avatar_url",
                (profile.name, profile.avatar_url, user_id))
            return _user(await cur.fetchone())

    async def user(self, user_id: str) -> User | None:
        row = await self._one("select id, email, name, avatar_url, panel_project_id, app_role, email_verified from cloud.users where id = %s",
                              user_id)
        return _user(row) if row else None

    async def add_session(self, user_id: str, token_hash: str, expires_at: datetime, user_agent: str | None) -> None:
        await self._all("insert into cloud.sessions (id, token_hash, user_id, user_agent, expires_at) values (%s, %s, %s, %s, %s)",
                        new_id("ses"), token_hash, user_id, (user_agent or "")[:300] or None, expires_at)

    async def session_user(self, token_hash: str) -> User | None:
        row = await self._one(
            "select u.id, u.email, u.name, u.avatar_url, u.panel_project_id, u.app_role, u.email_verified, s.last_seen_at"
            " from cloud.sessions s join cloud.users u on u.id = s.user_id"
            " where s.token_hash = %s and s.expires_at > now()", token_hash)
        if not row:
            return None
        if row["last_seen_at"] < now() - TOUCH_EVERY:
            await self._all("update cloud.sessions set last_seen_at = now() where token_hash = %s", token_hash)
        return _user(row)

    async def end_session(self, token_hash: str) -> None:
        await self._all("delete from cloud.sessions where token_hash = %s", token_hash)

    async def workspaces(self, user_id: str) -> list[Workspace]:
        rows = await self._all(
            "select w.id, w.name, w.created_at, m.role from cloud.workspaces w join cloud.workspace_members m on m.workspace_id = w.id"
            " where m.user_id = %s order by w.created_at", user_id)
        return [Workspace(id=r["id"], name=r["name"], role=r["role"], created_at=r["created_at"]) for r in rows]

    async def workspace(self, workspace_id: str, user_id: str) -> Workspace | None:
        row = await self._one(
            "select w.id, w.name, w.created_at, m.role from cloud.workspaces w join cloud.workspace_members m on m.workspace_id = w.id"
            " where w.id = %s and m.user_id = %s", workspace_id, user_id)
        return Workspace(id=row["id"], name=row["name"], role=row["role"], created_at=row["created_at"]) if row else None

    async def create_workspace(self, user_id: str, name: str) -> Workspace:
        workspace_id = new_id("wsp")
        async with self.pool.connection() as conn, conn.transaction():
            cur = await conn.execute("insert into cloud.workspaces (id, name, created_by) values (%s, %s, %s) returning created_at",
                                     (workspace_id, name, user_id))
            created = (await cur.fetchone())["created_at"]
            await conn.execute("insert into cloud.workspace_members (workspace_id, user_id, role) values (%s, %s, 'owner')",
                               (workspace_id, user_id))
        return Workspace(id=workspace_id, name=name, role="owner", created_at=created)

    async def rename_workspace(self, workspace_id: str, name: str) -> None:
        await self._all("update cloud.workspaces set name = %s, updated_at = now() where id = %s", name, workspace_id)

    async def members(self, workspace_id: str) -> list[Member]:
        rows = await self._all(
            "select u.id, u.email, u.name, u.avatar_url, m.role, m.created_at from cloud.workspace_members m"
            " join cloud.users u on u.id = m.user_id where m.workspace_id = %s order by m.created_at", workspace_id)
        return [Member(user=_user(r), role=r["role"], joined_at=r["created_at"]) for r in rows]

    async def add_upload(self, workspace_id: str, user_id: str, source: UploadSource, name: str, mime: str, data: bytes) -> Upload:
        row = await self._one(
            f"insert into cloud.uploads (id, workspace_id, user_id, source, name, mime_type, size, data) values"
            f" (%s, %s, %s, %s, %s, %s, %s, %s) returning {UPLOAD_COLUMNS}",
            "up:" + new_id("f").removeprefix("f_"), workspace_id, user_id, source, name, mime, len(data), data)
        return _upload(row)

    async def upload_data(self, upload_id: str, workspace_id: str, user_id: str) -> tuple[Upload, bytes] | None:
        row = await self._one(f"select {UPLOAD_COLUMNS}, data from cloud.uploads where id = %s and workspace_id = %s and user_id = %s",
                              upload_id, workspace_id, user_id)
        return (_upload(row), bytes(row["data"])) if row else None

    async def uploads(self, workspace_id: str, user_id: str, source: UploadSource | None, limit: int) -> list[Upload]:
        rows = await self._all(
            f"select {UPLOAD_COLUMNS} from cloud.uploads where workspace_id = %s and user_id = %s and (%s::text is null or source = %s)"
            " order by created_at desc limit %s", workspace_id, user_id, source, source, limit)
        return [_upload(r) for r in rows]

    async def uploads_size(self, workspace_id: str) -> int:
        row = await self._one("select coalesce(sum(size), 0) as n from cloud.uploads where workspace_id = %s", workspace_id)
        return int(row["n"]) if row else 0


    # ---- workspace settings, invites, members

    async def workspace_settings(self, workspace_id: str) -> dict:
        row = await self._one("select settings from cloud.workspaces where id = %s", workspace_id)
        return dict(row["settings"] or {}) if row else {}

    async def save_workspace_settings(self, workspace_id: str, data: dict) -> None:
        await self._all("update cloud.workspaces set settings = %s, updated_at = now() where id = %s", Jsonb(data), workspace_id)

    async def add_invite(self, workspace_id: str, email: str, role: InviteRole, token_hash: str, invited_by: str,
                         expires_at: datetime) -> Invite:
        invite_id = new_id("inv")
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("delete from cloud.invites where workspace_id = %s and lower(email) = lower(%s) and accepted_at is null",
                               (workspace_id, email))
            await conn.execute("insert into cloud.invites (id, workspace_id, email, role, token_hash, invited_by, expires_at)"
                               " values (%s, %s, %s, %s, %s, %s, %s)", (invite_id, workspace_id, email, role, token_hash, invited_by, expires_at))
        found = await self._one(f"{INVITE_SELECT} where i.id = %s", invite_id)
        assert found
        return _invite(found)

    async def invites(self, workspace_id: str) -> list[Invite]:
        rows = await self._all(f"{INVITE_SELECT} where i.workspace_id = %s and i.accepted_at is null and i.expires_at > now()"
                               " order by i.created_at desc", workspace_id)
        return [_invite(r) for r in rows]

    async def invite_by_token(self, token_hash: str) -> Invite | None:
        row = await self._one(f"{INVITE_SELECT} where i.token_hash = %s", token_hash)
        return _invite(row) if row else None

    async def revoke_invite(self, workspace_id: str, invite_id: str) -> bool:
        rows = await self._all("delete from cloud.invites where id = %s and workspace_id = %s and accepted_at is null returning id",
                               invite_id, workspace_id)
        return bool(rows)

    async def accept_invite(self, invite: Invite, user_id: str) -> None:
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("insert into cloud.workspace_members (workspace_id, user_id, role) values (%s, %s, %s)"
                               " on conflict (workspace_id, user_id) do nothing", (invite.workspace_id, user_id, invite.role))
            await conn.execute("update cloud.invites set accepted_at = now(), accepted_by = %s where id = %s", (user_id, invite.id))

    async def set_role(self, workspace_id: str, user_id: str, role: Role) -> None:
        await self._all("update cloud.workspace_members set role = %s where workspace_id = %s and user_id = %s", role, workspace_id, user_id)

    async def remove_member(self, workspace_id: str, user_id: str) -> None:
        await self._all("delete from cloud.workspace_members where workspace_id = %s and user_id = %s", workspace_id, user_id)


    # ---- connected accounts (tokens encrypted in the database with pgcrypto; the key comes from Kohda's settings)

    async def save_connection(self, workspace_id: str, user_id: str, provider: ConnectorProvider, account: str, scopes: str,
                              tokens: Tokens, key: str) -> None:
        await self._all(
            "insert into cloud.connections (id, workspace_id, user_id, provider, account, scopes, access_token, refresh_token,"
            " expires_at) values (%s, %s, %s, %s, %s, %s, extensions.pgp_sym_encrypt(%s, %s),"
            " case when %s::text is null then null else extensions.pgp_sym_encrypt(%s, %s) end, %s)"
            " on conflict (workspace_id, user_id, provider) do update set account = excluded.account, scopes = excluded.scopes,"
            " access_token = excluded.access_token, refresh_token = coalesce(excluded.refresh_token, cloud.connections.refresh_token),"
            " expires_at = excluded.expires_at, updated_at = now()",
            new_id("con"), workspace_id, user_id, provider, account, scopes, tokens.access, key, tokens.refresh, tokens.refresh, key,
            tokens.expires_at)

    async def connections(self, workspace_id: str, user_id: str) -> list[Connection]:
        rows = await self._all("select provider, account, scopes, created_at from cloud.connections where workspace_id = %s"
                               " and user_id = %s order by provider", workspace_id, user_id)
        return [Connection(provider=r["provider"], account=r["account"], scopes=r["scopes"], created_at=r["created_at"]) for r in rows]

    async def connection_tokens(self, workspace_id: str, user_id: str, provider: str, key: str) -> Tokens | None:
        row = await self._one("select extensions.pgp_sym_decrypt(access_token, %s) as access,"
                              " case when refresh_token is null then null else extensions.pgp_sym_decrypt(refresh_token, %s) end"
                              " as refresh, expires_at from cloud.connections where workspace_id = %s and user_id = %s and provider = %s",
                              key, key, workspace_id, user_id, provider)
        return Tokens(access=row["access"], refresh=row["refresh"], expires_at=row["expires_at"]) if row else None

    async def update_access(self, workspace_id: str, user_id: str, provider: str, access: str, expires_at: datetime | None,
                            key: str) -> None:
        await self._all("update cloud.connections set access_token = extensions.pgp_sym_encrypt(%s, %s), expires_at = %s,"
                        " updated_at = now() where workspace_id = %s and user_id = %s and provider = %s",
                        access, key, expires_at, workspace_id, user_id, provider)

    async def delete_connection(self, workspace_id: str, user_id: str, provider: str) -> bool:
        rows = await self._all("delete from cloud.connections where workspace_id = %s and user_id = %s and provider = %s"
                               " returning id", workspace_id, user_id, provider)
        return bool(rows)


# ---------------------------------------------------------------- memory (tests and local runs without a database)


@dataclass
class _Session:
    user_id: str
    expires_at: datetime


@dataclass
class MemoryCloudRepo:
    users: dict[str, User] = field(default_factory=dict)
    identities: dict[tuple[str, str], str] = field(default_factory=dict)
    sessions: dict[str, _Session] = field(default_factory=dict)
    spaces: dict[str, tuple[str, datetime]] = field(default_factory=dict)  # id -> (name, created_at)
    roles: dict[tuple[str, str], tuple[Role, datetime]] = field(default_factory=dict)  # (workspace, user) -> role
    files: dict[str, tuple[str, str, Upload, bytes]] = field(default_factory=dict)  # id -> (workspace, user, upload, data)
    ws_settings: dict[str, dict] = field(default_factory=dict)
    invite_rows: dict[str, tuple[Invite, str]] = field(default_factory=dict)  # token hash -> (invite, workspace)
    # (workspace, user, provider) -> (connection, tokens). Memory is for tests and quick local runs: not encrypted.
    linked: dict[tuple[str, str, str], tuple[Connection, Tokens]] = field(default_factory=dict)

    async def ready(self) -> str | None:
        return None

    async def sign_in(self, profile: Profile) -> User:
        user_id = self.identities.get((profile.provider, profile.subject))
        if not user_id:
            user_id = next((u.id for u in self.users.values()
                            if u.email.lower() == profile.email.lower() and not u.panel_project), None) or new_id("usr")
            self.identities[(profile.provider, profile.subject)] = user_id
        old = self.users.get(user_id) or User(id=user_id, email=profile.email, name=profile.name)
        self.users[user_id] = replace(old, name=profile.name or old.name, avatar_url=profile.avatar_url or old.avatar_url)
        return self.users[user_id]

    async def user(self, user_id: str) -> User | None:
        return self.users.get(user_id)

    async def add_session(self, user_id: str, token_hash: str, expires_at: datetime, user_agent: str | None) -> None:
        self.sessions[token_hash] = _Session(user_id, expires_at)

    async def session_user(self, token_hash: str) -> User | None:
        s = self.sessions.get(token_hash)
        return self.users.get(s.user_id) if s and s.expires_at > now() else None

    async def end_session(self, token_hash: str) -> None:
        self.sessions.pop(token_hash, None)

    def _ws(self, workspace_id: str, user_id: str) -> Workspace | None:
        role = self.roles.get((workspace_id, user_id))
        if not role or workspace_id not in self.spaces:
            return None
        name, created = self.spaces[workspace_id]
        return Workspace(id=workspace_id, name=name, role=role[0], created_at=created)

    async def workspaces(self, user_id: str) -> list[Workspace]:
        found = [self._ws(w, user_id) for w in self.spaces]
        return sorted((w for w in found if w), key=lambda w: w.created_at)

    async def workspace(self, workspace_id: str, user_id: str) -> Workspace | None:
        return self._ws(workspace_id, user_id)

    async def create_workspace(self, user_id: str, name: str) -> Workspace:
        workspace_id, created = new_id("wsp"), now()
        self.spaces[workspace_id] = (name, created)
        self.roles[(workspace_id, user_id)] = ("owner", created)
        return Workspace(id=workspace_id, name=name, role="owner", created_at=created)

    async def rename_workspace(self, workspace_id: str, name: str) -> None:
        self.spaces[workspace_id] = (name, self.spaces[workspace_id][1])

    async def members(self, workspace_id: str) -> list[Member]:
        rows = [(u, r) for (w, u), r in self.roles.items() if w == workspace_id]
        return [Member(user=self.users[u], role=r[0], joined_at=r[1]) for u, r in sorted(rows, key=lambda x: x[1][1])]

    async def add_upload(self, workspace_id: str, user_id: str, source: UploadSource, name: str, mime: str, data: bytes) -> Upload:
        up = Upload(id="up:" + new_id("f").removeprefix("f_"), name=name, mime_type=mime, size=len(data), source=source, created_at=now())
        self.files[up.id] = (workspace_id, user_id, up, data)
        return up

    async def upload_data(self, upload_id: str, workspace_id: str, user_id: str) -> tuple[Upload, bytes] | None:
        found = self.files.get(upload_id)
        return (found[2], found[3]) if found and found[0] == workspace_id and found[1] == user_id else None

    async def uploads(self, workspace_id: str, user_id: str, source: UploadSource | None, limit: int) -> list[Upload]:
        mine = [f[2] for f in self.files.values() if f[0] == workspace_id and f[1] == user_id and (source is None or f[2].source == source)]
        return sorted(mine, key=lambda u: u.created_at, reverse=True)[:limit]

    async def uploads_size(self, workspace_id: str) -> int:
        return sum(f[2].size for f in self.files.values() if f[0] == workspace_id)

    # ---- workspace settings, invites, members

    async def workspace_settings(self, workspace_id: str) -> dict:
        return dict(self.ws_settings.get(workspace_id, {}))

    async def save_workspace_settings(self, workspace_id: str, data: dict) -> None:
        self.ws_settings[workspace_id] = dict(data)

    async def add_invite(self, workspace_id: str, email: str, role: InviteRole, token_hash: str, invited_by: str,
                         expires_at: datetime) -> Invite:
        for key, (inv, _) in list(self.invite_rows.items()):
            if inv.workspace_id == workspace_id and inv.email.lower() == email.lower() and inv.accepted_at is None:
                del self.invite_rows[key]
        inviter = self.users.get(invited_by)
        inv = Invite(id=new_id("inv"), workspace_id=workspace_id, workspace_name=self.spaces[workspace_id][0], email=email,
                     role=role, invited_by=inviter.name if inviter else None, created_at=now(), expires_at=expires_at)
        self.invite_rows[token_hash] = (inv, workspace_id)
        return inv

    async def invites(self, workspace_id: str) -> list[Invite]:
        mine = [inv for inv, ws in self.invite_rows.values() if ws == workspace_id and inv.open]
        return sorted(mine, key=lambda i: i.created_at, reverse=True)

    async def invite_by_token(self, token_hash: str) -> Invite | None:
        found = self.invite_rows.get(token_hash)
        return found[0] if found else None

    async def revoke_invite(self, workspace_id: str, invite_id: str) -> bool:
        for key, (inv, ws) in list(self.invite_rows.items()):
            if inv.id == invite_id and ws == workspace_id and inv.accepted_at is None:
                del self.invite_rows[key]
                return True
        return False

    async def accept_invite(self, invite: Invite, user_id: str) -> None:
        self.roles.setdefault((invite.workspace_id, user_id), (invite.role, now()))
        for key, (inv, ws) in self.invite_rows.items():
            if inv.id == invite.id:
                self.invite_rows[key] = (replace(inv, accepted_at=now()), ws)

    async def set_role(self, workspace_id: str, user_id: str, role: Role) -> None:
        if (workspace_id, user_id) in self.roles:
            self.roles[(workspace_id, user_id)] = (role, self.roles[(workspace_id, user_id)][1])

    async def remove_member(self, workspace_id: str, user_id: str) -> None:
        self.roles.pop((workspace_id, user_id), None)

    # ---- connected accounts (in memory: tests and quick local runs only, so not encrypted)

    async def save_connection(self, workspace_id: str, user_id: str, provider: ConnectorProvider, account: str, scopes: str,
                              tokens: Tokens, key: str) -> None:
        old = self.linked.get((workspace_id, user_id, provider))
        refresh = tokens.refresh or (old[1].refresh if old else None)
        made = old[0].created_at if old else now()
        self.linked[(workspace_id, user_id, provider)] = (Connection(provider, account, scopes, made),
                                                          Tokens(tokens.access, refresh, tokens.expires_at))

    async def connections(self, workspace_id: str, user_id: str) -> list[Connection]:
        return sorted((c for (ws, u, _), (c, _t) in self.linked.items() if ws == workspace_id and u == user_id), key=lambda c: c.provider)

    async def connection_tokens(self, workspace_id: str, user_id: str, provider: str, key: str) -> Tokens | None:
        found = self.linked.get((workspace_id, user_id, provider))
        return found[1] if found else None

    async def update_access(self, workspace_id: str, user_id: str, provider: str, access: str, expires_at: datetime | None,
                            key: str) -> None:
        found = self.linked.get((workspace_id, user_id, provider))
        if found:
            self.linked[(workspace_id, user_id, provider)] = (found[0], Tokens(access, found[1].refresh, expires_at))

    async def delete_connection(self, workspace_id: str, user_id: str, provider: str) -> bool:
        return self.linked.pop((workspace_id, user_id, provider), None) is not None

