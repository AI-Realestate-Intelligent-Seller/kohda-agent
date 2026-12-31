"""Where panels, their users and their usage counts are kept: Postgres (cloud.*) or memory."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, Protocol

from psycopg.types.json import Jsonb

from kohda.cloud.models import User, new_id, now
from kohda.core.config import settings


@dataclass
class Panel:
    project_id: str
    public_id: str
    enabled: bool = False
    origins: list[str] = field(default_factory=list)
    api_base: str = ""
    roles: list[str] = field(default_factory=list)
    role_switches: dict[str, dict[str, bool]] = field(default_factory=dict)
    has_secret: bool = False
    updated_at: datetime | None = None
    install_task_id: str | None = None
    app_path: str = ""  # set by "Add the chatbot": the app checks its own tokens at {app_path}/verify
    waiting_origins: list[str] = field(default_factory=list)
    auth_provider: str = ""  # a hosted sign-in service (clerk, auth0, supabase, firebase): Kohda checks its tokens
    open_to_users: bool = False  # everyone signed in to the app, not only the workspace's members (panel/access.py)
    auth_issuer: str = ""  # the one sign-in service trusted for this panel (its token's iss)


class PanelRepo(Protocol):
    async def panel(self, project_id: str) -> Panel | None: ...
    async def by_public_id(self, public_id: str) -> Panel | None: ...
    async def create(self, project_id: str) -> Panel: ...
    async def save(self, panel: Panel) -> None: ...
    async def wait(self, project_id: str, origin: str) -> None: ...
    async def new_secret(self, project_id: str) -> str: ...
    async def secret(self, project_id: str) -> str | None: ...
    async def app_user(self, project_id: str, external_id: str, email: str, name: str, role: str,
                       email_verified: bool = False) -> User: ...
    async def app_user_ids(self, project_id: str) -> list[str]: ...
    async def prove_email(self, user_id: str, email: str) -> None: ...
    async def count(self, project_id: str, user_id: str, *, chats: int = 0, messages: int = 0, actions: int = 0) -> None: ...
    async def usage(self, project_id: str, days: int) -> list[dict]: ...


def _public_id() -> str:
    return "pnl_" + secrets.token_urlsafe(12)


def _secret() -> str:
    return "kps_" + secrets.token_urlsafe(32)


def _key() -> str:
    key = settings().token_key
    if not key:
        raise RuntimeError("KOHDA_TOKEN_KEY is not set: panel secrets can't be kept.")
    return key


COLUMNS = ("project_id, public_id, enabled, origins, api_base, roles, role_switches, secret is not null as has_secret,"
           " updated_at, install_task_id, app_path, waiting_origins, auth_provider, auth_issuer, open_to_users")


def _panel(row: dict) -> Panel:
    return Panel(**row)


class PostgresPanelRepo:
    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def panel(self, project_id: str) -> Panel | None:
        rows = await self._all(f"select {COLUMNS} from cloud.project_panels where project_id = %s", project_id)
        return _panel(rows[0]) if rows else None

    async def by_public_id(self, public_id: str) -> Panel | None:
        rows = await self._all(f"select {COLUMNS} from cloud.project_panels where public_id = %s", public_id)
        return _panel(rows[0]) if rows else None

    async def create(self, project_id: str) -> Panel:
        await self._all("insert into cloud.project_panels (project_id, public_id) values (%s, %s) on conflict do nothing",
                        project_id, _public_id())
        found = await self.panel(project_id)
        assert found
        return found

    async def save(self, panel: Panel) -> None:
        await self._all("update cloud.project_panels set enabled = %s, origins = %s, api_base = %s, roles = %s,"
                        " role_switches = %s, install_task_id = %s, app_path = %s, waiting_origins = %s, auth_provider = %s,"
                        " auth_issuer = %s, open_to_users = %s, updated_at = now() where project_id = %s",
                        panel.enabled, panel.origins, panel.api_base, Jsonb(panel.roles), Jsonb(panel.role_switches),
                        panel.install_task_id, panel.app_path, panel.waiting_origins, panel.auth_provider, panel.auth_issuer,
                        panel.open_to_users, panel.project_id)

    async def wait(self, project_id: str, origin: str) -> None:
        await self._all("update cloud.project_panels set waiting_origins = array_append(waiting_origins, %s)"
                        " where project_id = %s and not (%s = any(waiting_origins)) and not (%s = any(origins))"
                        " and cardinality(waiting_origins) < 5", origin, project_id, origin, origin)

    async def new_secret(self, project_id: str) -> str:
        value = _secret()
        await self._all("update cloud.project_panels set secret = extensions.pgp_sym_encrypt(%s, %s), updated_at = now()"
                        " where project_id = %s", value, _key(), project_id)
        return value

    async def secret(self, project_id: str) -> str | None:
        rows = await self._all("select extensions.pgp_sym_decrypt(secret, %s) as s from cloud.project_panels"
                               " where project_id = %s and secret is not null", _key(), project_id)
        return rows[0]["s"] if rows else None

    async def app_user(self, project_id: str, external_id: str, email: str, name: str, role: str,
                       email_verified: bool = False) -> User:
        rows = await self._all(
            "insert into cloud.users as u (id, email, name, kind, panel_project_id, external_id, app_role, email_verified)"
            " values (%s, %s, %s, 'panel', %s, %s, %s, %s)"
            " on conflict (panel_project_id, external_id) where kind = 'panel' do update set email = excluded.email,"
            " name = excluded.name, app_role = excluded.app_role, "
            # proven once (by the app, or with an emailed code) stays proven for the same email
            " email_verified = excluded.email_verified or (u.email_verified and lower(u.email) = lower(excluded.email)),"
            " last_sign_in_at = now(), updated_at = now()"
            " returning id, email, name, avatar_url, panel_project_id, app_role, email_verified",
            new_id("usr"), email, name, project_id, external_id, role, email_verified)
        r = rows[0]
        return User(id=r["id"], email=r["email"], name=r["name"], avatar_url=r["avatar_url"],
                    panel_project=r["panel_project_id"], app_role=r["app_role"] or "", email_verified=r["email_verified"])

    async def app_user_ids(self, project_id: str) -> list[str]:
        rows = await self._all("select id from cloud.users where kind = 'panel' and panel_project_id = %s", project_id)
        return [r["id"] for r in rows]

    async def prove_email(self, user_id: str, email: str) -> None:
        await self._all("update cloud.users set email_verified = true, updated_at = now() where id = %s and kind = 'panel'"
                        " and lower(email) = lower(%s) returning id", user_id, email)

    async def count(self, project_id: str, user_id: str, *, chats: int = 0, messages: int = 0, actions: int = 0) -> None:
        async with self.pool.connection() as conn, conn.transaction():
            cur = await conn.execute("insert into cloud.panel_seen (project_id, day, user_id) values (%s, current_date, %s)"
                                     " on conflict do nothing", (project_id, user_id))
            await conn.execute(
                "insert into cloud.panel_usage (project_id, day, people, chats, messages, actions)"
                " values (%s, current_date, %s, %s, %s, %s) on conflict (project_id, day) do update set"
                " people = cloud.panel_usage.people + excluded.people, chats = cloud.panel_usage.chats + excluded.chats,"
                " messages = cloud.panel_usage.messages + excluded.messages, actions = cloud.panel_usage.actions + excluded.actions",
                (project_id, cur.rowcount, chats, messages, actions))

    async def usage(self, project_id: str, days: int) -> list[dict]:
        rows = await self._all("select day, people, chats, messages, actions from cloud.panel_usage where project_id = %s"
                               " and day > current_date - %s::int order by day desc", project_id, days)
        return [{**r, "day": r["day"].isoformat()} for r in rows]


class MemoryPanelRepo:
    """Tests and local runs without a database. App users go into the cloud memory repo, so sessions and connections
    find them."""

    def __init__(self, cloud: Any):
        self.cloud = cloud
        self.panels: dict[str, Panel] = {}
        self.secrets: dict[str, str] = {}
        self.app_users: dict[tuple[str, str], str] = {}
        self.counts: dict[tuple[str, str], dict] = {}
        self.seen: set[tuple[str, str, str]] = set()

    async def panel(self, project_id: str) -> Panel | None:
        p = self.panels.get(project_id)
        return replace(p, has_secret=project_id in self.secrets) if p else None

    async def by_public_id(self, public_id: str) -> Panel | None:
        found = next((p for p in self.panels.values() if p.public_id == public_id), None)
        return await self.panel(found.project_id) if found else None

    async def create(self, project_id: str) -> Panel:
        self.panels.setdefault(project_id, Panel(project_id=project_id, public_id=_public_id(), updated_at=now()))
        return await self.panel(project_id)  # type: ignore[return-value]

    async def save(self, panel: Panel) -> None:
        self.panels[panel.project_id] = replace(panel, updated_at=now())

    async def wait(self, project_id: str, origin: str) -> None:
        p = self.panels.get(project_id)
        if p and origin not in p.waiting_origins and origin not in p.origins and len(p.waiting_origins) < 5:
            p.waiting_origins = [*p.waiting_origins, origin]

    async def new_secret(self, project_id: str) -> str:
        self.secrets[project_id] = _secret()
        return self.secrets[project_id]

    async def secret(self, project_id: str) -> str | None:
        return self.secrets.get(project_id)

    async def app_user(self, project_id: str, external_id: str, email: str, name: str, role: str,
                       email_verified: bool = False) -> User:
        uid = self.app_users.setdefault((project_id, external_id), new_id("usr"))
        old = self.cloud.users.get(uid)
        email_verified = email_verified or bool(old and old.email_verified and old.email.lower() == email.lower())
        user = User(id=uid, email=email, name=name, panel_project=project_id, app_role=role, email_verified=email_verified)
        self.cloud.users[uid] = user
        return user

    async def app_user_ids(self, project_id: str) -> list[str]:
        return [uid for (p, _), uid in self.app_users.items() if p == project_id]

    async def prove_email(self, user_id: str, email: str) -> None:
        user = self.cloud.users[user_id]
        if user.email.lower() == email.lower():
            self.cloud.users[user_id] = replace(user, email_verified=True)

    async def count(self, project_id: str, user_id: str, *, chats: int = 0, messages: int = 0, actions: int = 0) -> None:
        day = date.today().isoformat()
        row = self.counts.setdefault((project_id, day), {"day": day, "people": 0, "chats": 0, "messages": 0, "actions": 0})
        if (project_id, day, user_id) not in self.seen:
            self.seen.add((project_id, day, user_id))
            row["people"] += 1
        row["chats"] += chats
        row["messages"] += messages
        row["actions"] += actions

    async def usage(self, project_id: str, days: int) -> list[dict]:
        return sorted((dict(v) for (p, _), v in self.counts.items() if p == project_id), key=lambda r: r["day"], reverse=True)
