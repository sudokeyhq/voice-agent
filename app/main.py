"""The Haggle Line: web server.

    POST /twiml        Twilio asks what to do with a call (phone or browser)
    WS   /ws           Conversation Relay exchanges text with us here
    POST /call-ended   Twilio tells us the session is over
    GET  /             the browser calling page
    POST /token        short-lived permission for the page to place one call
    GET  /scorecard    the scorecard for a finished call
    GET  /health       health check
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from xml.sax.saxutils import quoteattr

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import config, live, tracing
from .memory import Memory, choose_opponent, greeting_for
from .opponents import ALL_PERSONAS, CATEGORIES, LADDER, OPPONENTS
from .session import CallSession, call_token

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("haggle")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Refuse to serve real calls with settings that let strangers forge them."""
    if config.weak_secret_key() and config.LLM_PROVIDER != "mock":
        raise RuntimeError(
            "SECRET_KEY in .env is the default or shorter than 16 characters. Anyone "
            "could forge call tokens with it. Set it to a long random value, e.g. the "
            "output of: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
        )
    if not config.VALIDATE_TWILIO_SIGNATURE:
        log.warning(
            "VALIDATE_TWILIO_SIGNATURE is off: anyone who finds this server can start "
            "calls and pose as any caller. Set TWILIO_AUTH_TOKEN and remove "
            "VALIDATE_TWILIO_SIGNATURE=false from .env before sharing the address."
        )
    elif not config.TWILIO_AUTH_TOKEN:
        log.warning("VALIDATE_TWILIO_SIGNATURE is on but TWILIO_AUTH_TOKEN is empty: every call will be refused.")
    tracing.setup()
    yield
    tracing.shutdown()


# FastAPI traces every request itself once tracing is on: health checks every
# 10 seconds would bury the calls. Calls are traced by app/tracing.py instead.
app = FastAPI(title="The Haggle Line", lifespan=lifespan, telemetry={"tracing": False})
memory = Memory()

VOICES = {
    "merchant": config.VOICE_MERCHANT,
    "landlord": config.VOICE_LANDLORD,
    "manager": config.VOICE_MANAGER,
}


def _host(request: Request) -> str:
    return config.PUBLIC_HOST or request.headers.get("host", f"localhost:{config.PORT}")


def _signed_by_twilio(request: Request, form: dict[str, str]) -> bool:
    if not config.VALIDATE_TWILIO_SIGNATURE:
        return True
    from twilio.request_validator import RequestValidator

    url = f"https://{_host(request)}{request.url.path}"
    if request.url.query:
        url += f"?{request.url.query}"
    signature = request.headers.get("x-twilio-signature", "")
    return RequestValidator(config.TWILIO_AUTH_TOKEN).validate(url, form, signature)


@app.get("/health")
async def health() -> JSONResponse:
    return JSONResponse({"ok": True, "service": "the-haggle-line", "llm": config.LLM_PROVIDER})


# ------------------------------------------------------------ browser calling
STATIC = Path(__file__).resolve().parent.parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
_VISITOR_ID = re.compile(r"^[a-z0-9]{12,40}$")
_CALL_SID = re.compile(r"^CA[0-9A-Za-z]{1,40}$")
_token_log: dict[str, deque] = defaultdict(deque)


WEB_SETTINGS = ("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY", "TWILIO_API_SECRET", "TWILIO_TWIML_APP_SID")


def _missing_web_settings() -> list[str]:
    """Names (never values) of the settings browser calling still needs."""
    return [name for name in WEB_SETTINGS if not getattr(config, name)]


def _web_calling_ready() -> bool:
    return not _missing_web_settings()


def _allow_another_call(address: str) -> bool:
    """A simple per-address hourly limit, so a public page cannot drain credits."""
    now = time.time()
    recent = _token_log[address]
    while recent and now - recent[0] > 3600:
        recent.popleft()
    if len(recent) >= config.WEB_CALLS_PER_HOUR:
        return False
    recent.append(now)
    return True


@app.get("/")
async def page() -> FileResponse:
    # Always revalidate: a tab holding an older copy of the page renders the
    # live view wrongly once the server's data changes shape.
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/web-config")
async def web_config() -> JSONResponse:
    return JSONResponse({
        "ready": _web_calling_ready(),
        "missing": _missing_web_settings(),
        "needsCode": bool(config.WEB_ACCESS_CODE),
        "phone": config.PUBLIC_PHONE_NUMBER,
    })


@app.post("/token")
async def token(request: Request) -> JSONResponse:
    """Let the page place one browser call. The token expires in ten minutes."""
    if not _web_calling_ready():
        return JSONResponse({"error": "Browser calling is not set up on this server."}, status_code=503)
    body = await request.json()
    visitor = str(body.get("visitor", ""))
    if not _VISITOR_ID.match(visitor):
        return JSONResponse({"error": "Bad visitor id."}, status_code=400)
    if config.WEB_ACCESS_CODE and body.get("code", "") != config.WEB_ACCESS_CODE:
        return JSONResponse({"error": "That access code is not right."}, status_code=403)
    address = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()
    if not _allow_another_call(address):
        return JSONResponse({"error": "Too many calls from here. Try again in an hour."}, status_code=429)

    from twilio.jwt.access_token import AccessToken
    from twilio.jwt.access_token.grants import VoiceGrant

    grant = AccessToken(
        config.TWILIO_ACCOUNT_SID, config.TWILIO_API_KEY, config.TWILIO_API_SECRET,
        identity=f"web-{visitor}", ttl=600,
    )
    grant.add_grant(VoiceGrant(outgoing_application_sid=config.TWILIO_TWIML_APP_SID))
    return JSONResponse({"token": grant.to_jwt()})


@app.get("/scenarios")
async def scenarios(visitor: str = "") -> JSONResponse:
    """The people the page can call, grouped by scenario, with this browser's record."""
    known = bool(_VISITOR_ID.match(visitor))
    history = memory.history(f"client:web-{visitor}") if known else None
    suggested = choose_opponent(history).id if history else LADDER[0].id

    def card(o):
        return {
            "id": o.id,
            "name": o.name,
            "title": o.title,
            "pitch": o.pitch,
            "lesson": o.lesson,
            "attempts": history.attempts.get(o.id, 0) if history else 0,
            "best": history.best.get(o.id) if history else None,
            "beaten": history.beaten(o.id) if history else False,
        }

    return JSONResponse({
        "suggested": suggested,
        "categories": [
            {
                "id": cid,
                "title": title,
                "blurb": blurb,
                "personas": [card(o) for o in ALL_PERSONAS if o.category == cid],
            }
            for cid, title, blurb in CATEGORIES
        ],
    })


@app.get("/scorecard")
async def scorecard(call: str = "") -> JSONResponse:
    """The call's id is long and random, and only the caller's page knows it."""
    text = memory.scorecard_text(call) if call.startswith("CA") else None
    return JSONResponse({"ready": text is not None, "text": text})


@app.get("/live")
async def live_view(request: Request, call: str = "") -> Response:
    """The negotiation as it happens, as Server-Sent Events.

    Like /scorecard, it relies on the call's id being long, random and known
    only to the caller's page. It never shows the opponent's limit until the
    round is over.
    """
    if not _CALL_SID.match(call):
        return JSONResponse({"error": "Unknown call."}, status_code=404)
    updates = live.hub.subscribe(call)
    if updates is None:
        return JSONResponse({"error": "Too many live views right now."}, status_code=503)

    async def stream():
        yield "retry: 2000\n\n"
        async for message in updates:
            if await request.is_disconnected():
                break
            yield ": ping\n\n" if message is None else f"data: {json.dumps(message)}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/twiml")
async def twiml(request: Request) -> Response:
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not _signed_by_twilio(request, form):
        return Response(status_code=403)

    caller = form.get("From", "")
    call_sid = form.get("CallSid", "")
    # The pause below is ours, not Twilio's: leave it out of the connect time.
    tracing.mark_twiml(call_sid, delay=config.GREETING_PAUSE_SECONDS)
    history = memory.history(caller)
    # ?opponent=landlord on the webhook URL forces a character while testing.
    # A browser call names the scenario the caller picked on the page (sent as
    # a call parameter, so it arrives in Twilio's signed form). Phone callers
    # cannot choose and get the next character on the ladder.
    opponent = (
        OPPONENTS.get(request.query_params.get("opponent", ""))
        or OPPONENTS.get(form.get("opponent", ""))
        or choose_opponent(history)
    )
    greeting = greeting_for(opponent, history)

    attrs = {
        "url": f"wss://{_host(request)}/ws",
        "welcomeGreeting": greeting,
        # Let the opening price land before the caller can talk over it.
        "welcomeGreetingInterruptible": "none",
        "ttsProvider": config.TTS_PROVIDER,
        "hints": opponent.hints,
    }
    attrs.update({name: value for name, value in config.RELAY_TUNING.items() if value})
    voice = VOICES.get(opponent.id, "") or opponent.voice  # .env wins over the default
    if voice:
        attrs["voice"] = voice
    attr_text = " ".join(f"{name}={quoteattr(value)}" for name, value in attrs.items())
    params = {"opponent": opponent.id, "greeting": greeting, "token": call_token(call_sid, caller)}
    param_text = "".join(
        f"<Parameter name={quoteattr(k)} value={quoteattr(v)}/>" for k, v in params.items()
    )
    if config.coach_has_voice():
        # The coach's voice, under a language code of its own: the session keeps
        # speaking in the character's voice, and lines tagged with this code
        # (session._wrap_up) are said in the coach's.
        param_text += (
            f"<Language code={quoteattr(config.COACH_LANGUAGE)} "
            f"ttsProvider={quoteattr(config.TTS_PROVIDER)} voice={quoteattr(config.COACH_VOICE)}/>"
        )
    action = quoteattr(f"https://{_host(request)}/call-ended")
    # A moment of silence first, so the caller hears the greeting from its
    # first word: audio often starts flowing a beat after the call connects.
    pause = (
        f'<Pause length="{config.GREETING_PAUSE_SECONDS}"/>' if config.GREETING_PAUSE_SECONDS else ""
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response>{pause}<Connect action={action}>"
        f"<ConversationRelay {attr_text}>{param_text}</ConversationRelay>"
        "</Connect></Response>"
    )
    return Response(content=xml, media_type="text/xml")


@app.post("/call-ended")
async def call_ended(request: Request) -> Response:
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not _signed_by_twilio(request, form):
        return Response(status_code=403)
    log.info(
        "Session %s ended: %s %s",
        form.get("CallSid"), form.get("SessionStatus"), form.get("ErrorMessage") or "",
    )
    # Twilio's own view of how the call ended: shows relay errors we never see.
    with tracing.tracer.start_as_current_span("relay_ended", attributes=tracing.clean({
        tracing.KIND: "CHAIN", tracing.SESSION: form.get("CallSid"),
        "haggle.relay_status": form.get("SessionStatus"),
        "haggle.relay_error": form.get("ErrorMessage") or None,
        "haggle.relay_seconds": form.get("SessionDuration") or None,
    })):
        pass
    return Response(
        content='<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>',
        media_type="text/xml",
    )


@app.websocket("/ws")
async def relay(websocket: WebSocket) -> None:
    await websocket.accept()

    async def send(message: dict) -> None:
        await websocket.send_text(json.dumps(message))

    session = CallSession(send, memory)
    try:
        while True:
            await session.handle(json.loads(await websocket.receive_text()))
    except WebSocketDisconnect:
        pass
    finally:
        await session.close()


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=config.PORT)
