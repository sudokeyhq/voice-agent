"""Settings, read once from the environment (.env is loaded if present)."""

from __future__ import annotations

import os

from dotenv import load_dotenv

# Tests set HAGGLE_DOTENV=0 so a developer's own .env never leaks into them.
if os.getenv("HAGGLE_DOTENV", "1") != "0":
    load_dotenv()


def _flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


# "anthropic" talks to Claude, "gemini" to Google Gemini. "mock" is a
# rule-based stand-in that needs no API key: use it to test the phone
# plumbing and for automated tests.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "anthropic").strip().lower()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
# Haiku is the fastest Claude model, which matters most on a phone call.
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
# "disabled" asks Claude to answer without a reasoning phase, for a faster
# first word. "default" leaves the model's own behaviour.
ANTHROPIC_THINKING = os.getenv("ANTHROPIC_THINKING", "disabled").strip().lower()
# Write the prompt cache while the greeting plays, so the first reply reads it.
PREWARM_CACHE = _flag("PREWARM_CACHE", True)
# Arize Phoenix (app/tracing.py): where to send call traces, e.g.
# http://localhost:6006/v1/traces. Empty turns tracing off.
PHOENIX_COLLECTOR_ENDPOINT = os.getenv("PHOENIX_COLLECTOR_ENDPOINT", "").strip()
PHOENIX_PROJECT = os.getenv("PHOENIX_PROJECT", "haggle-line").strip()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
# How long the model may reason before speaking: minimal, low, medium, high.
# Empty leaves the model's default. Lower means a faster first word.
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "").strip().lower()

# Public hostname Twilio reaches you on, without https://. If empty, the Host
# header of the incoming request is used, which is right behind ngrok.
PUBLIC_HOST = os.getenv("PUBLIC_HOST", "")
PORT = int(os.getenv("PORT", "8080"))

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
SMS_ENABLED = _flag("SMS_ENABLED", False)

# Browser calling (the page at /). All three come from scripts/twilio_setup.py.
TWILIO_API_KEY = os.getenv("TWILIO_API_KEY", "")
TWILIO_API_SECRET = os.getenv("TWILIO_API_SECRET", "")
TWILIO_TWIML_APP_SID = os.getenv("TWILIO_TWIML_APP_SID", "")
# If set, the page asks for this code before it will place a call.
WEB_ACCESS_CODE = os.getenv("WEB_ACCESS_CODE", "")
# Browser calls allowed per visitor address per hour.
WEB_CALLS_PER_HOUR = int(os.getenv("WEB_CALLS_PER_HOUR", "12"))
# Shown on the page so people can also dial in, e.g. +1 555 010 0199.
PUBLIC_PHONE_NUMBER = os.getenv("PUBLIC_PHONE_NUMBER", "")
# Reject webhooks that are not signed by Twilio. On by default whenever the
# auth token is known: without it anyone can fetch a call token from /twiml
# and open /ws pretending to be any caller.
VALIDATE_TWILIO_SIGNATURE = _flag("VALIDATE_TWILIO_SIGNATURE", bool(TWILIO_AUTH_TOKEN))

# Caller numbers are stored only as a keyed hash, and call tokens are signed
# with this. The server refuses to start with the default (see weak_secret_key).
DEFAULT_SECRET_KEY = "change-me"
SECRET_KEY = os.getenv("SECRET_KEY", DEFAULT_SECRET_KEY)


def weak_secret_key() -> bool:
    """True if SECRET_KEY is the default or too short to keep secret."""
    return SECRET_KEY == DEFAULT_SECRET_KEY or len(SECRET_KEY) < 16
DB_PATH = os.getenv("DB_PATH", "haggle.db")

# Cost guards: a call is ended after this long or this many caller turns.
MAX_CALL_SECONDS = int(os.getenv("MAX_CALL_SECONDS", "360"))
MAX_TURNS = int(os.getenv("MAX_TURNS", "40"))
# This long before the time limit, the character says time is nearly up and
# the browser page starts a countdown. 0 turns the warning off.
CALL_WARNING_SECONDS = int(os.getenv("CALL_WARNING_SECONDS", "60"))

# Voice. Leave a voice empty to use the provider's default.
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "ElevenLabs")
VOICE_MERCHANT = os.getenv("VOICE_MERCHANT", "")
VOICE_LANDLORD = os.getenv("VOICE_LANDLORD", "")
VOICE_MANAGER = os.getenv("VOICE_MANAGER", "")

# Turn-taking. Each is passed to <ConversationRelay> only when set, so the
# Twilio defaults apply otherwise. Tune these on real calls.
RELAY_TUNING = {
    attr: os.getenv(env, "").strip()
    for attr, env in {
        "transcriptionProvider": "TRANSCRIPTION_PROVIDER",  # Deepgram | Google
        # Which English the recogniser expects, e.g. en-US, en-GB, en-IN.
        "transcriptionLanguage": "TRANSCRIPTION_LANGUAGE",
        "speechModel": "SPEECH_MODEL",
        "turnDetection": "TURN_DETECTION",  # true | false
        "eotThreshold": "EOT_THRESHOLD",  # 0.5 to 0.9; lower replies sooner
        "turnMinSilence": "TURN_MIN_SILENCE",  # 100 to 2000 ms
        "speechTimeout": "SPEECH_TIMEOUT",  # auto, or 600 to 5000 ms
        "interruptSensitivity": "INTERRUPT_SENSITIVITY",  # high | medium | low
    }.items()
}

# The coach: after the character's parting line, a different, warmer voice
# reads the caller's score, one trick the character used on them and a tip.
# Conversation Relay gives one call two voices through a second <Language>:
# the coach's lines are tagged with COACH_LANGUAGE, which must differ from the
# call's own language (en-US unless TRANSCRIPTION_LANGUAGE says otherwise).
# COACH_VOICE empty: the coach speaks in the character's voice.
COACH_ENABLED = _flag("COACH_ENABLED", True)
COACH_NAME = os.getenv("COACH_NAME", "Nora").strip() or "Nora"
# Rachel, a calm, warm ElevenLabs voice (the one Twilio's docs use as an example).
COACH_VOICE = os.getenv("COACH_VOICE", "21m00Tcm4TlvDq8ikWAM").strip()
COACH_LANGUAGE = os.getenv("COACH_LANGUAGE", "en-AU").strip()

# Silence before the greeting, in whole seconds. Without it the first words
# are often lost while the call's audio is still connecting. 0 turns it off.
GREETING_PAUSE_SECONDS = max(0, int(os.getenv("GREETING_PAUSE_SECONDS", "1")))

# Force one opponent for every call while developing: merchant, landlord or manager.
FORCE_OPPONENT = os.getenv("FORCE_OPPONENT", "").strip().lower()


def coach_has_voice() -> bool:
    """Whether the coach gets a voice of their own (else they use the character's)."""
    session_language = RELAY_TUNING.get("transcriptionLanguage") or "en-US"
    return bool(
        COACH_ENABLED and COACH_VOICE and COACH_LANGUAGE
        and COACH_LANGUAGE.lower() != session_language.lower()
    )
