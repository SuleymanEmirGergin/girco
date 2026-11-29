import pytest

from agent.handoff import disposition, handoff_channel, voice_due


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


@pytest.mark.parametrize("consents,touches,want", [
    ({"voice": "ok"}, 1, True), ({"voice": "ok"}, 3, True),  # max_touches 5: 3 + call + handoff fits
    ({"voice": "opted_out"}, 1, False), ({"whatsapp": "ok"}, 1, False), ({"voice": "unknown"}, 1, False),
    ({"voice": "ok"}, 4, False),  # touches == max_touches - 1: no room for the handoff
])
def test_voice_due(consents, touches, want):
    assert voice_due(consents, touches, 5) is want
