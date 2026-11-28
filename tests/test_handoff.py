import pytest

from agent.handoff import disposition, handoff_channel


@pytest.mark.parametrize("intent,will,want", [
    ("no", True, "not_interested"), ("opt_out", False, "not_interested"),
    ("maybe", True, "follow_up_requested"), (None, True, "follow_up_requested"),
    ("yes", False, "completed"), (None, False, "completed"), ("question", False, "completed"),
])
def test_disposition(intent, will, want):
    assert disposition(intent, will) == want


@pytest.mark.parametrize("consents,want", [
    ({"whatsapp": "ok", "email": "ok"}, "whatsapp"),
    ({"whatsapp": "opted_out", "email": "ok"}, "email"),
    ({"email": "ok", "voice": "ok"}, "email"),
    ({"whatsapp": "opted_out", "email": "opted_out"}, None),
    ({"voice": "ok"}, None),
    ({}, None),
])
def test_handoff_channel(consents, want):
    assert handoff_channel(consents) == want
