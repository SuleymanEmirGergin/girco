import numpy as np

from agent.twin.beliefs import ATTRS, confusion, uniform
from agent.twin.policy import LeadState, PolicyConfig, choose, eig
from agent.twin.response_model import OfferFeatures, ResponseModel

OFFER = OfferFeatures(angle={"investor": 0.6, "network": 0.4}, price_z=0.0, requires_travel=True, duration_days=2)
CFG = PolicyConfig(margin=300.0, c_opt=1.5, c_touch=0.03, max_touches=5, min_gap_days=2, sim_days=21)
MODEL = ResponseModel.default()
ALL_OK = {"voice": "ok", "whatsapp": "ok", "email": "ok"}


def state(**kw):
    base = dict(status="new", owner="agent", touches=0, close_asked=False, last_touch_day=None,
                sim_day=3, consents=dict(ALL_OK), has_quote=False)
    return LeadState(**{**base, **kw})


def sharp(**known):
    b = uniform()
    for attr, value in known.items():
        p = np.full(len(ATTRS[attr]), 0.02)
        p[ATTRS[attr].index(value)] = 1 - 0.02 * (len(p) - 1)
        b[attr] = p
    return b


HOT = dict(readiness="hot", motivation="investor", obstacle="none", price_sens="low", team="small", stand="no")


def _brute_eig(p, p_reply, eps=0.15):
    def h(x):
        return -(x * np.log2(x)).sum()
    m = confusion(len(p), eps)
    p_ans = p @ m
    post = p[:, None] * m / p_ans  # column j: P(A | ans=j)
    return p_reply * (h(p) - sum(p_ans[j] * h(post[:, j]) for j in range(len(p))))


def test_eig_zero_for_certain_attribute():
    assert abs(eig(np.array([1.0 - 1e-12, 1e-12, 0.0 + 1e-12]), 1.0)) < 1e-6


def test_eig_matches_definition():
    p = np.array([0.5, 0.2, 0.2, 0.05, 0.05])
    assert abs(eig(p, 0.7) - _brute_eig(p, 0.7)) < 1e-9


def test_eig_higher_for_uncertain_attribute():
    assert eig(np.full(5, 0.2), 0.8) > eig(np.array([0.92, 0.02, 0.02, 0.02, 0.02]), 0.8)
    assert eig(np.full(5, 0.2), 0.8) > eig(np.full(5, 0.2), 0.4)


def test_hot_lead_gets_offer():
    d = choose(sharp(**HOT), state(), CFG, MODEL, OFFER)
    assert d.action_type == "offer"
    assert d.goal == "investor"
    assert d.values["offer"] == max(d.values.values())
    assert abs(sum(d.predicted.values()) - 1) < 1e-9


def test_reachable_cold_lead_with_unknown_motivation_gets_question():
    # cold (an offer loses money), reachable on its preferred channel, motivation unknown: a cheap question pays
    d = choose(sharp(readiness="cold", channel="voice"), state(), CFG, MODEL, OFFER)
    assert d.values["offer"] < 0 < d.values[f"ask:{d.goal}"]
    assert d.action_type == "ask" and d.channel == "voice"
    asks = [k for k in d.values if k.startswith("ask:")]
    assert len(asks) == 2 and {"offer", "wait"} <= set(d.values)


def test_fresh_lead_is_offered_not_interrogated():
    # with the default weight an uncertain but warm lead gets the offer at once (no ask-until-decay loop)
    assert choose(sharp(readiness="warm"), state(), CFG, MODEL, OFFER).action_type == "offer"


def test_ask_info_weight_is_read_from_config():
    b = sharp(readiness="warm")
    loud = CFG.model_copy(update={"ask_info_weight": 0.5})
    assert choose(b, state(), loud, MODEL, OFFER).action_type == "ask"
    assert choose(b, state(), CFG, MODEL, OFFER).action_type == "offer"


def test_no_second_buy_question_after_close_asked():
    d = choose(sharp(**HOT), state(status="offered", close_asked=True, has_quote=True, touches=1), CFG, MODEL, OFFER)
    assert d.action_type == "wait"
    assert set(d.values) == {"wait"}  # no offer, and no question whose answer could be used


def test_opted_out_channels_never_chosen():
    b = sharp(**HOT, channel="voice")
    d = choose(b, state(consents={"voice": "opted_out", "whatsapp": "ok", "email": "opted_out"}), CFG, MODEL, OFFER)
    assert d.channel == "whatsapp"
    d = choose(b, state(consents={"voice": "opted_out", "email": "unknown"}), CFG, MODEL, OFFER)
    assert d.action_type == "wait" and d.channel is None


def test_human_owned_lead_waits():
    assert choose(sharp(**HOT), state(owner="human"), CFG, MODEL, OFFER).action_type == "wait"
    for status in ("won", "refused", "opted_out", "frozen"):
        assert choose(sharp(**HOT), state(status=status), CFG, MODEL, OFFER).action_type == "wait"


def test_touch_cap_and_gap_force_wait():
    assert choose(sharp(**HOT), state(touches=5), CFG, MODEL, OFFER).action_type == "wait"
    assert choose(sharp(**HOT), state(touches=1, last_touch_day=2, sim_day=3), CFG, MODEL, OFFER).action_type == "wait"
    assert choose(sharp(**HOT), state(touches=1, last_touch_day=1, sim_day=3), CFG, MODEL, OFFER).action_type == "offer"


def test_maybe_allows_single_follow_up_not_offer():
    b = sharp(**{**HOT, "obstacle": "budget"})
    st = state(status="maybe", close_asked=True, touches=1, last_touch_day=0)
    d = choose(b, st, CFG, MODEL, OFFER)
    assert set(d.values) == {"follow_up", "wait"}
    assert d.action_type == "follow_up"
    assert d.goal == "budget"
    # the same lead after its follow-up: nothing left to do
    d = choose(b, st.model_copy(update={"follow_up_done": True, "touches": 2, "sim_day": 6}), CFG, MODEL, OFFER)
    assert d.action_type == "wait" and set(d.values) == {"wait"}


def test_maybe_to_exploration_question_keeps_offer_open():
    d = choose(sharp(**HOT), state(status="maybe", close_asked=False, touches=1, last_touch_day=0), CFG, MODEL, OFFER)
    assert "offer" in d.values and "follow_up" not in d.values
    assert d.action_type == "offer"


def test_no_questions_when_the_answer_cannot_be_used():
    b = sharp(readiness="cold")
    assert not any(k.startswith("ask:") for k in choose(b, state(touches=4), CFG, MODEL, OFFER).values)
    assert not any(k.startswith("ask:") for k in choose(b, state(sim_day=19), CFG, MODEL, OFFER).values)
    assert any(k.startswith("ask:") for k in choose(b, state(sim_day=18), CFG, MODEL, OFFER).values)


def test_deadline_waits_rather_than_forcing_a_losing_offer():
    d = choose(sharp(readiness="cold"), state(sim_day=20), CFG, MODEL, OFFER)
    assert d.values["wait"] == 0.0 and d.values["offer"] < 0
    assert d.action_type == "wait"
    assert choose(sharp(**HOT), state(sim_day=20), CFG, MODEL, OFFER).action_type == "offer"


def test_offer_value_counts_the_follow_up_after_maybe():
    b, st = sharp(**HOT), state()
    with_room = choose(b, st, CFG, MODEL, OFFER).values["offer"]
    no_room = choose(b, state(touches=4), CFG, MODEL, OFFER).values["offer"]  # no touch left for a follow-up
    assert with_room > no_room


def _run_lead(b, rng, outcome_of, days=21):
    """Drive one lead through daily ticks with choose; returns the list of (action, close_asked before)."""
    from agent.twin.beliefs import silence_update, update
    from agent.contracts import AttrSignal, Signal
    st, log = state(sim_day=0), []
    for day in range(days):
        st = st.model_copy(update={"sim_day": day})
        d = choose(b, st, CFG, MODEL, OFFER)
        if d.action_type == "wait":
            continue
        log.append((d.action_type, st.close_asked))
        out = outcome_of(d, rng)
        upd = {"touches": st.touches + 1, "last_touch_day": day}
        if d.action_type == "offer":
            upd["close_asked"] = True
        if d.action_type == "follow_up":
            upd["follow_up_done"] = True
        if out == "opt_out":
            upd["status"] = "opted_out"
        elif d.action_type in ("offer", "follow_up") and out in ("yes", "no"):
            upd["status"] = "won" if out == "yes" else "refused"
        elif out == "maybe":
            upd["status"] = "maybe"
        elif out != "silence":
            upd["status"] = "engaged"
        if out == "silence":
            b = silence_update(b, d.channel)
        elif d.action_type == "ask":
            value = ATTRS[d.goal][int(rng.integers(len(ATTRS[d.goal])))]
            b = update(b, Signal(intent="other", intent_confidence=0.9,
                                 attrs=[AttrSignal(attr=d.goal, value=value, strength="strong")]))
        st = st.model_copy(update=upd)
    return log


def test_multi_step_single_offer_single_follow_up_no_late_questions():
    from agent.twin.response_model import OUTCOMES
    rng = np.random.default_rng(11)
    sources = {
        "model": lambda d, r: OUTCOMES[r.choice(5, p=list(d.predicted.values()))],
        "always_maybe": lambda d, r: "maybe",
        "always_silence": lambda d, r: "silence",
    }
    n_offers, n_follow = 0, {}
    for name, outcome_of in sources.items():
        for _ in range(60):
            b = {a: rng.dirichlet(np.ones(len(v))) for a, v in ATTRS.items()}
            log = _run_lead(b, rng, outcome_of)
            actions = [a for a, _ in log]
            assert actions.count("offer") <= 1, (name, log)
            assert actions.count("follow_up") <= 1, (name, log)
            assert not any(a == "ask" and closed for a, closed in log), (name, log)
            assert len(log) <= CFG.max_touches
            n_offers += actions.count("offer")
            n_follow[name] = n_follow.get(name, 0) + actions.count("follow_up")
    assert n_offers > 0  # the scenarios actually reach the offer
    assert n_follow["always_maybe"] > 0  # and the follow-up path is exercised


def test_channel_tie_breaks_email_then_whatsapp_never_voice_by_list_order():
    from agent.twin.policy import pick_channel
    assert pick_channel(uniform(), state()) == "email"
    assert pick_channel(uniform(), state(consents={"voice": "ok", "whatsapp": "ok", "email": "opted_out"})) == "whatsapp"
    assert pick_channel(uniform(), state(consents={"voice": "ok"})) == "voice"
    assert pick_channel(sharp(channel="voice"), state()) == "voice"  # the twin's belief comes first
    assert pick_channel(sharp(channel="whatsapp"), state()) == "whatsapp"


async def test_loop_best_channel_uses_the_same_tie_break():
    from agent.loop import TEXT_CHANNELS, _best_channel
    assert _best_channel(uniform(), ALL_OK) == "email"
    assert _best_channel(uniform(), {"whatsapp": "ok", "voice": "ok"}) == "whatsapp"
    assert _best_channel(sharp(channel="voice"), ALL_OK, TEXT_CHANNELS) == "email"
