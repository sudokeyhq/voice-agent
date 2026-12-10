"""A whole call, end to end, over a real WebSocket with the mock model."""

import json
import re

import pytest
from fastapi.testclient import TestClient

from app import config

config.LLM_PROVIDER = "mock"
config.DB_PATH = ":memory:"
config.SMS_ENABLED = False

from app import main  # noqa: E402
from app.memory import Memory  # noqa: E402
from app.session import call_token  # noqa: E402

CALLER = "+15551234567"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(main, "memory", Memory(":memory:"))

    async def no_wait(_seconds):
        return None

    # Do not really wait for speech to finish playing in tests.
    monkeypatch.setattr("app.session.speech_pause", no_wait)
    return TestClient(main.app)


def twiml(client, sid="CA1", caller=CALLER, query=""):
    response = client.post(f"/twiml{query}", data={"From": caller, "To": "+15550000000", "CallSid": sid})
    assert response.status_code == 200
    return response.text


def params_from(xml):
    return dict(re.findall(r'<Parameter name="([^"]+)" value="([^"]*)"/>', xml))


def play_call(client, lines, sid="CA1", caller=CALLER):
    """Dial in, say each line, return everything the opponent said plus raw messages."""
    params = params_from(twiml(client, sid, caller))
    replies, raw = [], []
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({
            "type": "setup", "callSid": sid, "from": caller, "to": "+15550000000",
            "customParameters": params,
        }))
        for line in lines:
            ws.send_text(json.dumps({"type": "prompt", "voicePrompt": line, "last": True}))
            said = ""
            while True:
                message = json.loads(ws.receive_text())
                raw.append(message)
                said += message["token"]
                if message["last"]:
                    break
            replies.append(said.strip())
            if "Done." in said or "finished" in said:
                # The round is over: collect the parting line and the hang-up.
                while True:
                    message = json.loads(ws.receive_text())
                    raw.append(message)
                    if message["type"] == "end":
                        return replies, raw
                    replies.append(message["token"])
    return replies, raw


def test_twiml_for_a_new_caller_is_the_merchant(client):
    xml = twiml(client)
    assert "<ConversationRelay" in xml and 'url="wss://testserver/ws"' in xml
    assert "brass compass" in xml and 'welcomeGreetingInterruptible="none"' in xml
    assert params_from(xml)["opponent"] == "merchant"
    assert params_from(xml)["token"] == call_token("CA1")


def test_connection_without_token_is_ended(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "CAx", "from": CALLER, "customParameters": {}}))
        assert json.loads(ws.receive_text()) == {"type": "end"}


def test_full_merchant_call_then_landlord_picks_up(client):
    replies, raw = play_call(client, [
        "Why is it so expensive?",
        "I can pay cash today.",
        "I've seen these online for less. 50.",
        "55",
        "60",
        "Okay, deal.",
    ])
    spoken = " ".join(replies)
    assert "stall rent" in spoken  # the hidden interest slipped out
    assert "Done." in spoken  # a deal was struck
    assert "Between us?" in spoken  # in-character epilogue
    assert raw[-1] == {"type": "end"}
    epilogue = [m for m in raw if m.get("interruptible") is False]
    assert len(epilogue) == 1

    history = main.memory.history(CALLER)
    assert history.rounds == 1 and history.beaten("merchant")
    # Calling back: the next opponent answers.
    xml = twiml(client, sid="CA2")
    assert params_from(xml)["opponent"] == "landlord" and "Hargrove" in xml


def test_hanging_up_mid_haggle_is_remembered(client):
    play_call(client, ["How about 40?"], sid="CA3", caller="+15557654321")
    history = main.memory.history("+15557654321")
    assert history.rounds == 1 and not history.beaten("merchant")
    xml = twiml(client, sid="CA4", caller="+15557654321")
    assert "You again!" in xml


def test_hanging_up_in_silence_is_not_a_round(client):
    play_call(client, [], sid="CA5", caller="+15550009999")
    assert main.memory.history("+15550009999").rounds == 0


def test_phone_numbers_are_not_stored(client):
    play_call(client, ["How about 40?"], sid="CA6")
    dump = json.dumps(main.memory.db.execute("SELECT * FROM rounds").fetchall())
    assert CALLER not in dump and CALLER[1:] not in dump


def test_turn_taking_settings_reach_the_twiml_only_when_set(client, monkeypatch):
    assert "eotThreshold" not in twiml(client)
    monkeypatch.setitem(config.RELAY_TUNING, "eotThreshold", "0.6")
    monkeypatch.setitem(config.RELAY_TUNING, "turnDetection", "true")
    xml = twiml(client)
    assert 'eotThreshold="0.6"' in xml and 'turnDetection="true"' in xml


def test_opponent_can_be_forced_for_testing(client):
    assert params_from(twiml(client, query="?opponent=landlord"))["opponent"] == "landlord"
