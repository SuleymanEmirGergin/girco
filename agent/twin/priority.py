"""Today's top leads with a one-line Turkish "why now", shrunk toward the mean when data is thin."""

REASONS = {"fit": "yatırımcı motivasyonu güçlü", "readiness": "hazırlık sıcak", "price": "fiyat hassasiyeti düşük"}


def top_leads(rows: list[dict], k: int = 3, K: float = 10.0) -> list[tuple[str, float, str]]:
    if not rows:
        return []
    avg = sum(r["p_yes"] for r in rows) / len(rows)
    scored = [
        (
            r["lead_id"],
            (r["p_yes"] * r["n_obs"] + K * avg) / (r["n_obs"] + K),
            REASONS[max(REASONS, key=lambda f: r.get(f, 0.0))],
        )
        for r in rows
    ]
    return sorted(scored, key=lambda t: t[1], reverse=True)[:k]
