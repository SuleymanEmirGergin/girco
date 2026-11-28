import numpy as np

from agent.contracts import AttrSignal, Signal
from agent.twin.beliefs import (
    ATTRS,
    entropy,
    from_json,
    prior_for,
    silence_update,
    to_json,
    uniform,
    update,
)


def sig(attr, value, strength):
    return Signal(intent="other", intent_confidence=0.9, attrs=[AttrSignal(attr=attr, value=value, strength=strength)])


def test_strong_signal_moves_mass():
    b = uniform()
    b2 = update(b, Signal(intent="other", intent_confidence=0.9,
                          attrs=[AttrSignal(attr="motivation", value="investor", strength="strong")]))
    assert b2["motivation"][ATTRS["motivation"].index("investor")] > 0.5


def test_floor_prevents_lock_in():
    b = uniform()
    for _ in range(20):
        b = update(b, sig("motivation", "investor", "strong"))
    assert b["motivation"].min() >= 0.02 - 1e-9
    assert abs(b["motivation"].sum() - 1) < 1e-9


def test_weak_signal_moves_less_than_strong():
    i = ATTRS["motivation"].index("investor")
    strong = update(uniform(), sig("motivation", "investor", "strong"))["motivation"][i]
    weak = update(uniform(), sig("motivation", "investor", "weak"))["motivation"][i]
    assert 0.2 < weak < strong


def test_unknown_attr_is_ignored():
    b = uniform()
    for s in (sig("shoe_size", "42", "strong"), sig("motivation", "astronaut", "strong")):
        b2 = update(b, s)
        for a in ATTRS:
            np.testing.assert_allclose(b2[a], b[a])


def test_entropy_decreases_after_informative_signal():
    b = uniform()
    assert entropy(update(b, sig("obstacle", "budget", "strong"))) < entropy(b)


def test_json_roundtrip():
    b = update(uniform(), sig("team", "large", "strong"))
    b2 = from_json(to_json(b))
    assert set(b2) == set(ATTRS)
    for a in ATTRS:
        np.testing.assert_allclose(b2[a], b[a])


def test_prior_uses_known_persona_fields():
    b = prior_for({"team_size": "large", "lang": "tr"}, "nowhere")
    assert b["team"].argmax() == ATTRS["team"].index("large")
    np.testing.assert_allclose(b["stand"], [0.5, 0.5])  # unknown field, unknown region: uniform
    for a in ATTRS:
        assert abs(b[a].sum() - 1) < 1e-9


def test_silence_lowers_channel_and_cools_readiness():
    b = uniform()
    b2 = silence_update(b, "email")
    ch, rd = ATTRS["channel"], ATTRS["readiness"]
    assert b2["channel"][ch.index("email")] < b["channel"][ch.index("email")]
    assert b2["readiness"][rd.index("cold")] > b["readiness"][rd.index("cold")]
    assert b2["readiness"][rd.index("hot")] < b["readiness"][rd.index("hot")]
    assert abs(b2["readiness"].sum() - 1) < 1e-9


def test_value_aliases_in_update_and_prior():
    i = ATTRS["motivation"].index("investor")
    assert update(uniform(), sig("motivation", "investors", "strong"))["motivation"][i] > 0.5
    b = prior_for({"motivation": "turkey_entry", "booth": "yes"}, "US")
    assert b["motivation"].argmax() == ATTRS["motivation"].index("tr_entry")
    assert b["stand"].argmax() == ATTRS["stand"].index("yes")


def test_entropy_zero_safe():
    b = uniform()
    b["stand"] = np.array([1.0, 0.0])
    assert np.isfinite(entropy(b))


def test_silence_floors_readiness():
    b = uniform()
    b["readiness"] = np.array([0.96, 0.02, 0.02])
    for _ in range(30):
        b = silence_update(b, "voice")
    assert b["readiness"].min() >= 0.02 - 1e-12
    assert abs(b["readiness"].sum() - 1) < 1e-9
