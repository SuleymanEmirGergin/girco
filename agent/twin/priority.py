"""Today's top leads with a one-line Turkish "why now", shrunk toward the mean when data is thin."""

REASONS = {"fit": "motivasyonu teklifle örtüşüyor", "readiness": "hazırlık sıcak", "price": "fiyat hassasiyeti düşük"}
NEUTRAL = "henüz belirgin sinyal yok"
MIN_LIFT = 0.25  # for the 3-state factors this is P(state) >= 0.5, so "sıcak" implies argmax == hot
MIN_P_YES = 0.15  # shortcut: ~2x the default model's uniform-belief p(yes) (~0.07); revisit after a refit


def _reason(r: dict) -> str:
    best = max(REASONS, key=lambda f: r.get(f, 0.0))
    return REASONS[best] if r["p_yes"] >= MIN_P_YES and r.get(best, 0.0) >= MIN_LIFT else NEUTRAL


def top_leads(rows: list[dict], k: int = 3, K: float = 10.0) -> list[tuple[str, float, str]]:
    if not rows:
        return []
    avg = sum(r["p_yes"] for r in rows) / len(rows)
    scored = [
        (
            r["lead_id"],
            (r["p_yes"] * r["n_obs"] + K * avg) / (r["n_obs"] + K),
            _reason(r),
        )
        for r in rows
    ]
    return sorted(scored, key=lambda t: t[1], reverse=True)[:k]
