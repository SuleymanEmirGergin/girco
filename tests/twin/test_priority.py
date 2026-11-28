from agent.twin.priority import top_leads


def row(lead_id, p_yes, n_obs, fit=0.1, readiness=0.1, price=0.1):
    return {"lead_id": lead_id, "p_yes": p_yes, "n_obs": n_obs, "fit": fit, "readiness": readiness, "price": price}


def test_top_leads_shrinks_low_data_leads():
    rows = [row("lucky", 0.99, 1), row("solid", 0.8, 30)] + [row(f"f{i}", 0.1, 5) for i in range(20)]
    top = top_leads(rows, k=3)
    ids = [t[0] for t in top]
    assert len(top) == 3
    assert ids.index("solid") < ids.index("lucky")
    assert top[0][1] >= top[1][1] >= top[2][1]


def test_top_leads_reason_names_strongest_factor():
    rows = [row("a", 0.9, 20, fit=0.5), row("b", 0.8, 20, readiness=0.6), row("c", 0.7, 20, price=0.7)]
    reasons = {lead: reason for lead, _, reason in top_leads(rows)}
    assert reasons == {"a": "yatırımcı motivasyonu güçlü", "b": "hazırlık sıcak", "c": "fiyat hassasiyeti düşük"}


def test_top_leads_empty():
    assert top_leads([]) == []
