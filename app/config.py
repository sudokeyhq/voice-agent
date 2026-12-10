"""Settings, read once from the environment (.env is loaded if present)."""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()


def _flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


# "gemini" talks to Google Gemini. "mock" is a rule-based stand-in that needs
# no API key: use it to test the phone plumbing and for automated tests.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Public hostname Twilio reaches you on, without https://. If empty, the Host
# header of the incoming request is used, which is right behind ngrok.
PUBLIC_HOST = os.getenv("PUBLIC_HOST", "")
PORT = int(os.getenv("PORT", "8080"))

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
SMS_ENABLED = _flag("SMS_ENABLED", False)
# Reject webhooks that are not signed by Twilio. Needs TWILIO_AUTH_TOKEN.
VALIDATE_TWILIO_SIGNATURE = _flag("VALIDATE_TWILIO_SIGNATURE", False)

# Caller numbers are stored only as a keyed hash. Change this in production.
SECRET_KEY = os.getenv("SECRET_KEY", "change-me")
DB_PATH = os.getenv("DB_PATH", "haggle.db")

# Cost guards: a call is ended after this long or this many caller turns.
MAX_CALL_SECONDS = int(os.getenv("MAX_CALL_SECONDS", "360"))
MAX_TURNS = int(os.getenv("MAX_TURNS", "40"))

# Voice. Leave a voice empty to use the provider's default.
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "ElevenLabs")
VOICE_MERCHANT = os.getenv("VOICE_MERCHANT", "")
VOICE_LANDLORD = os.getenv("VOICE_LANDLORD", "")

# Force one opponent for every call while developing: "merchant" or "landlord".
FORCE_OPPONENT = os.getenv("FORCE_OPPONENT", "").strip().lower()
