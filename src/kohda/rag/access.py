"""Who may read which knowledge. Every search, document read, adjacent-chunk read and memory read goes through here.

The scope is built only from the caller the Node backend vouched for (X-Kohda-User, checked with the service key) and
the channel Node reports. Nothing the model writes (a user id, an email, an organization) is ever used for access.

A document is readable when ALL of these hold:
  - same organization, not deleted, indexed, its knowledge base and source switched on
  - its knowledge base allows the person's role (configuration.roles, when set)
  - its visibility allows them:
      org         everyone in the organization
      staff       admin and ops
      admin       admins
      technical   admins, only with RAG_TECHNICAL_INDEX_ENABLED, never in a shared Slack channel
      restricted  a document_permissions row matches: their user id, email or role, or a listing they can see now
  - in a shared Slack channel (others may read the answer): only 'org' documents with no entity behind them

"A listing they can see now" is checked live against the Hub's own tables (public.listings, public.users) with the
Hub's rule (listing.service.ts): staff, the listing's agent, or that agent's active broker. A deleted listing, a
reassigned listing or a broker link that ended stops access at once, without waiting for a re-index.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from kohda.core.caller import Caller
from kohda.rag.config import rag_settings

Channel = Literal["web", "slack_dm", "slack_channel", "coding", "admin"]


@dataclass(frozen=True)
class Scope:
    organization_id: str
    user_id: str
    email: str
    role: str
    is_staff: bool
    is_admin: bool
    channel: Channel = "web"
    open_channel: bool = False  # Caller.open_channel

    @property
    def shared_audience(self) -> bool:
        """The answer may be read by people other than the asker (a Slack channel)."""
        return self.channel == "slack_channel" and not self.open_channel

    @property
    def technical(self) -> bool:
        return self.is_admin and rag_settings().technical_index_enabled and not self.shared_audience

    @property
    def memory(self) -> bool:
        return rag_settings().memory_enabled and not self.shared_audience

    def key(self) -> str:
        """Identity part of any cache key: who, with which role, where."""
        return f"{self.organization_id}|{self.user_id}|{self.role}|{self.channel}|{self.open_channel}"


def scope_of(caller: Caller, channel: Channel = "web") -> Scope:
    return Scope(organization_id=rag_settings().organization_id, user_id=caller.id, email=caller.email.lower(), role=caller.role,
                 is_staff=caller.is_staff, is_admin=caller.is_admin, channel=channel,
                 open_channel=caller.open_channel)


@dataclass
class HubTables:
    """Which Hub tables/columns exist in this database (found at startup). Without them, listing-bound knowledge is
    simply never readable: access is denied, not assumed."""

    listings: bool = False
    brokers: bool = False


def listing_check(scope: Scope, hub: HubTables, listing_expr: str) -> tuple[str, list[Any]]:
    """SQL that is true when the person may see the listing whose id is `listing_expr`, decided by the Hub's tables now."""
    if not hub.listings:
        return "false", []
    if scope.is_staff:
        return f"exists (select 1 from public.listings l where l.id = {listing_expr})", []
    sql = f"exists (select 1 from public.listings l where l.id = {listing_expr} and (lower(l.agent_email) = %s"
    params: list[Any] = [scope.email]
    if hub.brokers and scope.role == "broker":
        sql += (" or exists (select 1 from public.users a where lower(a.email) = lower(l.agent_email)"
                " and a.broker_status = 'active' and a.broker_id = %s)")
        params.append(scope.user_id)
    return sql + "))", params


def document_filter(scope: Scope, hub: HubTables, schema: str, d: str = "d") -> tuple[str, list[Any]]:
    """A WHERE fragment (and its parameters) limiting rows of {schema}.documents aliased `d` to what `scope` may read."""
    params: list[Any] = [scope.organization_id]
    where = [f"{d}.organization_id = %s", f"{d}.deleted_at is null", f"{d}.status = 'indexed'", f"{d}.active_version is not null",
             f"""exists (select 1 from {schema}.sources s join {schema}.knowledge_bases kb on kb.id = s.knowledge_base_id
                 where s.id = {d}.source_id and s.is_active and kb.is_active and kb.organization_id = {d}.organization_id
                 and (kb.configuration->'roles' is null or kb.configuration->'roles' ? %s))"""]
    params.append(scope.role)
    allowed = ["'org'"]
    if scope.is_staff and not scope.shared_audience:
        allowed.append("'staff'")
    if scope.is_admin and not scope.shared_audience:
        allowed.append("'admin'")
    if scope.technical:
        allowed.append("'technical'")
    vis = f"{d}.visibility in ({', '.join(allowed)})"
    if not scope.shared_audience:
        listing_sql, listing_params = listing_check(scope, hub, "p.principal_id")
        vis = (f"({vis} or ({d}.visibility = 'restricted' and exists (select 1 from {schema}.document_permissions p "
               f"where p.document_id = {d}.id and ((p.principal_type = 'user' and p.principal_id = %s) "
               f"or (p.principal_type = 'email' and lower(p.principal_id) = %s) or (p.principal_type = 'role' and p.principal_id = %s) "
               f"or (p.principal_type = 'listing' and {listing_sql})))))")
        params += [scope.user_id, scope.email, scope.role, *listing_params]
    else:
        where.append(f"{d}.entity_id is null")
    where.append(vis)
    # Knowledge tied to a listing also needs that listing to still be visible to them now (deleted or reassigned = gone).
    entity_sql, entity_params = listing_check(scope, hub, f"{d}.entity_id")
    where.append(f"({d}.entity_type is distinct from 'listing' or {entity_sql})")
    params += entity_params
    return " and ".join(where), params


_HUB = HubTables()


def set_hub_tables(listings: bool, brokers: bool) -> None:
    _HUB.listings, _HUB.brokers = listings, brokers


def hub_tables() -> HubTables:
    return _HUB


async def detect_hub_tables(conn: Any) -> HubTables:
    cur = await conn.execute(
        """select to_regclass('public.listings') is not null as listings,
                  exists (select 1 from information_schema.columns where table_schema = 'public' and table_name = 'users'
                          and column_name = 'broker_id') and
                  exists (select 1 from information_schema.columns where table_schema = 'public' and table_name = 'users'
                          and column_name = 'broker_status') as brokers""")
    row = await cur.fetchone()
    get = (lambda k: row[k]) if isinstance(row, dict) else (lambda k: row[0 if k == "listings" else 1])
    set_hub_tables(bool(get("listings")), bool(get("brokers")))
    return _HUB
