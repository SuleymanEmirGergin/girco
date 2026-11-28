import time

import numpy as np
import pytest

from agent.twin.beliefs import ATTRS
from agent.twin.lookahead import lookahead_batch, lookahead_values
from agent.twin.policy import choose
from agent.twin.response_model import OUTCOMES, ResponseModel
from tests.twin.test_policy import CFG, HOT, MODEL, OFFER, sharp, state

M = CFG.margin


def scripted(**logits):
    """A model whose outcome depends only on intercepts: e.g. scripted(no=0) always answers "no"."""
    W = np.zeros_like(MODEL.W)
    W[:, 0] = -50.0
    for k, v in logits.items():
        W[OUTCOMES.index(k), 0] = v
    return ResponseModel(W, 0)


def rng(seed=0):
    return np.random.default_rng(seed)


def test_lookahead_deterministic_with_seed():
    b, st = sharp(readiness="warm"), state()
    assert lookahead_values(b, st, CFG, MODEL, OFFER, rng=rng(5)) == lookahead_values(b, st, CFG, MODEL, OFFER, rng=rng(5))
    assert set(lookahead_values(b, st, CFG, MODEL, OFFER, rng=rng(5))) == set(choose(b, st, CFG, MODEL, OFFER).values)


def test_scalar_and_batch_agree():
    b, st = sharp(readiness="warm"), state(sim_day=3)
    assert lookahead_values(b, st, CFG, MODEL, OFFER, 256, rng=rng(2)) == lookahead_batch(
        [b], [st], CFG, MODEL, OFFER, 256, rng=rng(2))[0]
    # the same lead inside a larger batch: same values up to Monte Carlo noise
    r = rng(3)
    others = [{a: r.dirichlet(np.ones(len(v))) for a, v in ATTRS.items()} for _ in range(20)]
    alone = lookahead_values(b, st, CFG, MODEL, OFFER, 4000, rng=rng(4))
    inside = lookahead_batch([*others, b], [state()] * 20 + [st], CFG, MODEL, OFFER, 4000, rng=rng(5))[-1]
    assert alone.keys() == inside.keys()
    assert all(abs(alone[k] - inside[k]) < 8.0 for k in alone), (alone, inside)


def test_lookahead_prefers_offer_near_deadline():
    lv = lookahead_values(sharp(readiness="hot"), state(sim_day=20), CFG, MODEL, OFFER, rng=rng())
    assert not any(k.startswith("ask:") for k in lv)
    assert lv["offer"] > lv["wait"]
    assert choose(sharp(readiness="hot"), state(sim_day=20), CFG, MODEL, OFFER,
                  use_lookahead=True, rng=rng()).action_type == "offer"


def test_doing_nothing_is_worth_zero():
    assert lookahead_values(sharp(readiness="cold"), state(), CFG, MODEL, OFFER, rng=rng())["wait"] == 0.0


def test_non_question_values_are_the_analytic_ones():
    r = rng(8)
    beliefs = [{a: r.dirichlet(np.ones(len(v))) for a, v in ATTRS.items()} for _ in range(40)]
    states = [state(status="maybe" if i % 4 == 0 else "new", close_asked=i % 3 == 0, touches=i % 5,
                    sim_day=i % 21) for i in range(40)]
    for b, st, lv in zip(beliefs, states, lookahead_batch(beliefs, states, CFG, MODEL, OFFER, 8, rng=r)):
        one = choose(b, st, CFG, MODEL, OFFER).values
        assert all(abs(lv[k] - one[k]) < 1e-9 for k in lv if not k.startswith("ask:")), (lv, one)


def test_lookahead_keys_match_choose_candidates():
    r = rng(9)
    beliefs = [{a: r.dirichlet(np.ones(len(v))) for a, v in ATTRS.items()} for _ in range(60)]
    states = [state(status="maybe" if i % 5 == 0 else "new", close_asked=i % 3 == 0, touches=i % 6,
                    follow_up_done=i % 4 == 0, sim_day=i % 21) for i in range(60)]
    out = lookahead_batch(beliefs, states, CFG, MODEL, OFFER, n_particles=8, rng=r)
    for b, st, lv in zip(beliefs, states, out):
        assert set(lv) == set(choose(b, st, CFG, MODEL, OFFER).values)


def test_sure_sale_is_worth_the_margin():
    lv = lookahead_values(sharp(), state(), CFG, scripted(yes=0), OFFER, rng=rng())
    assert abs(lv["offer"] - M * (1 - CFG.c_touch)) < 1e-9


def test_refusal_and_opt_out_end_the_rollout():
    lv = lookahead_values(sharp(), state(), CFG, scripted(no=0), OFFER, rng=rng())
    assert abs(lv["offer"] + CFG.c_touch * M) < 1e-9  # one touch, refused, nothing after
    assert lv["wait"] == 0.0
    assert all(abs(lv[k] + CFG.c_touch * M) < 1e-9 for k in lv if k.startswith("ask:"))  # no offer after it
    lv = lookahead_values(sharp(), state(), CFG, scripted(opt_out=0), OFFER, rng=rng())
    assert abs(lv["offer"] + (CFG.c_touch + CFG.c_opt) * M) < 1e-9
    assert all(abs(lv[k] + (CFG.c_touch + CFG.c_opt) * M) < 1e-9 for k in lv if k.startswith("ask:"))


def test_rollout_offers_once_and_follows_up_once():
    model = scripted(yes=0, maybe=0)  # every touch: yes or maybe, 50/50
    win = M * (0.5 - CFG.c_touch)  # value of one 50/50 sale attempt
    lv = lookahead_values(sharp(), state(), CFG, model, OFFER, 4000, rng=rng(1))
    assert abs(lv["offer"] - 1.5 * win) < 1e-9  # analytic: offer, then one follow-up after a maybe
    # question first, then the rollout offers and follows up exactly once (a repeat would add ~0.25 margin)
    asks = [k for k in lv if k.startswith("ask:")]
    assert asks and all(abs(lv[k] - (-CFG.c_touch * M + 1.5 * win)) < 10 for k in asks), lv


def test_lookahead_blocked_lead_only_waits():
    assert lookahead_values(sharp(), state(owner="human"), CFG, MODEL, OFFER, rng=rng()) == {"wait": 0.0}


def test_lookahead_requires_rng():
    with pytest.raises(ValueError):
        choose(sharp(**HOT), state(), CFG, MODEL, OFFER, use_lookahead=True)
    with pytest.raises(TypeError):
        lookahead_values(sharp(), state(), CFG, MODEL, OFFER)


def test_lookahead_1000_leads_under_4s():
    r = rng(42)
    beliefs = [{a: r.dirichlet(np.ones(len(v))) for a, v in ATTRS.items()} for _ in range(1000)]
    states = [state(touches=int(r.integers(0, 4)), sim_day=int(r.integers(0, 21)), close_asked=bool(r.random() < 0.2))
              for _ in range(1000)]
    t = time.perf_counter()
    out = lookahead_batch(beliefs, states, CFG, MODEL, OFFER, n_particles=64, rng=r)
    elapsed = time.perf_counter() - t
    assert len(out) == 1000 and all("wait" in d for d in out)
    assert elapsed < 4.0, elapsed
