"""Lookahead values for every candidate: analytic for offer, follow_up and wait, Monte Carlo for questions.

offer, follow_up and wait use the closed-form one-step values (their expectations equal the simulation's,
and MC noise on them flipped decisions). wait is 0: waiting forever earns nothing. Only a question's value
depends on how the answer changes later decisions, so only `ask:*` candidates are simulated: the question,
then a greedy rollout to the horizon. Rows = (lead, ask candidate, particle), one numpy pass. MC values are
realized profit: sales minus touch and opt-out costs, with no information bonus in the rollout.

Simulation model (one choice, applied everywhere): outcome probabilities come from the response model
evaluated on the row's CURRENT belief, which is exactly what live `choose` predicts. Particles are true
attribute values drawn from the belief. They only generate the answers to questions (answer ~ confusion
row of the true value, whose marginal is the belief's own predictive). We do not average softmax over
one-hot particles, because live predictions are not that mixture.

shortcut: the rollout keeps the first channel, spaces touches exactly min_gap_days apart and asks only
as the first action (with no info bonus a question never beats waiting); upgrade if replays look off.
"""
import numpy as np

from agent.twin.beliefs import ATTRS, EPS, Belief, bayes, silence
from agent.twin.policy import (
    ASKABLE, MAYBE, NO, OPT_OUT, SILENCE, YES, LeadState, PolicyConfig,
    blocked_reason, eig, follow_up_possible_later, gates, p_reply, pick_channel, v_follow_up, v_offer,
)
from agent.twin.response_model import (
    OFFER_WEIGHT, TOUCH_COL, TOUCH_SCALE, OfferFeatures, ResponseModel, feature_matrix,
)

WAIT, OFFER, FOLLOW_UP = 0, 1, 2  # then 3 + j asks ASKABLE[j]
_IS_OFFER = np.array([0.0, OFFER_WEIGHT["offer"], OFFER_WEIGHT["follow_up"]] + [0.0] * len(ASKABLE))


def _code(name: str) -> int:
    if name.startswith("ask:"):
        return 3 + ASKABLE.index(name[4:])
    return {"wait": WAIT, "offer": OFFER, "follow_up": FOLLOW_UP}[name]


def _sample(p: np.ndarray, u: np.ndarray) -> np.ndarray:
    """Index draws from rows of p (..., K) given uniforms u (...)."""
    return np.minimum((u[..., None] > np.cumsum(p, -1)).sum(-1), p.shape[-1] - 1)


def _probas(model: ResponseModel, b: Belief, chan, offer: OfferFeatures, touches):
    """Outcome probabilities for offer, follow-up now and follow-up one touch later."""
    x_ask, x_off = feature_matrix(b, 0.0, chan, offer, touches), feature_matrix(b, 1.0, chan, offer, touches)
    x_fu = x_ask + OFFER_WEIGHT["follow_up"] * (x_off - x_ask)  # features are linear in the offer weight
    x_fu_next = x_fu.copy()
    x_fu_next[..., TOUCH_COL] += TOUCH_SCALE
    return model.proba(x_off), model.proba(x_fu), model.proba(x_fu_next)


def lookahead_batch(
    beliefs: list[Belief], states: list[LeadState], cfg: PolicyConfig, model: ResponseModel,
    offer: OfferFeatures, n_particles: int = 64, *, rng: np.random.Generator,
) -> list[dict[str, float]]:
    out: list[dict[str, float]] = [{"wait": 0.0} for _ in beliefs]
    open_ix = [i for i, st in enumerate(states) if not blocked_reason(st, cfg)]
    if not open_ix:
        return out
    stacked = {a: np.stack([b[a] for b in beliefs]) for a in ATTRS}  # (L, K)
    touches0 = np.array([s.touches for s in states])
    days_left0 = cfg.sim_days - np.array([s.sim_day for s in states])
    close0 = np.array([s.close_asked for s in states])
    maybe0 = np.array([s.status == "maybe" for s in states])
    done0 = np.array([s.follow_up_done for s in states])
    chan_l = np.zeros(len(beliefs), int)
    chan_l[open_ix] = [ATTRS["channel"].index(pick_channel(beliefs[i], states[i])) for i in open_ix]

    # candidates exactly as policy.candidates, for all leads at once; analytic values except for questions
    g = gates(close0, maybe0, done0, touches0, days_left0, cfg)
    p_off, p_fu, p_fu_next = _probas(model, stacked, chan_l, offer, touches0)
    v_off = v_offer(p_off, p_fu_next, follow_up_possible_later(touches0, days_left0, cfg), cfg)
    v_fu = v_follow_up(p_fu, cfg)
    p_ask = model.proba(feature_matrix(stacked, 0.0, chan_l, offer, touches0))
    gains = np.stack([eig(stacked[a], p_reply(p_ask)) for a in ASKABLE], -1)
    top2 = np.argsort(-gains, -1, kind="stable")[:, :2]
    lead_ix, names = [], []
    for i in open_ix:
        out[i] = {}
        if g["follow_up"][i]:
            out[i]["follow_up"] = float(v_fu[i])
        if g["offer"][i]:
            out[i]["offer"] = float(v_off[i])
        if g["ask"][i]:
            for j in top2[i]:
                lead_ix.append(i)
                names.append(f"ask:{ASKABLE[j]}")
    if lead_ix:
        _simulate_asks(out, lead_ix, names, stacked, touches0, days_left0, close0, maybe0, done0, chan_l,
                       cfg, model, offer, n_particles, rng)
    for i in open_ix:
        out[i]["wait"] = 0.0  # last, so ties go to acting
    return out


def _simulate_asks(out, lead_ix, names, stacked, touches0, days_left0, close0, maybe0, done0, chan_l,
                   cfg, model, offer, n_particles, rng):
    """Monte Carlo value of each (lead, question): ask now, then the greedy no-bonus rollout."""
    P, m = n_particles, cfg.margin
    lead = np.repeat(np.asarray(lead_ix), P)  # row -> lead
    part = np.tile(np.arange(P), len(lead_ix))  # row -> particle
    code0 = np.repeat([_code(n) for n in names], P)
    chan = chan_l[lead]
    belief = {a: stacked[a][lead] for a in ATTRS}
    truth = {}  # one draw per (lead, particle), shared by that lead's candidates
    for a in ATTRS:
        truth[a] = _sample(stacked[a][:, None, :], rng.random((len(touches0), P)))[lead, part]
    touches = touches0[lead].astype(float)
    day = np.zeros(lead.size)  # days elapsed since now
    days_left = days_left0[lead]
    close, maybe, done = close0[lead].copy(), maybe0[lead].copy(), done0[lead].copy()
    alive = np.ones(lead.size, bool)  # False once won, refused, opted out or done acting
    ret = np.zeros(lead.size)
    eps = EPS["strong"]

    def act(idx: np.ndarray, code: np.ndarray):
        """Simulate `code` on rows `idx`; updates the row state in place."""
        b = {a: belief[a][idx] for a in ATTRS}
        p = model.proba(feature_matrix(b, _IS_OFFER[code], chan[idx], offer, touches[idx]))
        outcome = _sample(p, rng.random(idx.size))
        is_offer, is_fu = code == OFFER, code == FOLLOW_UP
        sale = is_offer | is_fu
        won = sale & (outcome == YES)
        opt = outcome == OPT_OUT
        ret[idx] += m * (won - opt * cfg.c_opt - cfg.c_touch)
        alive[idx[opt | won | (sale & (outcome == NO))]] = False
        close[idx[is_offer]] = True
        done[idx[is_fu]] = True
        maybe[idx] = np.where(sale, outcome == MAYBE, maybe[idx])
        replied = np.isin(outcome, (YES, MAYBE, NO))
        for j, a in enumerate(ASKABLE):
            rows = idx[replied & (code == 3 + j)]
            if rows.size:
                k = len(ATTRS[a])
                wrong = rng.integers(1, k, rows.size)  # uniform over the k-1 wrong values
                seen = np.where(rng.random(rows.size) < 1 - eps, truth[a][rows], (truth[a][rows] + wrong) % k)
                belief[a][rows] = bayes(belief[a][rows], seen, eps)
        quiet = idx[outcome == SILENCE]
        if quiet.size:
            cooled = silence({a: belief[a][quiet] for a in ("channel", "readiness")}, chan[quiet])
            for a in ("channel", "readiness"):
                belief[a][quiet] = cooled[a]
        touches[idx] += 1
        day[idx] += cfg.min_gap_days

    act(np.arange(lead.size), code0)

    while True:
        idx = np.flatnonzero(alive & (touches < cfg.max_touches) & (day < days_left))
        if not idx.size:
            break
        b, t, dl = {a: belief[a][idx] for a in ATTRS}, touches[idx], days_left[idx] - day[idx]
        p_off, p_fu, p_fu_next = _probas(model, b, chan[idx], offer, t)
        gi = gates(close[idx], maybe[idx], done[idx], t, dl, cfg)
        cols = np.stack([
            np.zeros(idx.size),  # wait
            np.where(gi["offer"], v_offer(p_off, p_fu_next, follow_up_possible_later(t, dl, cfg), cfg), -np.inf),
            np.where(gi["follow_up"], v_follow_up(p_fu, cfg), -np.inf),
        ], -1)
        code = np.argmax(cols, -1)
        # beliefs do not move while waiting, so a greedy wait now is a wait forever: stop the row
        alive[idx[code == WAIT]] = False
        go = code != WAIT
        if not go.any():
            break
        act(idx[go], code[go])

    for i, name, v in zip(lead_ix, names, ret.reshape(len(lead_ix), P).mean(1)):
        out[i][name] = float(v)


def lookahead_values(
    b: Belief, st: LeadState, cfg: PolicyConfig, model: ResponseModel, offer: OfferFeatures,
    n_particles: int = 64, *, rng: np.random.Generator,
) -> dict[str, float]:
    return lookahead_batch([b], [st], cfg, model, offer, n_particles, rng=rng)[0]
