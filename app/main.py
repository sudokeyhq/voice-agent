"""The Haggle Line: web server.

    POST /twiml        Twilio asks what to do with an incoming call
    WS   /ws           Conversation Relay exchanges text with us here
    POST /call-ended   Twilio tells us the session is over
    GET  /             health check
"""

from __future__ import annotations

import json
import logging
from xml.sax.saxutils import quoteattr

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response

from . import config
from .memory import Memory, choose_opponent, greeting_for
from .opponents import OPPONENTS
from .session import CallSession, call_token

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
log = logging.getLogger("haggle")

app = FastAPI(title="The Haggle Line")
memory = Memory()

VOICES = {"merchant": config.VOICE_MERCHANT, "landlord": config.VOICE_LANDLORD}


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


@app.get("/")
async def health() -> JSONResponse:
    return JSONResponse({"ok": True, "service": "the-haggle-line", "llm": config.LLM_PROVIDER})


@app.post("/twiml")
async def twiml(request: Request) -> Response:
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not _signed_by_twilio(request, form):
        return Response(status_code=403)

    caller = form.get("From", "")
    call_sid = form.get("CallSid", "")
    history = memory.history(caller)
    # ?opponent=landlord on the webhook URL forces a character while testing.
    opponent = OPPONENTS.get(request.query_params.get("opponent", "")) or choose_opponent(history)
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
    voice = opponent.voice or VOICES.get(opponent.id, "")
    if voice:
        attrs["voice"] = voice
    attr_text = " ".join(f"{name}={quoteattr(value)}" for name, value in attrs.items())
    params = {"opponent": opponent.id, "greeting": greeting, "token": call_token(call_sid)}
    param_text = "".join(
        f"<Parameter name={quoteattr(k)} value={quoteattr(v)}/>" for k, v in params.items()
    )
    action = quoteattr(f"https://{_host(request)}/call-ended")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Connect action={action}>"
        f"<ConversationRelay {attr_text}>{param_text}</ConversationRelay>"
        "</Connect></Response>"
    )
    return Response(content=xml, media_type="text/xml")


@app.post("/call-ended")
async def call_ended(request: Request) -> Response:
    form = await request.form()
    log.info(
        "Session %s ended: %s %s",
        form.get("CallSid"), form.get("SessionStatus"), form.get("ErrorMessage") or "",
    )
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
