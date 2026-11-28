"""Pure helpers for the post-call handoff (design 4.4)."""


def disposition(last_intent: str | None, will_follow_up: bool) -> str:
    if last_intent in ("no", "opt_out"):
        return "not_interested"
    return "follow_up_requested" if will_follow_up else "completed"


def handoff_channel(consents: dict) -> str | None:
    return next((c for c in ("whatsapp", "email") if consents.get(c) == "ok"), None)
