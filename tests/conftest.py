"""Runs before any test module imports the app.

Keeps a developer's own .env (ngrok host, Twilio keys, real model) out of the
tests, so they pass the same on every machine.
"""

import os

os.environ["HAGGLE_DOTENV"] = "0"
for name in (
    "PUBLIC_HOST", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_API_KEY",
    "TWILIO_API_SECRET", "TWILIO_TWIML_APP_SID", "WEB_ACCESS_CODE", "PUBLIC_PHONE_NUMBER",
    "VALIDATE_TWILIO_SIGNATURE", "SMS_ENABLED", "FORCE_OPPONENT",
):
    os.environ.pop(name, None)
os.environ["LLM_PROVIDER"] = "mock"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
