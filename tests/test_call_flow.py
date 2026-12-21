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
    assert params_from(xml)["token"] == call_token("CA1", CALLER)


def test_a_moment_of_silence_comes_before_the_greeting(client, monkeypatch):
    # Audio often starts a beat after the call connects; the pause saves the first words.
    assert twiml(client).startswith('<?xml version="1.0" encoding="UTF-8"?><Response><Pause length="1"/><Connect')
    monkeypatch.setattr(config, "GREETING_PAUSE_SECONDS", 0)
    assert "<Pause" not in twiml(client, sid="CA9")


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
    closing = [m for m in raw if m.get("interruptible") is False]
    assert len(closing) == 2  # the character's parting line, then the coach

    history = main.memory.history(CALLER)
    assert history.rounds == 1 and history.beaten("merchant")
    # Calling back: the next opponent answers.
    xml = twiml(client, sid="CA2")
    assert params_from(xml)["opponent"] == "landlord" and "Russo" in xml and 'voice="s2wvuS7SwITYg8dqsJdn"' in xml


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


def test_page_and_sdk_are_served(client):
    page = client.get("/")
    assert page.status_code == 200 and "The Haggle Line" in page.text
    assert page.headers["cache-control"] == "no-cache"  # never a stale live view
    script = re.search(r'<script src="([^"]+)"', page.text).group(1)
    assert client.get(script).status_code == 200
    assert client.get("/health").json()["ok"] is True


def test_token_is_refused_until_browser_calling_is_configured(client):
    state = client.get("/web-config").json()
    assert state["ready"] is False and "TWILIO_API_KEY" in state["missing"]
    assert client.post("/token", json={"visitor": "a" * 16}).status_code == 503


@pytest.fixture()
def web(client, monkeypatch):
    monkeypatch.setattr(config, "TWILIO_ACCOUNT_SID", "AC" + "0" * 32)
    monkeypatch.setattr(config, "TWILIO_API_KEY", "SK" + "0" * 32)
    monkeypatch.setattr(config, "TWILIO_API_SECRET", "secret")
    monkeypatch.setattr(config, "TWILIO_TWIML_APP_SID", "AP" + "0" * 32)
    main._token_log.clear()
    return client


def test_token_grants_one_identity_and_only_our_app(web):
    import base64

    response = web.post("/token", json={"visitor": "abc123abc123abcd"})
    assert response.status_code == 200
    payload = response.json()["token"].split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert claims["grants"]["identity"] == "web-abc123abc123abcd"
    assert claims["grants"]["voice"]["outgoing"]["application_sid"] == "AP" + "0" * 32
    assert claims["exp"] - claims.get("nbf", claims["exp"] - 600) <= 600


def test_token_rejects_bad_ids_wrong_codes_and_floods(web, monkeypatch):
    assert web.post("/token", json={"visitor": "../etc"}).status_code == 400
    monkeypatch.setattr(config, "WEB_ACCESS_CODE", "compass")
    assert web.post("/token", json={"visitor": "a" * 16, "code": "nope"}).status_code == 403
    assert web.post("/token", json={"visitor": "a" * 16, "code": "compass"}).status_code == 200
    monkeypatch.setattr(config, "WEB_CALLS_PER_HOUR", 2)
    web.post("/token", json={"visitor": "a" * 16, "code": "compass"})
    assert web.post("/token", json={"visitor": "a" * 16, "code": "compass"}).status_code == 429


def test_browser_caller_gets_scorecard_and_is_remembered(client):
    browser = "client:web-abc123abc123abcd"
    assert client.get("/scorecard?call=CAweb1").json() == {"ready": False, "text": None}
    play_call(client, ["I can pay cash. 60", "60", "70", "okay deal"], sid="CAweb1", caller=browser)
    card = client.get("/scorecard?call=CAweb1").json()
    assert card["ready"] and "Haggle Line: Silas" in card["text"]
    assert main.memory.history(browser).rounds == 1


# The mock model's merchant call from test_full_merchant_call_then_landlord_picks_up: ends in a deal.
DEAL = ["Why is it so expensive?", "I can pay cash today.", "I've seen these online for less. 50.",
        "55", "60", "Okay, deal."]


def closing_lines(raw):
    """The character's parting line and the coach's debrief, as sent."""
    return [m for m in raw if m.get("interruptible") is False]


def test_after_the_goodbye_the_coach_explains_the_score_in_her_own_voice(client):
    xml = twiml(client, sid="CAsay1", caller="+15550002222")
    assert '<Language code="en-AU" ttsProvider="ElevenLabs" voice="21m00Tcm4TlvDq8ikWAM"/>' in xml
    _, raw = play_call(client, DEAL, sid="CAsay1", caller="+15550002222")
    parting, coach = closing_lines(raw)
    assert "Between us?" in parting["token"] and "lang" not in parting  # the character's voice
    assert coach["lang"] == "en-AU"  # the coach's voice
    card = main.memory.scorecard_text("CAsay1")
    score = re.search(r"Score: (\d+)/100 \(([^)]+)\)", card)
    said = coach["token"]
    assert said.startswith("Hi, I'm Nora, your negotiation coach.")
    assert f"You scored {score[1]} out of 100: {score[2]}." in said
    assert "My tip for next time:" in said and said.endswith("Call back to face Mr. Russo the landlord.")
    assert raw[-1] == {"type": "end"}


def test_browser_callers_hear_the_coach_too(client):
    _, raw = play_call(client, DEAL, sid="CAsay2", caller="client:web-abc123abc123abce")
    assert "your negotiation coach" in closing_lines(raw)[1]["token"]


def test_without_a_coach_voice_the_debrief_uses_the_call_voice(client, monkeypatch):
    monkeypatch.setattr(config, "COACH_VOICE", "")
    assert "<Language" not in twiml(client, sid="CAsay3")
    _, raw = play_call(client, DEAL, sid="CAsay3", caller="+15550003333")
    assert "lang" not in closing_lines(raw)[1]


def test_the_coach_never_takes_the_calls_own_language(monkeypatch):
    monkeypatch.setitem(config.RELAY_TUNING, "transcriptionLanguage", "en-AU")
    assert not config.coach_has_voice()


def test_the_coach_can_be_switched_off(client, monkeypatch):
    monkeypatch.setattr(config, "COACH_ENABLED", False)
    _, raw = play_call(client, DEAL, sid="CAsay4", caller="+15550004444")
    assert len(closing_lines(raw)) == 1


def test_if_twilio_refuses_the_coach_voice_the_debrief_is_said_anyway():
    import asyncio
    from app.session import CallSession

    sent = []

    async def go():
        async def send(message):
            sent.append(message)

        call = CallSession(send, Memory(":memory:"), require_token=False)
        await call.handle({"type": "setup", "callSid": "CAerr", "from": CALLER, "customParameters": {}})
        call._coach_line = "Hi, I'm Nora."
        await call.handle({"type": "error", "description": "64106 TTS for en-AU is not configured"})
        await call.handle({"type": "error", "description": "again"})
        await call.close()

    asyncio.run(go())
    retried = [m for m in sent if m.get("token") == "Hi, I'm Nora."]
    assert len(retried) == 1 and "lang" not in retried[0]


def test_opponent_can_be_forced_for_testing(client):
    assert params_from(twiml(client, query="?opponent=landlord"))["opponent"] == "landlord"


def test_a_rambling_model_is_cut_at_a_sentence_end_but_tools_still_run():
    import asyncio

    from app import session as session_module
    from app.session import CallSession

    ran = []

    class Rambler:
        timing = {}

        async def respond(self, _text):
            for sentence in range(12):
                for word in f"Sentence number {sentence} goes on and on.".split():
                    yield word + " "
            ran.append("tool ran after the cut")

        def note_interruption(self, _heard):
            pass

    async def run():
        sent = []

        async def send(message):
            sent.append(message)

        call = CallSession(send, Memory(":memory:"), require_token=False)
        await call.handle({"type": "setup", "callSid": "CAr", "from": "+1555", "customParameters": {}})
        call.llm = Rambler()
        await call.handle({"type": "prompt", "voicePrompt": "hello", "last": True})
        await call._turn
        await call.close()
        return "".join(m["token"] for m in sent if m["type"] == "text")

    spoken = asyncio.run(run())
    assert len(spoken.split()) <= session_module.MAX_SPOKEN_WORDS + 8
    assert spoken.rstrip().endswith(".") and ran == ["tool ran after the cut"]


# ------------------------------------------------------------------ security
def test_token_for_one_caller_cannot_be_replayed_as_another(client):
    params = params_from(twiml(client, sid="CAspoof", caller=CALLER))
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({
            "type": "setup", "callSid": "CAspoof", "from": "+15559990000",
            "customParameters": params,
        }))
        assert json.loads(ws.receive_text()) == {"type": "end"}


@pytest.fixture()
def signed(client, monkeypatch):
    monkeypatch.setattr(config, "VALIDATE_TWILIO_SIGNATURE", True)
    monkeypatch.setattr(config, "TWILIO_AUTH_TOKEN", "test-auth-token")
    return client


def _signature(path, form):
    from twilio.request_validator import RequestValidator

    return RequestValidator("test-auth-token").compute_signature(f"https://testserver{path}", form)


def test_unsigned_webhooks_are_refused(signed):
    form = {"From": CALLER, "To": "+15550000000", "CallSid": "CAsig"}
    assert signed.post("/twiml", data=form).status_code == 403
    assert signed.post("/call-ended", data={"CallSid": "CAsig"}).status_code == 403
    forged = {"x-twilio-signature": "bm90IGEgc2lnbmF0dXJl"}
    assert signed.post("/twiml", data=form, headers=forged).status_code == 403


def test_signed_webhooks_are_accepted(signed):
    form = {"From": CALLER, "To": "+15550000000", "CallSid": "CAsig"}
    response = signed.post("/twiml", data=form, headers={"x-twilio-signature": _signature("/twiml", form)})
    assert response.status_code == 200 and "<ConversationRelay" in response.text
    ended = {"CallSid": "CAsig", "SessionStatus": "ended"}
    response = signed.post("/call-ended", data=ended, headers={"x-twilio-signature": _signature("/call-ended", ended)})
    assert response.status_code == 200


def test_server_will_not_start_with_the_default_secret_key(monkeypatch):
    monkeypatch.setattr(config, "SECRET_KEY", "change-me")
    monkeypatch.setattr(config, "LLM_PROVIDER", "anthropic")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        with TestClient(main.app):
            pass
    monkeypatch.setattr(config, "SECRET_KEY", "a-long-random-enough-secret")
    with TestClient(main.app) as started:
        assert started.get("/health").status_code == 200


# ------------------------------------------------------------- ending a call
@pytest.fixture()
def no_speech_wait(monkeypatch):
    async def no_wait(_seconds):
        return None

    monkeypatch.setattr("app.session.speech_pause", no_wait)


def test_interrupting_the_closing_line_still_ends_the_call(no_speech_wait):
    """Seen on a live call: the caller talked over the deal line and the line
    then sat open in silence, because the cut-off turn never started the wrap-up."""
    import asyncio

    from app.session import CallSession

    class ClosesThenTalks:
        timing = {}

        def __init__(self, negotiation):
            self.negotiation = negotiation

        async def respond(self, _text):
            self.negotiation.caller_offer(self.negotiation.standing)
            self.negotiation.answer_deal(True)  # deal
            yield "Done, it is yours "
            await asyncio.sleep(10)  # still talking when the caller cuts in
            yield "and a fine choice."

        def note_interruption(self, _heard):
            pass

    async def run():
        sent = []

        async def send(message):
            sent.append(message)

        call = CallSession(send, Memory(":memory:"), require_token=False)
        await call.handle({"type": "setup", "callSid": "CAi", "from": "+1555", "customParameters": {}})
        call.llm = ClosesThenTalks(call.negotiation)
        await call.handle({"type": "prompt", "voicePrompt": "okay, deal", "last": True})
        await asyncio.sleep(0.05)
        await call.handle({"type": "interrupt", "utteranceUntilInterrupt": "Done, it is"})
        # The caller keeps talking; that must not start another turn.
        await call.handle({"type": "prompt", "voicePrompt": "great thanks", "last": True})
        await asyncio.wait_for(call._ending, timeout=2)
        await call.close()
        return sent, call

    sent, call = asyncio.run(run())
    assert sent[-1] == {"type": "end"}
    assert any(m.get("interruptible") is False for m in sent)  # the parting line
    assert call.turns == 1 and call.scorecard is not None and call.scorecard.deal


def test_time_limit_ends_a_call_even_after_the_round_closed(monkeypatch, no_speech_wait):
    import asyncio

    from app.session import CallSession

    monkeypatch.setattr(config, "MAX_CALL_SECONDS", 0.05)

    async def run():
        sent = []

        async def send(message):
            sent.append(message)

        call = CallSession(send, Memory(":memory:"), require_token=False)
        await call.handle({"type": "setup", "callSid": "CAt", "from": "+1555", "customParameters": {}})
        call.negotiation.caller_offer(call.negotiation.standing)
        call.negotiation.answer_deal(True)  # closed, no wrap-up yet
        await asyncio.sleep(0.1)
        await asyncio.wait_for(call._ending, timeout=2)
        await call.close()
        return sent

    assert asyncio.run(run())[-1] == {"type": "end"}


def test_a_minute_before_the_limit_the_character_and_page_are_warned(monkeypatch, no_speech_wait):
    import asyncio

    from app.session import CallSession

    monkeypatch.setattr(config, "MAX_CALL_SECONDS", 3)
    monkeypatch.setattr(config, "CALL_WARNING_SECONDS", 2.9)

    class Hub:
        def __init__(self):
            self.states, self.moments = [], []

        def publish(self, call_sid, state, moments=(), ended=False):
            self.states.append(state)
            self.moments.extend(moments)

    hub = Hub()

    async def run():
        async def send(message):
            pass

        call = CallSession(send, Memory(":memory:"), require_token=False, live_hub=hub)
        await call.handle({"type": "setup", "callSid": "CAw", "from": "+1555", "customParameters": {}})
        assert "TIME IS NEARLY UP" not in call.negotiation.state_line()
        assert hub.states[-1]["seconds_left"] is None  # no countdown before the warning
        await asyncio.sleep(0.3)
        warned = call.negotiation.state_line()
        await call.close()
        return warned

    warned = asyncio.run(run())
    assert "TIME IS NEARLY UP" in warned and "final number" in warned
    counting = [s["seconds_left"] for s in hub.states if s["seconds_left"] is not None]
    assert counting and 1 <= counting[0] <= 3
    assert any("About a minute left" in m["text"] for m in hub.moments)
    assert hub.states[-1]["seconds_left"] is None  # the round is over: countdown gone


def test_third_caller_level_is_the_hiring_manager(client):
    from app.engine import Negotiation
    from app.opponents import LANDLORD, MERCHANT

    for sid, opponent in (("CAm1", MERCHANT), ("CAm2", LANDLORD)):
        won = Negotiation(opponent)
        won.caller_offer(opponent.open_price)
        won.answer_deal(True)
        main.memory.record(CALLER, sid, won.scorecard(), won.events)
    xml = twiml(client, sid="CAm3")
    assert params_from(xml)["opponent"] == "manager"
    assert "Anika from Brightloop" in xml and 'voice="vClXJXA8GI2rtwhNsOja"' in xml
    replies, _ = play_call(client, ["I can start in two weeks. 118000", "118000", "115000", "ok deal"], sid="CAm3")
    assert main.memory.history(CALLER).rounds == 3


# ------------------------------------------------------------ choosing a scenario
def test_scenarios_are_grouped_with_this_browsers_record(client):
    visitor = "abc123abc123abce"
    data = client.get("/scenarios").json()
    assert [c["id"] for c in data["categories"]] == ["purchase", "rent", "salary"]
    ids = [[p["id"] for p in c["personas"]] for c in data["categories"]]
    assert ids == [
        ["merchant", "car_dealer", "bike_seller"],
        ["landlord", "property_manager", "room_host"],
        ["manager", "startup_founder", "hr_director"],
    ]
    personas = [p for c in data["categories"] for p in c["personas"]]
    assert data["suggested"] == "merchant" and all(p["pitch"] for p in personas)
    play_call(client, ["I can pay cash. 60", "60", "70", "okay deal", "yes"], sid="CAsc1", caller=f"client:web-{visitor}")
    data = client.get(f"/scenarios?visitor={visitor}").json()
    silas = data["categories"][0]["personas"][0]
    assert silas["attempts"] == 1 and silas["best"] is not None
    if silas["beaten"]:
        assert data["suggested"] == "landlord"
    # A malformed visitor id is ignored, not looked up.
    assert client.get("/scenarios?visitor=../x").json()["suggested"] == "merchant"


def test_a_new_persona_answers_in_its_own_voice(client):
    form = {"From": "client:web-abc123abc123abcd", "To": "", "CallSid": "CAray", "opponent": "car_dealer"}
    xml = client.post("/twiml", data=form).text
    assert params_from(xml)["opponent"] == "car_dealer"
    assert "Ray's Autos" in xml and 'voice="1SM7GgM6IMuvQlz2BwM3"' in xml
    assert "Civic" in xml  # its own speech-recognition hints


def test_a_browser_call_gets_the_scenario_picked_on_the_page(client):
    form = {"From": "client:web-abc123abc123abcd", "To": "", "CallSid": "CApick", "opponent": "manager"}
    xml = client.post("/twiml", data=form).text
    assert params_from(xml)["opponent"] == "manager" and "Anika" in xml
    # An unknown name falls back to the ladder.
    form.update(CallSid="CApick2", opponent="dragon")
    assert params_from(client.post("/twiml", data=form).text)["opponent"] == "merchant"
