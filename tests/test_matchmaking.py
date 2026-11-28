import json
import re
from types import SimpleNamespace

import pytest

from agent import db
from agent.config import Settings
from agent.contracts import SandboxFatal, SandboxRetryable, SandboxUnprocessable
from agent.llm.provider import LLM
from agent.llm.write import WriterOut, write_message
from agent.matchmaking import APPROVED, REQUESTED, fact_for, note_for, pick_slot, run, wants_meeting
from agent.safety.gate import check_text, idem_key
from agent.twin.beliefs import ATTRS, to_json, uniform
from tests.test_loop import Router, StubPort, env  # noqa: F401  (env is a fixture)

SLOTS = [{"slot_id": "meet_01", "type": "Investor matchmaking REQUEST", "available": 1},
         {"slot_id": "meet_02", "type": "Investor matchmaking REQUEST", "available": 0},
         {"slot_id": "meet_03", "type": "Founder office hours REQUEST", "available": 1},
         {"slot_id": "meet_04", "type": "Founder office hours REQUEST", "available": 0}]


class Port(StubPort):
    def __init__(self, match_errors=(), states=None):
        super().__init__([])
        self.match_errors, self.states = list(match_errors), states or {}

    async def request_matchmaking(self, lead_id, slot_id, note, idem_key):
        self.writes.append(("matchmaking", lead_id, slot_id, note, idem_key))
        if self.match_errors and (e := self.match_errors.pop(0)):
            raise e
        return {"request_id": f"orq_{lead_id}", "state": "requested"}

    async def list_matchmaking_requests(self):
        return [{**r, "state": self.states.get(r["lead_id"], r["state"])} for r in await super().list_matchmaking_requests()]


def ctx(port, canary=0):
    return SimpleNamespace(settings=Settings(_env_file=None, CANARY_LEADS=canary), port=port, sim_day=3)


async def add_lead(conn, lead_id, text=None, status="engaged", owner="agent", persona=None, direction="in"):
    await conn.execute("insert into leads (lead_id, region, persona, status, owner) values (%s, 'EU', %s, %s, %s)",
                       (lead_id, json.dumps(persona or {"lang": "tr", "segment": "founder", "city": "Berlin",
                                                         "country": "DE"}), status, owner))
    if text:
        await conn.execute("insert into messages (lead_id, channel, direction, text, sim_day) values (%s, 'whatsapp', %s, %s, 1)",
                           (lead_id, direction, text))


def matches(port, lead_id=None):
    return [w for w in port.writes if w[0] == "matchmaking" and lead_id in (None, w[1])]


@pytest.mark.parametrize("text", [
    "VC ile birebir görüşme istiyorum", "Yatırımcılarla görüşmek istiyorum", "kesin bire bir VC görüşmesi istiyorum",
    "Can I get a meeting with investors?", "I'd like a 1:1 with a VC", "I would like investor matchmaking",
    "Can you set up a meeting with an investor?", "Yatırımcı eşleştirmesi talep ediyorum",
])
def test_wants_meeting_yes(text):
    assert wants_meeting(text)


@pytest.mark.parametrize("text", [
    "Bilet fiyatı nedir?", "Yatırımcı mısınız?", "I want a meeting about the venue", "",
    "Yatırımcı görüşmesi istemiyorum", "I don't want an investor meeting", None,
    "No investor meetings please", "I am not looking for investor meetings", "Yatırımcı görüşmesine ihtiyacım yok",
    "I met an investor at a meeting last year", "Investor ticket meeting point?",
    "Görüşürüz, bu arada ben de yatırımcıyım", "Is an investor meeting guaranteed?", "Yatırımcı görüşmesi garanti mi?",
    "yatırımcı eşleştirmesi var mı?",
])
def test_wants_meeting_no(text):
    assert not wants_meeting(text)


def test_pick_slot():
    assert pick_slot(SLOTS, "investor")["slot_id"] == "meet_01"
    assert pick_slot(SLOTS, "network")["slot_id"] == "meet_03"
    assert pick_slot([s for s in SLOTS if s["slot_id"] != "meet_01"], "investor")["slot_id"] == "meet_03"  # any open
    assert pick_slot([{**s, "available": 0} for s in SLOTS], "investor") is None
    assert pick_slot([], "investor") is None


def test_note_for_has_profile_but_no_contact_info():
    mem = {"segment": "founder mail me at a@b.co", "city": "Berlin", "country": "DE", "history": [
        {"channel": "whatsapp", "dir": "in", "text": "call me +49 151 2345678"}]}
    note = note_for(mem, "investor", "travel")
    assert len(note) <= 300 and "Berlin" in note and "founder" in note and "investor" in note
    assert "@" not in note and not re.search(r"\d{4}", note)
    assert len(note_for({**mem, "segment": "x" * 500}, "investor", "none")) <= 300


async def test_explicit_request_files_once(adb_conn):
    await add_lead(adb_conn, "L1", "VC ile birebir görüşme istiyorum")
    snap = uniform()
    snap["motivation"] = [0.9, 0.025, 0.025, 0.025, 0.025]
    await adb_conn.execute("insert into twin_snapshots (lead_id, sim_day, beliefs) values ('L1', 1, %s)",
                           (json.dumps(to_json(snap)),))
    port = Port()
    assert await run(ctx(port), adb_conn) == 1
    [m] = matches(port)
    assert m[1:3] == ("L1", "meet_01") and m[4] == idem_key("L1", "matchmaking", 0)
    rec = await db.kv_get(adb_conn, "match:L1")
    assert rec == {"slot_id": "meet_01", "slot_type": "Investor matchmaking REQUEST", "request_id": "orq_L1",
                   "state": "requested", "day": 3}
    [crm] = port.sent_to("L1", "crm")
    assert crm[5] == {"next_action": "await organizer decision on matchmaking request"}
    assert await run(ctx(port), adb_conn) == 0
    assert len(matches(port)) == 1 and not port.sent_to("L1", "send")
    assert await fact_for(adb_conn, "L1") == REQUESTED


async def test_prior_motivation_picks_office_hours(adb_conn):
    await add_lead(adb_conn, "L1", "Can I get a meeting with investors?", persona={"lang": "en", "motivation": "learning"})
    port = Port()
    await run(ctx(port), adb_conn)
    assert matches(port)[0][2] == "meet_03"


async def test_4xx_marks_failed_never_retries_and_never_freezes(adb_conn):
    await add_lead(adb_conn, "L1", "I would like investor matchmaking")
    port = Port(match_errors=[SandboxFatal(409, "slot full")])
    assert await run(ctx(port), adb_conn) == 0
    assert (await db.kv_get(adb_conn, "match:L1"))["state"] == "failed"
    kinds = [r[0] for r in await (await adb_conn.execute("select kind from incidents where lead_id = 'L1'")).fetchall()]
    assert kinds == ["matchmaking_failed"]
    status = (await (await adb_conn.execute("select status from leads where lead_id = 'L1'")).fetchone())[0]
    assert status == "engaged"
    assert await fact_for(adb_conn, "L1") is None
    await adb_conn.execute("insert into messages (lead_id, channel, direction, text, sim_day)"
                           " values ('L1', 'whatsapp', 'in', 'investor meeting again please', 2)")
    await run(ctx(port), adb_conn)
    assert len(matches(port)) == 1 and not port.sent_to("L1", "send") and not port.sent_to("L1", "crm")


async def test_retryable_leaves_no_record_and_retries_with_same_key(adb_conn):
    await add_lead(adb_conn, "L1", "I would like investor matchmaking")
    port = Port(match_errors=[SandboxRetryable(503, "busy")])
    assert await run(ctx(port), adb_conn) == 0
    assert await db.kv_get(adb_conn, "match:L1") is None
    assert not (await (await adb_conn.execute("select 1 from incidents")).fetchall())
    assert await run(ctx(port), adb_conn) == 1
    first, second = matches(port)
    assert first[4] == second[4] == idem_key("L1", "matchmaking", 0)


@pytest.mark.parametrize("status, owner", [("opted_out", "agent"), ("refused", "agent"), ("frozen", "agent"),
                                           ("engaged", "human")])
async def test_closed_or_human_leads_get_no_request(adb_conn, status, owner):
    await add_lead(adb_conn, "L1", "VC ile birebir görüşme istiyorum", status=status, owner=owner)
    port = Port()
    assert await run(ctx(port), adb_conn) == 0 and not port.writes


async def test_only_the_customers_own_words_trigger(adb_conn):
    await add_lead(adb_conn, "L1", "Would you like an investor meeting?", direction="out")
    await add_lead(adb_conn, "L2", "Bilet fiyatı nedir?")
    port = Port()
    assert await run(ctx(port), adb_conn) == 0 and not port.writes


async def test_canary_limits_candidates(adb_conn):
    await add_lead(adb_conn, "L1", "I would like investor matchmaking")
    await add_lead(adb_conn, "L2", "I would like investor matchmaking")
    port = Port()
    assert await run(ctx(port, canary=1), adb_conn) == 1
    assert [m[1] for m in matches(port)] == ["L1"]


async def test_state_refresh_and_approved_fact(adb_conn):
    await add_lead(adb_conn, "L1", "I would like investor matchmaking")
    port = Port()
    await run(ctx(port), adb_conn)
    port.states = {"L1": "approved"}
    await run(ctx(port), adb_conn)
    assert (await db.kv_get(adb_conn, "match:L1"))["state"] == "approved"
    assert await fact_for(adb_conn, "L1") == APPROVED
    port.states = {"L1": "rejected"}
    await run(ctx(port), adb_conn)  # no longer "requested": not refreshed again
    assert await fact_for(adb_conn, "L1") == APPROVED


async def test_no_open_slot_records_and_says_nothing(adb_conn):
    await add_lead(adb_conn, "L1", "I would like investor matchmaking")
    port = Port()

    async def full():
        return [{**s, "available": 0} for s in SLOTS]
    port.list_meeting_slots = full
    assert await run(ctx(port), adb_conn) == 0 and not matches(port)
    assert await fact_for(adb_conn, "L1") is None
    await run(ctx(port), adb_conn)
    assert not matches(port)


def test_fact_sentences_pass_the_text_gate():
    for s in (REQUESTED, APPROVED):
        assert check_text(s) is None and not re.search(r"\d", s)
        assert "guarantee" not in s.lower() and "garanti" not in s.lower()


async def test_requested_fact_reaches_the_writer_and_its_text_passes(env):  # noqa: F811
    reply = ("Talebinizi organizatöre ilettik; karar organizatörde, bu kesinleşmiş bir görüşme değil. "
             "Biletinizle ilgili sorunuz olursa buradayım.")
    router = Router(WriterOut=WriterOut(text=reply, abstain=False))
    llm = LLM(env.s, env.pool.connection, client=router)
    text = await write_message(llm, "investor", "follow_up", {"lead_id": "L1", "matchmaking": REQUESTED},
                               "whatsapp", "tr")
    assert REQUESTED in router.calls[0]["input"][1]["content"]
    assert text == reply and check_text(text) is None


async def test_422_is_failed_but_401_propagates_and_leaves_no_record(adb_conn):
    await add_lead(adb_conn, "L1", "I would like investor matchmaking")
    await add_lead(adb_conn, "L2", "I would like investor matchmaking")
    port = Port(match_errors=[SandboxUnprocessable(422, "bad"), SandboxFatal(401, "no key")])
    with pytest.raises(SandboxFatal):
        await run(ctx(port), adb_conn)
    assert (await db.kv_get(adb_conn, "match:L1"))["state"] == "failed"
    assert await db.kv_get(adb_conn, "match:L2") is None
    assert await run(ctx(port), adb_conn) == 1  # L2 asked again next tick, same key
    assert [m[1] for m in matches(port)] == ["L1", "L2", "L2"]


async def test_slots_retryable_keeps_the_cursor(adb_conn):
    await add_lead(adb_conn, "L1", "I would like investor matchmaking")
    port = Port()

    async def busy():
        raise SandboxRetryable(503, "busy")
    port.list_meeting_slots = busy
    assert await run(ctx(port), adb_conn) == 0
    assert await db.kv_get(adb_conn, "match_scan_id") is None and not port.writes


async def test_retryable_lead_does_not_refile_its_neighbour(adb_conn):
    await add_lead(adb_conn, "L1", "I would like investor matchmaking")
    await add_lead(adb_conn, "L2", "I would like investor matchmaking")
    port = Port(match_errors=[SandboxRetryable(503, "busy"), None])
    assert await run(ctx(port), adb_conn) == 1
    assert await run(ctx(port), adb_conn) == 1
    assert [m[1] for m in matches(port)] == ["L1", "L2", "L1"]


async def test_refresh_keeps_the_newest_request_per_lead(adb_conn):
    await add_lead(adb_conn, "L1", "I would like investor matchmaking")
    port = Port()
    await run(ctx(port), adb_conn)

    async def newest_first():
        return [{"request_id": "orq_new", "lead_id": "L1", "state": "approved"},
                {"request_id": "orq_old", "lead_id": "L1", "state": "rejected"}]
    port.list_matchmaking_requests = newest_first
    await run(ctx(port), adb_conn)
    assert (await db.kv_get(adb_conn, "match:L1"))["state"] == "approved"


async def test_blocked_lead_is_skipped_and_filed_once_unblocked(adb_conn):
    await add_lead(adb_conn, "L1", "VC ile birebir görüşme istiyorum")
    port = Port()
    assert await run(ctx(port), adb_conn, blocked={"L1"}) == 0 and not matches(port)
    assert await db.kv_get(adb_conn, "match:L1") is None
    assert await run(ctx(port), adb_conn) == 1  # its message was not skipped for good
