"""Shared multinomial logistic response model: P(outcome | twin belief, action, channel, offer, touches)."""
from dataclasses import dataclass

import math

import numpy as np
from pydantic import BaseModel, field_validator

from agent.twin.beliefs import ATTRS, Belief

OUTCOMES = ("yes", "maybe", "no", "opt_out", "silence")
FEATURE_NAMES = (
    "bias", "offer", "readiness", "offer_x_readiness", "fit", "offer_x_fit",
    "price_x_sens", "obstacle", "channel_fit", "touches", "travel_x_obstacle",
)
TOUCH_SCALE = 0.2  # touches enter the features as touches * TOUCH_SCALE
TOUCH_COL = FEATURE_NAMES.index("touches")
MIN_REFIT = 200
REFIT_STEPS = 300
# a follow-up after "maybe" re-raises the purchase only implicitly
OFFER_WEIGHT = {"offer": 1.0, "follow_up": 0.5}
DEFAULT_ANGLE = {"investor": 0.35, "network": 0.3, "tr_entry": 0.2, "learning": 0.1, "other": 0.05}

_LEVEL3 = np.array([0.0, 0.5, 1.0])  # cold/warm/hot and low/mid/high as 0..1
_NONE = ATTRS["obstacle"].index("none")
_TRAVEL = ATTRS["obstacle"].index("travel")


class OfferFeatures(BaseModel):
    angle: dict[str, float]
    price_z: float
    requires_travel: bool
    duration_days: int

    @field_validator("angle")
    @classmethod
    def _normalize_angle(cls, v: dict[str, float]) -> dict[str, float]:
        if any(not math.isfinite(w) or w < 0 for w in v.values()):
            raise ValueError("angle weights must be finite and nonnegative")
        known = {k: float(w) for k, w in v.items() if k in ATTRS["motivation"]}
        total = sum(known.values())
        if total <= 0:
            return {m: 1.0 / len(ATTRS["motivation"]) for m in ATTRS["motivation"]}
        return {k: w / total for k, w in known.items()}


def event_offer_features(policies: dict) -> OfferFeatures:
    # shortcut: /policies documents only banned_claims and ticket_types; the rest are optional keys with defaults
    return OfferFeatures(
        angle={k: float(v) for k, v in (policies.get("angle") or DEFAULT_ANGLE).items()},
        price_z=float(policies.get("price_z", 0.0)),
        requires_travel=bool(policies.get("requires_travel", True)),
        duration_days=int(policies.get("duration_days", 2)),
    )


def feature_matrix(b: Belief, is_offer, chan_idx, offer: OfferFeatures, touches) -> np.ndarray:
    """Vectorized features: belief arrays (..., K); is_offer, chan_idx, touches scalar or (...). Returns (..., F)."""
    batch = b["channel"].shape[:-1]
    is_offer = np.asarray(is_offer, float)
    readiness = b["readiness"] @ _LEVEL3
    angle = np.array([offer.angle.get(m, 0.0) for m in ATTRS["motivation"]])
    fit = b["motivation"] @ angle
    chan = np.broadcast_to(np.asarray(chan_idx), batch)[..., None]
    terms = (
        np.ones(batch),
        is_offer,
        readiness,
        is_offer * readiness,
        fit,
        is_offer * fit,
        (b["price_sens"] @ _LEVEL3) * offer.price_z,
        1 - b["obstacle"][..., _NONE],
        np.take_along_axis(b["channel"], chan, -1)[..., 0],
        np.asarray(touches, float) * TOUCH_SCALE,
        b["obstacle"][..., _TRAVEL] * float(offer.requires_travel),
    )
    X = np.empty(batch + (len(terms),))
    for j, term in enumerate(terms):
        X[..., j] = term
    return X


def features(b: Belief, action_type: str, channel: str, offer: OfferFeatures, touches: int) -> np.ndarray:
    return feature_matrix(b, OFFER_WEIGHT.get(action_type, 0.0), ATTRS["channel"].index(channel), offer, touches)


def _softmax(z: np.ndarray) -> np.ndarray:
    z = np.exp(z - z.max(-1, keepdims=True))
    return z / z.sum(-1, keepdims=True)


# rows: OUTCOMES; columns: FEATURE_NAMES. Hand-set: offer x hot x fit drives yes, touches drive opt_out.
_DEFAULT_W = np.array([
    # bias  off   rdy  o*r   fit  o*f  price obst  chan  tch  trav
    [-2.5, -0.5,  1.0, 3.0,  0.5, 2.0, -1.0, -1.2,  1.0, -0.3, -1.5],  # yes
    [-1.0,  0.3,  0.5, 0.5,  0.5, 0.5,  0.2,  0.6,  0.6, -0.2,  0.3],  # maybe
    [-1.2,  0.8, -0.8, -0.5, -0.3, -0.5, 0.8,  0.8,  0.3,  0.2,  0.5],  # no
    [-3.5,  0.3, -0.5, 0.0,  0.0, 0.0,  0.3,  0.2, -0.8,  2.5,  0.2],  # opt_out
    [ 0.0,  0.0, -0.8, 0.0, -0.3, 0.0,  0.0,  0.2, -1.5,  0.3,  0.0],  # silence
])


@dataclass
class ResponseModel:
    W: np.ndarray  # (len(OUTCOMES), len(FEATURE_NAMES))
    n_fitted: int

    @classmethod
    def default(cls) -> "ResponseModel":
        return cls(_DEFAULT_W.copy(), 0)

    def proba(self, X: np.ndarray) -> np.ndarray:
        """(..., F) features -> (..., 5) outcome probabilities in OUTCOMES order."""
        return _softmax(X @ self.W.T)

    def predict(self, b: Belief, action_type: str, channel: str, offer: OfferFeatures, touches: int) -> dict[str, float]:
        p = self.proba(features(b, action_type, channel, offer, touches))
        return {k: float(v) for k, v in zip(OUTCOMES, p)}

    def refit(self, X: np.ndarray, y: np.ndarray, l2: float = 1.0) -> "ResponseModel":
        """Ridge multinomial logistic regression by gradient descent, warm-started from the current weights."""
        y = np.asarray(y)
        if len(y) < MIN_REFIT:
            return self  # too few outcomes to trust: keep the current model
        if y.dtype.kind in "UO":
            y = np.array([OUTCOMES.index(v) for v in y])
        n = len(y)
        Y = np.eye(len(OUTCOMES))[y.astype(int)]
        reg = np.ones_like(self.W)
        reg[:, 0] = 0.0  # do not shrink the intercepts
        lr = 1.0 / (0.5 * (X**2).sum(1).mean() + l2 / n)  # ~1/Lipschitz of the mean softmax loss
        W = self.W.copy()
        for _ in range(REFIT_STEPS):
            grad = (self.__class__(W, 0).proba(X) - Y).T @ X / n + l2 * reg * W / n
            W -= lr * grad
        return ResponseModel(W, n)

    def to_json(self) -> dict:
        return {"W": self.W.tolist(), "n_fitted": self.n_fitted}

    @classmethod
    def from_json(cls, d: dict) -> "ResponseModel":
        return cls(np.asarray(d["W"], float), int(d["n_fitted"]))


def brier(predicted: dict[str, float], actual: str) -> float:
    if actual not in OUTCOMES:
        raise ValueError(f"unknown outcome {actual!r}")
    return float(sum((predicted.get(k, 0.0) - (k == actual)) ** 2 for k in OUTCOMES))
