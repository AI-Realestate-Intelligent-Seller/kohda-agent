"""Long-term memory: per person, deduplicated, refuses secrets; importing the older notes once."""

from __future__ import annotations

from rag_support import AGENT_A, AGENT_B, needs_db

from kohda.core.caller import Caller
from kohda.rag.access import scope_of


@needs_db()
async def test_memory_isolation_dedupe_and_refusals(env):
    r = env["rag"]
    m = r.memories
    a, b = scope_of(AGENT_A), scope_of(AGENT_B)
    mid, what = await m.add(a, "Prefers short answers in Urdu")
    assert what == "saved"
    assert (await m.add(a, "prefers short answers in urdu"))[1] == "already known"
    assert (await m.add(a, "My password is hunter22"))[0] is None
    assert (await m.add(a, "Card 4111 1111 1111 1111"))[0] is None
    assert [x["content"] for x in await m.list(a)] == ["Prefers short answers in Urdu"]
    assert await m.list(b) == [] and await m.relevant(b, "answers in Urdu") == []
    assert not await m.forget(b, mid)  # Bob can't delete Ann's note
    assert await m.update(a, mid, "Prefers short answers in English")
    assert (await m.list(a))[0]["content"] == "Prefers short answers in English"
    assert await m.forget(a, mid) and await m.list(a) == []
    channel = Caller(**{**AGENT_A.__dict__, "channel": "slack_channel"})
    assert await r.memory_block(channel, "anything", "[Your memory: ") is None


@needs_db()
async def test_import_legacy_memories_once(env):
    r = env["rag"]
    async with env["pool"].connection() as conn:
        await conn.execute("delete from kohda.memories where user_id in ('ua', 'ub')")
        await conn.execute("insert into kohda.memories (id, user_id, note) values ('m1', 'ua', 'Works Evanston listings'), "
                           "('m2', 'ub', 'Prefers text over calls')")
    first = await r.memories.import_legacy("spacematch")
    again = await r.memories.import_legacy("spacematch")
    assert first == 2 and again == 0
    assert [m["content"] for m in await r.memories.list(scope_of(AGENT_A))] == ["Works Evanston listings"]
    async with env["pool"].connection() as conn:
        assert (await (await conn.execute("select count(*) as n from kohda.memories where user_id in ('ua', 'ub')")).fetchone())["n"] == 2  # untouched
