"""Where standalone Kohda keeps people, sessions and workspaces: Postgres (the `cloud` schema, made by
`uv run kohda-cloud migrate`), or memory for tests and quick local runs without a database."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from psycopg.types.json import Jsonb

from kohda.cloud.models import (
    MULTI,
    Connection,
    ConnectorProvider,
    Invite,
    InviteRole,
    Member,
    Profile,
    Role,
    Tokens,
    Upload,
    UploadSource,
    User,
    Workspace,
    new_id,
    now,
)
from kohda.core.trace import traced_methods

TOUCH_EVERY = timedelta(minutes=10)  # how often a session's last_seen_at is written


class CloudRepo(Protocol):
    async def ready(self) -> str | None: ...
    async def sign_in(self, profile: Profile) -> User: ...
    async def user(self, user_id: str) -> User | None: ...
    async def member_by_email(self, email: str, name: str) -> User: ...  # made if new; they sign in later with that email
    async def add_code(self, code_id: str, email: str, purpose: str, code_hash: str, data: dict, expires_at: datetime) -> bool: ...
    async def try_code(self, code_id: str, purpose: str) -> dict | None: ...
    async def panel_code(self, user_id: str, purpose: str) -> str | None: ...
    async def use_code(self, code_id: str) -> bool: ...
    async def password_account(self, email: str, name: str, password_hash: str, terms: str) -> User: ...
    async def password_of(self, email: str) -> tuple[User, str | None] | None: ...
    async def set_password(self, user_id: str, password_hash: str) -> None: ...
    async def sign_in_failures(self, email: str) -> int: ...
    async def add_sign_in_failure(self, email: str) -> None: ...
    async def clear_sign_in_failures(self, email: str) -> None: ...
    async def finish_onboarding(self, user_id: str, about: dict, workspace: str | None, ws_about: dict, terms: str) -> str | None: ...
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
    async def save_workspace_settings(self, workspace_id: str, data: dict) -> None: ...  # keeps the apps' own
    async def save_app_settings(self, workspace_id: str, project_id: str, data: dict) -> None: ...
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
    async def connection_tokens(self, workspace_id: str, user_id: str, provider: str, key: str,
                                account: str | None = None) -> Tokens | None: ...
    async def update_access(self, workspace_id: str, user_id: str, provider: str, account: str, access: str,
                            expires_at: datetime | None, key: str) -> None: ...
    async def mark_reconnect(self, workspace_id: str, user_id: str, provider: str, account: str) -> None: ...
    async def default_connection(self, workspace_id: str, user_id: str, provider: str, account: str) -> bool: ...
    async def delete_connection(self, workspace_id: str, user_id: str, provider: str, account: str | None = None) -> bool: ...


USER_COLUMNS = ("id, email, name, avatar_url, panel_project_id, app_role, email_verified, about, onboarded_at,"
                " terms_accepted_at")
CODE_TRIES = 5  # wrong codes before one stops working
CODES_PER_HOUR = 5  # emailed to one address
FAILURE_WINDOW = timedelta(minutes=15)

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
                email_verified=bool(row.get("email_verified")), onboarded=bool(row.get("onboarded_at")),
                terms_accepted=bool(row.get("terms_accepted_at")), about=row.get("about") or {})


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
                f" last_sign_in_at = now(), updated_at = now() where id = %s returning {USER_COLUMNS}",
                (profile.name, profile.avatar_url, user_id))
            return _user(await cur.fetchone())

    async def member_by_email(self, email: str, name: str) -> User:
        await self._all("insert into cloud.users (id, email, name) values (%s, %s, %s) on conflict (lower(email)) where kind = 'member'"
                        " do nothing", new_id("usr"), email, name)
        row = await self._one(f"select {USER_COLUMNS} from cloud.users where lower(email) = lower(%s) and kind = 'member'", email)
        return _user(row)

    async def user(self, user_id: str) -> User | None:
        row = await self._one(f"select {USER_COLUMNS} from cloud.users where id = %s", user_id)
        return _user(row) if row else None

    # ---- email and password

    async def add_code(self, code_id: str, email: str, purpose: str, code_hash: str, data: dict, expires_at: datetime) -> bool:
        """False when this address was sent too many in the last hour. Old codes go."""
        await self._all("delete from cloud.email_codes where created_at < now() - interval '1 day'")
        sent = await self._one("select count(*) as n from cloud.email_codes where lower(email) = lower(%s)"
                               " and created_at > now() - interval '1 hour'", email)
        if sent and sent["n"] >= CODES_PER_HOUR:
            return False
        await self._all("insert into cloud.email_codes (id, email, purpose, code_hash, data, expires_at)"
                        " values (%s, %s, %s, %s, %s, %s)", code_id, email, purpose, code_hash, Jsonb(data), expires_at)
        return True

    async def try_code(self, code_id: str, purpose: str) -> dict | None:
        """A code that still works, with this try counted."""
        return await self._one(
            "update cloud.email_codes set attempts = attempts + 1 where id = %s and purpose = %s and used_at is null"
            " and expires_at > now() and attempts < %s returning email, code_hash, data", code_id, purpose, CODE_TRIES)

    async def panel_code(self, user_id: str, purpose: str) -> str | None:
        """The newest code sent for this app user (panel/owner.py)."""
        row = await self._one("select id from cloud.email_codes where data->>'panelUser' = %s and purpose = %s and used_at is null"
                              " order by created_at desc limit 1", user_id, purpose)
        return row["id"] if row else None

    async def use_code(self, code_id: str) -> bool:
        return bool(await self._one("update cloud.email_codes set used_at = now(), data = '{}'::jsonb where id = %s"
                                    " and used_at is null returning id", code_id))

    async def password_account(self, email: str, name: str, password_hash: str, terms: str) -> User:
        """The person with this (proven) email, made now if they're new; they get this password."""
        row = await self._one(
            "insert into cloud.users (id, email, name, password_hash, terms_accepted_at, terms_version, last_sign_in_at)"
            " values (%s, %s, %s, %s, now(), %s, now())"
            " on conflict (lower(email)) where kind = 'member' do update set password_hash = excluded.password_hash,"
            " terms_accepted_at = now(), terms_version = excluded.terms_version, last_sign_in_at = now(), updated_at = now()"
            f" returning {USER_COLUMNS}", new_id("usr"), email, name, password_hash, terms)
        return _user(row)  # type: ignore[arg-type]

    async def password_of(self, email: str) -> tuple[User, str | None] | None:
        row = await self._one(f"select {USER_COLUMNS}, password_hash from cloud.users where lower(email) = lower(%s)"
                              " and kind = 'member'", email)
        return (_user(row), row["password_hash"]) if row else None

    async def set_password(self, user_id: str, password_hash: str) -> None:
        """Every session ends: whoever knew the old password is out."""
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("update cloud.users set password_hash = %s, updated_at = now() where id = %s", (password_hash, user_id))
            await conn.execute("delete from cloud.sessions where user_id = %s", (user_id,))

    async def sign_in_failures(self, email: str) -> int:
        row = await self._one("select count(*) as n from cloud.sign_in_failures where email = lower(%s) and at > %s",
                              email, now() - FAILURE_WINDOW)
        return int(row["n"]) if row else 0

    async def add_sign_in_failure(self, email: str) -> None:
        await self._all("delete from cloud.sign_in_failures where at < now() - interval '1 day'")
        await self._all("insert into cloud.sign_in_failures (email) values (lower(%s))", email)

    async def clear_sign_in_failures(self, email: str) -> None:
        await self._all("delete from cloud.sign_in_failures where email = lower(%s)", email)

    async def finish_onboarding(self, user_id: str, about: dict, workspace: str | None, ws_about: dict, terms: str) -> str | None:
        """Their answers and, with a name, their first workspace: all or nothing. The new workspace's id."""
        async with self.pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                "update cloud.users set about = %s, onboarded_at = now(), updated_at = now(),"
                " terms_version = case when terms_accepted_at is null then %s else terms_version end,"
                " terms_accepted_at = coalesce(terms_accepted_at, now()) where id = %s and onboarded_at is null returning id",
                (Jsonb(about), terms, user_id))
            if not await cur.fetchone() or not workspace:
                return None
            workspace_id = new_id("wsp")
            await conn.execute("insert into cloud.workspaces (id, name, created_by, about) values (%s, %s, %s, %s)",
                               (workspace_id, workspace, user_id, Jsonb(ws_about)))
            await conn.execute("insert into cloud.workspace_members (workspace_id, user_id, role) values (%s, %s, 'owner')",
                               (workspace_id, user_id))
            return workspace_id

    async def add_session(self, user_id: str, token_hash: str, expires_at: datetime, user_agent: str | None) -> None:
        await self._all("insert into cloud.sessions (id, token_hash, user_id, user_agent, expires_at) values (%s, %s, %s, %s, %s)",
                        new_id("ses"), token_hash, user_id, (user_agent or "")[:300] or None, expires_at)

    async def session_user(self, token_hash: str) -> User | None:
        row = await self._one(
            "select u.id, u.email, u.name, u.avatar_url, u.panel_project_id, u.app_role, u.email_verified, u.about,"
            " u.onboarded_at, u.terms_accepted_at, s.last_seen_at"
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
            "select w.id, w.name, w.created_at, w.about, m.role from cloud.workspaces w join cloud.workspace_members m on m.workspace_id = w.id"
            " where m.user_id = %s order by w.created_at", user_id)
        return [Workspace(id=r["id"], name=r["name"], role=r["role"], created_at=r["created_at"],
                          team_size=r["about"].get("teamSize", "")) for r in rows]

    async def workspace(self, workspace_id: str, user_id: str) -> Workspace | None:
        row = await self._one(
            "select w.id, w.name, w.created_at, w.about, m.role from cloud.workspaces w join cloud.workspace_members m on m.workspace_id = w.id"
            " where w.id = %s and m.user_id = %s", workspace_id, user_id)
        return Workspace(id=row["id"], name=row["name"], role=row["role"], created_at=row["created_at"],
                         team_size=row["about"].get("teamSize", "")) if row else None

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
        await self._all("update cloud.workspaces set settings = coalesce(settings, '{}') || %s, updated_at = now() where id = %s",
                        Jsonb(data), workspace_id)

    async def save_app_settings(self, workspace_id: str, project_id: str, data: dict) -> None:
        await self._all("update cloud.workspaces set settings = jsonb_set(coalesce(settings, '{}'), '{apps}',"
                        " coalesce(settings->'apps', '{}') || %s), updated_at = now() where id = %s", Jsonb({project_id: data}), workspace_id)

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

    @asynccontextmanager
    async def _one_app(self, workspace_id: str, user_id: str, provider: str) -> AsyncIterator[Any]:
        """One change at a time to a person's accounts of one app, so there's always exactly one default."""
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))",
                               (f"connections:{workspace_id}:{user_id}:{provider}",))
            yield conn

    async def save_connection(self, workspace_id: str, user_id: str, provider: ConnectorProvider, account: str, scopes: str,
                              tokens: Tokens, key: str) -> None:
        """Connecting the same account again renews it. Another account is added next to it for Google's apps
        (models.MULTI), and takes its place for the others. An app's first account is its default."""
        async with self._one_app(workspace_id, user_id, provider) as conn:
            old = await (await conn.execute(
                "select id, account from cloud.connections where workspace_id = %s and user_id = %s and provider = %s"
                " and (account = %s or not %s) limit 1", (workspace_id, user_id, provider, account, provider in MULTI))).fetchone()
            if old:  # no new refresh token: the old one still works, if it's the same account's
                await conn.execute(
                    "update cloud.connections set account = %s, scopes = %s, access_token = extensions.pgp_sym_encrypt(%s, %s),"
                    " refresh_token = case when %s::text is not null then extensions.pgp_sym_encrypt(%s, %s)"
                    " when account = %s then refresh_token end, expires_at = %s, needs_reconnect = false, updated_at = now()"
                    " where id = %s",
                    (account, scopes, tokens.access, key, tokens.refresh, tokens.refresh, key, account, tokens.expires_at, old["id"]))
                return
            await conn.execute(
                "insert into cloud.connections (id, workspace_id, user_id, provider, account, scopes, access_token, refresh_token,"
                " expires_at, is_default) values (%s, %s, %s, %s, %s, %s, extensions.pgp_sym_encrypt(%s, %s),"
                " case when %s::text is null then null else extensions.pgp_sym_encrypt(%s, %s) end, %s,"
                " not exists (select 1 from cloud.connections where workspace_id = %s and user_id = %s and provider = %s and is_default))",
                (new_id("con"), workspace_id, user_id, provider, account, scopes, tokens.access, key, tokens.refresh,
                 tokens.refresh, key, tokens.expires_at, workspace_id, user_id, provider))

    async def connections(self, workspace_id: str, user_id: str) -> list[Connection]:
        """By app, each app's default account first."""
        rows = await self._all("select provider, account, scopes, created_at, is_default, needs_reconnect from cloud.connections"
                               " where workspace_id = %s and user_id = %s order by provider, is_default desc, created_at, id",
                               workspace_id, user_id)
        return [Connection(provider=r["provider"], account=r["account"], scopes=r["scopes"], created_at=r["created_at"],
                           default=r["is_default"], reconnect=r["needs_reconnect"]) for r in rows]

    async def connection_tokens(self, workspace_id: str, user_id: str, provider: str, key: str,
                                account: str | None = None) -> Tokens | None:
        """One account's tokens; without a name, the app's default account's."""
        row = await self._one("select extensions.pgp_sym_decrypt(access_token, %s) as access,"
                              " case when refresh_token is null then null else extensions.pgp_sym_decrypt(refresh_token, %s) end"
                              " as refresh, expires_at, account from cloud.connections where workspace_id = %s and user_id = %s"
                              " and provider = %s and (%s::text is null or account = %s) order by is_default desc, created_at, id limit 1",
                              key, key, workspace_id, user_id, provider, account, account)
        return Tokens(access=row["access"], refresh=row["refresh"], expires_at=row["expires_at"], account=row["account"]) if row else None

    async def update_access(self, workspace_id: str, user_id: str, provider: str, account: str, access: str,
                            expires_at: datetime | None, key: str) -> None:
        await self._all("update cloud.connections set access_token = extensions.pgp_sym_encrypt(%s, %s), expires_at = %s,"
                        " needs_reconnect = false, updated_at = now() where workspace_id = %s and user_id = %s and provider = %s"
                        " and account = %s", access, key, expires_at, workspace_id, user_id, provider, account)

    async def mark_reconnect(self, workspace_id: str, user_id: str, provider: str, account: str) -> None:
        """Its access stopped working: Settings asks the person to connect it again."""
        await self._all("update cloud.connections set needs_reconnect = true, updated_at = now() where workspace_id = %s"
                        " and user_id = %s and provider = %s and account = %s", workspace_id, user_id, provider, account)

    async def default_connection(self, workspace_id: str, user_id: str, provider: str, account: str) -> bool:
        """Make this account the app's default. False when it isn't connected."""
        mine = (workspace_id, user_id, provider)
        async with self._one_app(*mine) as conn:
            where = " where workspace_id = %s and user_id = %s and provider = %s"
            if not await (await conn.execute("select 1 from cloud.connections" + where + " and account = %s", (*mine, account))).fetchone():
                return False
            await conn.execute("update cloud.connections set is_default = false" + where + " and is_default", mine)
            await conn.execute("update cloud.connections set is_default = true" + where + " and account = %s", (*mine, account))
            return True

    async def delete_connection(self, workspace_id: str, user_id: str, provider: str, account: str | None = None) -> bool:
        """One account, or without a name all of the app's. When the default goes, the oldest one left takes over."""
        mine = (workspace_id, user_id, provider)
        async with self._one_app(*mine) as conn:
            gone = await (await conn.execute(
                "delete from cloud.connections where workspace_id = %s and user_id = %s and provider = %s"
                " and (%s::text is null or account = %s) returning is_default", (*mine, account, account))).fetchall()
            if any(r["is_default"] for r in gone):
                await conn.execute(
                    "update cloud.connections set is_default = true where id = (select id from cloud.connections"
                    " where workspace_id = %s and user_id = %s and provider = %s order by created_at, id limit 1)", mine)
            return bool(gone)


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
    # (workspace, user, provider, account) -> (connection, tokens). Memory is for tests and quick local runs: not encrypted.
    linked: dict[tuple[str, str, str, str], tuple[Connection, Tokens]] = field(default_factory=dict)

    codes: dict[str, dict] = field(default_factory=dict)
    passwords: dict[str, str] = field(default_factory=dict)  # user id -> hash
    failures: list[tuple[str, datetime]] = field(default_factory=list)
    team_sizes: dict[str, str] = field(default_factory=dict)

    async def ready(self) -> str | None:
        return None

    # ---- email and password

    async def add_code(self, code_id: str, email: str, purpose: str, code_hash: str, data: dict, expires_at: datetime) -> bool:
        recent = [c for c in self.codes.values() if c["email"].lower() == email.lower() and c["at"] > now() - timedelta(hours=1)]
        if len(recent) >= CODES_PER_HOUR:
            return False
        self.codes[code_id] = {"email": email, "purpose": purpose, "code_hash": code_hash, "data": data, "at": now(),
                               "expires_at": expires_at, "attempts": 0, "used": False}
        return True

    async def try_code(self, code_id: str, purpose: str) -> dict | None:
        c = self.codes.get(code_id)
        if not c or c["purpose"] != purpose or c["used"] or c["expires_at"] <= now() or c["attempts"] >= CODE_TRIES:
            return None
        c["attempts"] += 1
        return dict(c)

    async def panel_code(self, user_id: str, purpose: str) -> str | None:
        found = [(c["at"], i) for i, c in self.codes.items()
                 if c["data"].get("panelUser") == user_id and c["purpose"] == purpose and not c["used"]]
        return max(found)[1] if found else None

    async def use_code(self, code_id: str) -> bool:
        c = self.codes[code_id]
        if c["used"]:
            return False
        c["used"] = True
        return True

    async def password_account(self, email: str, name: str, password_hash: str, terms: str) -> User:
        found = await self.password_of(email)
        user = replace(found[0] if found else User(id=new_id("usr"), email=email, name=name), terms_accepted=True)
        self.users[user.id] = user
        self.passwords[user.id] = password_hash
        return user

    async def password_of(self, email: str) -> tuple[User, str | None] | None:
        u = next((u for u in self.users.values() if u.email.lower() == email.lower() and not u.panel_project), None)
        return (u, self.passwords.get(u.id)) if u else None

    async def set_password(self, user_id: str, password_hash: str) -> None:
        self.passwords[user_id] = password_hash
        self.sessions = {k: s for k, s in self.sessions.items() if s.user_id != user_id}

    async def sign_in_failures(self, email: str) -> int:
        return sum(1 for e, at in self.failures if e == email.lower() and at > now() - FAILURE_WINDOW)

    async def add_sign_in_failure(self, email: str) -> None:
        self.failures.append((email.lower(), now()))

    async def clear_sign_in_failures(self, email: str) -> None:
        self.failures = [f for f in self.failures if f[0] != email.lower()]

    async def finish_onboarding(self, user_id: str, about: dict, workspace: str | None, ws_about: dict, terms: str) -> str | None:
        self.users[user_id] = replace(self.users[user_id], about=about, onboarded=True, terms_accepted=True)
        if not workspace:
            return None
        made = await self.create_workspace(user_id, workspace)
        self.team_sizes[made.id] = ws_about.get("teamSize", "")
        return made.id

    async def sign_in(self, profile: Profile) -> User:
        user_id = self.identities.get((profile.provider, profile.subject))
        if not user_id:
            user_id = next((u.id for u in self.users.values()
                            if u.email.lower() == profile.email.lower() and not u.panel_project), None) or new_id("usr")
            self.identities[(profile.provider, profile.subject)] = user_id
        old = self.users.get(user_id) or User(id=user_id, email=profile.email, name=profile.name)
        self.users[user_id] = replace(old, name=profile.name or old.name, avatar_url=profile.avatar_url or old.avatar_url)
        return self.users[user_id]

    async def member_by_email(self, email: str, name: str) -> User:
        found = next((u for u in self.users.values() if u.email.lower() == email.lower() and not u.panel_project), None)
        user = found or User(id=new_id("usr"), email=email, name=name)
        self.users[user.id] = user
        return user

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
        return Workspace(id=workspace_id, name=name, role=role[0], created_at=created, team_size=self.team_sizes.get(workspace_id, ""))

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
        self.ws_settings[workspace_id] = {**self.ws_settings.get(workspace_id, {}), **data}

    async def save_app_settings(self, workspace_id: str, project_id: str, data: dict) -> None:
        saved = self.ws_settings.setdefault(workspace_id, {})
        saved["apps"] = {**saved.get("apps", {}), project_id: dict(data)}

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

    def _accounts(self, workspace_id: str, user_id: str, provider: str) -> list[tuple[Connection, Tokens]]:
        found = [v for (ws, u, p, _), v in self.linked.items() if (ws, u, p) == (workspace_id, user_id, provider)]
        return sorted(found, key=lambda v: (not v[0].default, v[0].created_at))

    async def save_connection(self, workspace_id: str, user_id: str, provider: ConnectorProvider, account: str, scopes: str,
                              tokens: Tokens, key: str) -> None:
        mine = self._accounts(workspace_id, user_id, provider)
        old = next((v for v in mine if v[0].account == account or provider not in MULTI), None)
        same = old and old[0].account == account
        if old:
            self.linked.pop((workspace_id, user_id, provider, old[0].account))
        self.linked[(workspace_id, user_id, provider, account)] = (
            Connection(provider, account, scopes, old[0].created_at if old else now(), old[0].default if old else not mine),
            Tokens(tokens.access, tokens.refresh or (old[1].refresh if old and same else None), tokens.expires_at, account))

    async def connections(self, workspace_id: str, user_id: str) -> list[Connection]:
        return sorted((c for (ws, u, _, _a), (c, _t) in self.linked.items() if ws == workspace_id and u == user_id),
                      key=lambda c: (c.provider, not c.default, c.created_at))

    async def connection_tokens(self, workspace_id: str, user_id: str, provider: str, key: str,
                                account: str | None = None) -> Tokens | None:
        return next((t for c, t in self._accounts(workspace_id, user_id, provider) if account in (None, c.account)), None)

    async def update_access(self, workspace_id: str, user_id: str, provider: str, account: str, access: str,
                            expires_at: datetime | None, key: str) -> None:
        found = self.linked.get((workspace_id, user_id, provider, account))
        if found:
            self.linked[(workspace_id, user_id, provider, account)] = (replace(found[0], reconnect=False),
                                                                       Tokens(access, found[1].refresh, expires_at, account))

    async def mark_reconnect(self, workspace_id: str, user_id: str, provider: str, account: str) -> None:
        found = self.linked.get((workspace_id, user_id, provider, account))
        if found:
            self.linked[(workspace_id, user_id, provider, account)] = (replace(found[0], reconnect=True), found[1])

    async def default_connection(self, workspace_id: str, user_id: str, provider: str, account: str) -> bool:
        if (workspace_id, user_id, provider, account) not in self.linked:
            return False
        for c, t in self._accounts(workspace_id, user_id, provider):
            self.linked[(workspace_id, user_id, provider, c.account)] = (replace(c, default=c.account == account), t)
        return True

    async def delete_connection(self, workspace_id: str, user_id: str, provider: str, account: str | None = None) -> bool:
        gone = [c for c, _ in self._accounts(workspace_id, user_id, provider) if account in (None, c.account)]
        for c in gone:
            del self.linked[(workspace_id, user_id, provider, c.account)]
        left = self._accounts(workspace_id, user_id, provider)
        if left and any(c.default for c in gone):
            await self.default_connection(workspace_id, user_id, provider, left[0][0].account)
        return bool(gone)

