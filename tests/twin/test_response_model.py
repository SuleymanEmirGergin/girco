import numpy as np

from agent.twin.beliefs import ATTRS, uniform
from agent.twin.response_model import (
    OUTCOMES,
    OfferFeatures,
    ResponseModel,
    brier,
    event_offer_features,
    features,
)

OFFER = OfferFeatures(angle={"investor": 0.6, "network": 0.4}, price_z=0.0, requires_travel=True, duration_days=2)


def sharp(**known):
    b = uniform()
    for attr, value in known.items():
        p = np.full(len(ATTRS[attr]), 0.02)
        p[ATTRS[attr].index(value)] = 1 - 0.02 * (len(p) - 1)
        b[attr] = p
    return b


def test_predict_is_distribution():
    p = ResponseModel.default().predict(uniform(), "ask", "email", OFFER, 0)
    assert set(p) == set(OUTCOMES)
    assert all(v >= 0 for v in p.values())
    assert abs(sum(p.values()) - 1) < 1e-9


def test_features_fixed_length_and_batchable():
    f = features(uniform(), "offer", "voice", OFFER, 2)
    assert f.ndim == 1
    batch = {a: np.tile(p, (4, 1)) for a, p in uniform().items()}
    from agent.twin.response_model import feature_matrix
    fb = feature_matrix(batch, np.ones(4), np.zeros(4, int), OFFER, np.full(4, 2))
    assert fb.shape == (4, f.size)
    np.testing.assert_allclose(fb[0], f)


def test_hot_investor_offer_beats_cold_learner():
    m = ResponseModel.default()
    hot = m.predict(sharp(readiness="hot", motivation="investor", obstacle="none"), "offer", "voice", OFFER, 1)
    cold = m.predict(sharp(readiness="cold", motivation="learning"), "offer", "voice", OFFER, 1)
    assert hot["yes"] > 0.4
    assert hot["yes"] > 3 * cold["yes"]


def test_more_touches_raise_opt_out():
    m = ResponseModel.default()
    ps = [m.predict(uniform(), "ask", "email", OFFER, t)["opt_out"] for t in range(6)]
    assert all(a < b for a, b in zip(ps, ps[1:]))


def test_brier_perfect_and_worst():
    assert brier({"yes": 1, "maybe": 0, "no": 0, "opt_out": 0, "silence": 0}, "yes") == 0
    assert brier({"yes": 0, "maybe": 0, "no": 1, "opt_out": 0, "silence": 0}, "yes") == 2


def _synthetic(n, rng):
    """Random beliefs and actions, outcomes drawn from a hidden 'true' model."""
    true_w = ResponseModel.default().W.copy()
    true_w[0, :] *= -1  # flip every 'yes' weight: the default is badly wrong here
    true_w[3, 0] += 1.5  # and opt-outs are far more common than it thinks
    truth = ResponseModel(true_w, 0)
    from agent.twin.response_model import feature_matrix
    b = {a: rng.dirichlet(np.ones(len(v)), size=n) for a, v in ATTRS.items()}
    X = feature_matrix(b, rng.integers(0, 2, n), rng.integers(0, 3, n), OFFER, rng.integers(0, 6, n))
    P = truth.proba(X)
    y = np.array([rng.choice(len(OUTCOMES), p=p) for p in P])
    return X, y


def _mean_brier(model, X, y):
    P = model.proba(X)
    return float(((P - np.eye(len(OUTCOMES))[y]) ** 2).sum(1).mean())


def test_refit_skipped_under_200_samples():
    rng = np.random.default_rng(1)
    X, y = _synthetic(199, rng)
    m = ResponseModel.default()
    assert m.refit(X, y) is m


def test_refit_reduces_brier_on_synthetic_data():
    rng = np.random.default_rng(7)
    X, y = _synthetic(2000, rng)
    Xt, yt = _synthetic(2000, rng)
    m = ResponseModel.default()
    m2 = m.refit(X, y)
    assert m2.n_fitted == 2000
    assert _mean_brier(m2, Xt, yt) < _mean_brier(m, Xt, yt) - 0.05


def test_refit_accepts_outcome_names():
    rng = np.random.default_rng(3)
    X, y = _synthetic(300, rng)
    m = ResponseModel.default()
    np.testing.assert_allclose(m.refit(X, np.array(OUTCOMES)[y]).W, m.refit(X, y).W)


def test_json_roundtrip():
    m = ResponseModel.default()
    m2 = ResponseModel.from_json(m.to_json())
    np.testing.assert_allclose(m2.W, m.W)
    assert m2.n_fitted == m.n_fitted


def test_event_offer_features_defaults_and_overrides():
    o = event_offer_features({"banned_claims": [], "ticket_types": []})
    assert abs(sum(o.angle.values()) - 1) < 1e-9
    o2 = event_offer_features({"angle": {"network": 2, "learning": 2, "bogus": 5}, "requires_travel": False})
    assert o2.angle == {"network": 0.5, "learning": 0.5}
    assert o2.requires_travel is False


def test_brier_rejects_unknown_outcome():
    import pytest
    with pytest.raises(ValueError):
        brier({"yes": 1.0}, "purchase")


def test_offer_angle_validation():
    import pytest
    for bad in ({"investor": -1.0}, {"investor": float("nan")}, {"investor": float("inf")}):
        with pytest.raises(ValueError):
            OfferFeatures(angle=bad, price_z=0, requires_travel=True, duration_days=2)
    o = OfferFeatures(angle={"bogus": 3.0}, price_z=0, requires_travel=True, duration_days=2)
    assert o.angle == {m: 0.2 for m in ATTRS["motivation"]}
