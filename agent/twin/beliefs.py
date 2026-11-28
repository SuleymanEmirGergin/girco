"""Per-lead twin beliefs: independent categorical distributions with a tempered Bayesian update.

The array helpers (`bayes`, `floor`, `silence`) accept leading batch dims (..., K) so the
Monte Carlo lookahead can update thousands of particles in one numpy pass.
"""
import numpy as np

from agent.contracts import Channel, Signal

ATTRS: dict[str, tuple[str, ...]] = {
    "motivation": ("investor", "network", "tr_entry", "learning", "other"),
    "obstacle": ("time_value", "budget", "travel", "team", "none"),
    "price_sens": ("low", "mid", "high"),
    "channel": ("voice", "whatsapp", "email"),
    "readiness": ("cold", "warm", "hot"),
    "team": ("solo", "small", "large"),
    "stand": ("no", "yes"),
}

Belief = dict[str, np.ndarray]

EPS = {"strong": 0.15, "weak": 0.45}
TEMPER = 0.7
FLOOR = 0.02
SILENCE_CHANNEL = 0.8
SILENCE_COOL = 0.1

# persona keys the sandbox may use for our attributes
PERSONA_ALIASES = {"team_size": "team", "booth": "stand", "barrier": "obstacle"}
# value spellings the sandbox or the extractor may use, mapped to ATTRS values
VALUE_ALIASES = {
    "investors": "investor", "investing": "investor", "investment": "investor",
    "networking": "network", "turkey_entry": "tr_entry", "turkey": "tr_entry", "market_entry": "tr_entry",
    "learn": "learning", "time": "time_value", "money": "budget", "nothing": "none",
}

# shortcut: hand-set mild regional priors (unnormalized weights), replace with fitted ones once outcomes exist
REGION_PRIORS: dict[str, dict[str, tuple[float, ...]]] = {
    "US": {"motivation": (1.3, 1.1, 0.9, 0.9, 0.8), "obstacle": (1.0, 0.9, 1.4, 0.9, 0.8)},
    "EU": {"motivation": (1.0, 1.2, 1.1, 0.9, 0.8), "obstacle": (1.1, 1.0, 1.0, 0.9, 1.0)},
    "other": {"motivation": (0.9, 1.0, 1.4, 0.9, 0.8), "obstacle": (1.0, 1.2, 0.9, 0.9, 1.0)},
}


def value_index(attr: str, value: str) -> int | None:
    """Index of value in ATTRS[attr] after alias mapping; None if the attribute or value is unknown."""
    values = ATTRS.get(attr)
    value = VALUE_ALIASES.get(value, value)
    return values.index(value) if values is not None and value in values else None


def h_bits(p: np.ndarray) -> np.ndarray:
    """Entropy in bits along the last axis; zero entries contribute 0 (no NaN)."""
    return -(p * np.log2(np.where(p > 0, p, 1.0))).sum(-1)


def uniform() -> Belief:
    return {a: np.full(len(v), 1.0 / len(v)) for a, v in ATTRS.items()}


def floor(p: np.ndarray) -> np.ndarray:
    """Normalize along the last axis with every entry >= FLOOR (floored entries stay pinned)."""
    p = p / p.sum(-1, keepdims=True)
    fixed = np.zeros(p.shape, bool)
    for _ in range(p.shape[-1]):
        fixed |= p < FLOOR
        free_mass = np.where(fixed, 0.0, p).sum(-1, keepdims=True)
        p = np.where(fixed, FLOOR, p * (1 - FLOOR * fixed.sum(-1, keepdims=True)) / free_mass)
        if not (p < FLOOR).any():
            break
    return p


def confusion(k: int, eps: float) -> np.ndarray:
    """M[true, observed]: correct with 1-eps, otherwise uniform over the other k-1 values."""
    m = np.full((k, k), eps / (k - 1))
    np.fill_diagonal(m, 1 - eps)
    return m


def bayes(p: np.ndarray, idx, eps: float) -> np.ndarray:
    """Tempered update of p (..., K) after observing value index idx (scalar or (...)) with noise eps."""
    k = p.shape[-1]
    hit = np.arange(k) == np.asarray(idx)[..., None]
    lik = np.where(hit, 1 - eps, eps / (k - 1))
    return floor(p * lik**TEMPER)


def silence(b: Belief, chan_idx) -> Belief:
    """No reply on channel chan_idx (scalar or per-row array): that channel and readiness both cool."""
    out = dict(b)
    ch = b["channel"]
    hit = np.arange(ch.shape[-1]) == np.asarray(chan_idx)[..., None]
    out["channel"] = floor(np.where(hit, ch * SILENCE_CHANNEL, ch))
    r = b["readiness"]  # (cold, warm, hot): each bucket hands 10% of its mass one step colder
    moved = r * SILENCE_COOL
    out["readiness"] = floor(np.stack(
        [r[..., 0] + moved[..., 1], r[..., 1] - moved[..., 1] + moved[..., 2], r[..., 2] - moved[..., 2]], -1
    ))
    return out


def update(b: Belief, s: Signal) -> Belief:
    out = dict(b)
    for a in s.attrs:
        idx = value_index(a.attr, a.value)
        if idx is None:
            continue  # unknown attribute or value: the extractor guessed, ignore it
        out[a.attr] = bayes(out[a.attr], idx, EPS[a.strength])
    return out


def silence_update(b: Belief, channel: Channel) -> Belief:
    return silence(b, ATTRS["channel"].index(channel))


def prior_for(persona: dict, region: str) -> Belief:
    b = uniform()
    for attr, weights in REGION_PRIORS.get(region, {}).items():
        b[attr] = floor(np.asarray(weights, float))
    for key, value in persona.items():
        attr = PERSONA_ALIASES.get(key, key)
        idx = value_index(attr, value) if isinstance(value, str) else None
        if idx is not None:
            b[attr] = bayes(b[attr], idx, EPS["strong"])
    return b


def entropy(b: Belief) -> float:
    """Total entropy in bits, summed over attributes."""
    return float(sum(h_bits(p) for p in b.values()))


def to_json(b: Belief) -> dict[str, list[float]]:
    return {a: [float(x) for x in p] for a, p in b.items()}


def from_json(d: dict) -> Belief:
    return {a: np.asarray(d[a], float) for a in ATTRS}
