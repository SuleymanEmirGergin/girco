"""One-step decision policy: expected information gain, action values and the stopping rule.

The gate and value helpers take scalars or arrays, so the lookahead rollout reuses the exact same rules.
"""
import numpy as np
from pydantic import BaseModel

from agent.contracts import ActionType, Channel
from agent.twin.beliefs import ATTRS, EPS, Belief, h_bits
from agent.twin.response_model import OUTCOMES, OfferFeatures, ResponseModel, features

ASKABLE = ("motivation", "obstacle", "price_sens", "team", "stand")
CLOSED_STATUSES = {"won", "refused", "opted_out", "frozen"}
DEADLINE_DAYS = 2  # in the last DEADLINE_DAYS days an answer can no longer be used: no questions
# default margin share per bit of expected information (controller ruling): higher weights make fresh leads
# get asked while V(offer) decays and never get an offer. Live value: PolicyConfig.ask_info_weight.
ASK_INFO_WEIGHT = 0.05

YES, MAYBE, NO, OPT_OUT, SILENCE = (OUTCOMES.index(k) for k in OUTCOMES)


class LeadState(BaseModel):
    """What the policy needs to know about a lead right now.

    status="maybe" means the lead's last answer was a "maybe". It only counts as the post-offer state
    when close_asked is True: then the single follow_up is the only action left. A "maybe" to an exploration
    question (close_asked False) is treated like any open lead, so offer and questions stay available.
    follow_up_done is derived by the loop from executed follow_up decisions.
    """

    status: str
    owner: str
    touches: int
    close_asked: bool
    last_touch_day: int | None
    sim_day: int
    consents: dict[str, str]
    has_quote: bool
    follow_up_done: bool = False


class PolicyConfig(BaseModel):
    margin: float
    c_opt: float
    c_touch: float
    max_touches: int
    min_gap_days: int
    sim_days: int
    ask_info_weight: float = ASK_INFO_WEIGHT


class Decision(BaseModel):
    action_type: ActionType
    channel: Channel | None
    goal: str
    values: dict[str, float]
    predicted: dict[str, float]


def eig(p_attr: np.ndarray, p_reply, eps: float = EPS["strong"]):
    """p_reply * I(A; answer) for the symmetric confusion-matrix answer model. Accepts (..., K) batches.

    I = H(A) - E_ans[H(A|ans)] = H(ans) - H(ans|A); with this matrix H(ans|A) is the same for every A,
    so the closed form needs only the answer marginal.
    """
    p = np.asarray(p_attr, float)
    off = eps / (p.shape[-1] - 1)
    h_noise = -((1 - eps) * np.log2(1 - eps) + eps * np.log2(off))
    gain = np.asarray(p_reply) * (h_bits(p * (1 - eps - off) + off) - h_noise)
    return float(gain) if gain.ndim == 0 else gain


def p_reply(p: np.ndarray) -> np.ndarray:
    return 1 - p[..., SILENCE] - p[..., OPT_OUT]


def gates(close, maybe, follow_up_done, touches, days_left, cfg: PolicyConfig) -> dict[str, np.ndarray]:
    """Which action kinds are allowed. Scalars or arrays; `maybe` means status == "maybe"."""
    close, maybe, done = (np.asarray(x, bool) for x in (close, maybe, follow_up_done))
    return {
        "offer": ~close,  # the buy question is asked once
        "follow_up": close & maybe & ~done,  # one follow-up after a "maybe" to the offer
        # a question only pays off if a later touch can use the answer
        "ask": ~close & (np.asarray(touches) < cfg.max_touches - 1) & (np.asarray(days_left) > DEADLINE_DAYS),
    }


def follow_up_possible_later(touches, days_left, cfg: PolicyConfig) -> np.ndarray:
    """Is there room for a touch after this one (touch cap and day gap)?"""
    return (np.asarray(touches) + 1 < cfg.max_touches) & (np.asarray(days_left) > cfg.min_gap_days)


def v_follow_up(p: np.ndarray, cfg: PolicyConfig) -> np.ndarray:
    return cfg.margin * (p[..., YES] - p[..., OPT_OUT] * cfg.c_opt - cfg.c_touch)


def v_offer(p: np.ndarray, p_follow_up_next: np.ndarray, later_ok, cfg: PolicyConfig) -> np.ndarray:
    """P(yes)*m - P(opt)*C_opt - c_touch + P(maybe)*V_next, V_next = the follow-up's value if one fits."""
    v_next = np.where(later_ok, np.maximum(0.0, v_follow_up(p_follow_up_next, cfg)), 0.0)
    return cfg.margin * (p[..., YES] - p[..., OPT_OUT] * cfg.c_opt - cfg.c_touch) + p[..., MAYBE] * v_next


def v_ask(p: np.ndarray, gain, cfg: PolicyConfig) -> np.ndarray:
    # gain = eig(...), which already carries the P(reply) factor
    return cfg.margin * (-cfg.c_touch - p[..., OPT_OUT] * cfg.c_opt + gain * cfg.ask_info_weight)


def blocked_reason(st: LeadState, cfg: PolicyConfig) -> str | None:
    if st.owner != "agent":
        return "human_owned"
    if st.status in CLOSED_STATUSES:
        return st.status
    if st.touches >= cfg.max_touches:
        return "touch_cap"
    if st.last_touch_day is not None and st.sim_day - st.last_touch_day < cfg.min_gap_days:
        return "gap"
    if not any(v == "ok" for v in st.consents.values()):
        return "no_channel"
    return None


CHANNEL_TIE_ORDER = ("voice", "whatsapp", "email")  # on a belief tie the later one wins: email > whatsapp > voice


def channel_key(b: Belief, channel: str) -> tuple[float, int]:
    """The twin's channel belief first (rounded, so float noise counts as a tie), then the fixed tie order."""
    return round(float(b["channel"][ATTRS["channel"].index(channel)]), 9), CHANNEL_TIE_ORDER.index(channel)


def pick_channel(b: Belief, st: LeadState) -> str:
    ok = [c for c in ATTRS["channel"] if st.consents.get(c) == "ok"]
    return max(ok, key=lambda c: channel_key(b, c))


def offer_goal(b: Belief, offer: OfferFeatures) -> str:
    """The motivation angle to pitch: most likely motivation weighted by the event's angle."""
    angle = np.array([offer.angle.get(m, 0.0) for m in ATTRS["motivation"]])
    return ATTRS["motivation"][int(np.argmax(b["motivation"] * (angle + 1e-9)))]


def follow_up_goal(b: Belief) -> str:
    obstacles = [o for o in ATTRS["obstacle"] if o != "none"]
    return max(obstacles, key=lambda o: b["obstacle"][ATTRS["obstacle"].index(o)])


def candidates(b: Belief, st: LeadState, cfg: PolicyConfig, model: ResponseModel, offer: OfferFeatures, chan: str):
    """name -> (action_type, goal, outcome probabilities, one-step value). Excludes "wait"."""
    def proba(action, touches=st.touches):
        return model.proba(features(b, action, chan, offer, touches))

    days_left = cfg.sim_days - st.sim_day
    g = gates(st.close_asked, st.status == "maybe", st.follow_up_done, st.touches, days_left, cfg)
    out = {}
    if g["follow_up"]:
        p = proba("follow_up")
        out["follow_up"] = ("follow_up", follow_up_goal(b), p, float(v_follow_up(p, cfg)))
    if g["offer"]:
        p = proba("offer")
        later = follow_up_possible_later(st.touches, days_left, cfg)
        value = v_offer(p, proba("follow_up", st.touches + 1), later, cfg)
        out["offer"] = ("offer", offer_goal(b, offer), p, float(value))
    if g["ask"]:
        p = proba("ask")
        gains = {a: eig(b[a], p_reply(p)) for a in ASKABLE}
        for a in sorted(gains, key=gains.get, reverse=True)[:2]:
            out[f"ask:{a}"] = ("ask", a, p, float(v_ask(p, gains[a], cfg)))
    return out


def choose(
    b: Belief, st: LeadState, cfg: PolicyConfig, model: ResponseModel, offer: OfferFeatures,
    use_lookahead: bool = False, rng: np.random.Generator | None = None,
) -> Decision:
    """argmax over candidates; waiting is worth 0, and ties go to acting (wait is compared last)."""
    reason = blocked_reason(st, cfg)
    if reason:
        return Decision(action_type="wait", channel=None, goal=reason, values={"wait": 0.0}, predicted={})
    chan = pick_channel(b, st)
    cands = candidates(b, st, cfg, model, offer, chan)
    values = {name: c[3] for name, c in cands.items()}
    values["wait"] = 0.0
    if use_lookahead:
        if rng is None:
            raise ValueError("use_lookahead needs a seeded rng")
        from agent.twin.lookahead import lookahead_values  # lookahead imports this module

        values = lookahead_values(b, st, cfg, model, offer, rng=rng)
    best = max(values, key=values.get)
    if best == "wait":
        return Decision(action_type="wait", channel=None, goal="", values=values, predicted={})
    action_type, goal, p, _ = cands[best]
    return Decision(action_type=action_type, channel=chan, goal=goal, values=values,
                    predicted={k: float(v) for k, v in zip(OUTCOMES, p)})
