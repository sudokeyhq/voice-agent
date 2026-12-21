"""Scorecard delivery by SMS.

With SMS_ENABLED=false (the default) the text is only logged, so the whole
app runs without Twilio credentials.
"""

from __future__ import annotations

import asyncio
import logging

from . import config

log = logging.getLogger("haggle.sms")


def can_text(number: str) -> bool:
    """Browser and SIP callers have no mobile number to text."""
    return bool(number) and number.startswith("+")


def _send(to: str, from_: str, body: str) -> str:
    from twilio.rest import Client

    client = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN)
    return client.messages.create(to=to, from_=from_, body=body).sid


def enabled() -> bool:
    return bool(config.SMS_ENABLED and config.TWILIO_ACCOUNT_SID and config.TWILIO_AUTH_TOKEN)


def will_text(number: str) -> bool:
    """Whether this caller's scorecard goes out by text (else it is spoken)."""
    return can_text(number) and enabled()


async def send_scorecard(to: str, from_: str, body: str) -> bool:
    """Returns True if the text was handed to Twilio."""
    if not can_text(to):
        log.info("No textable number; scorecard not sent:\n%s", body)
        return False
    if not enabled():
        log.info("SMS disabled; scorecard would be:\n%s", body)
        return False
    try:
        sid = await asyncio.to_thread(_send, to, from_, body)
        log.info("Scorecard sent: %s", sid)
        return True
    except Exception as exc:  # a failed text must never break the call
        log.warning("Scorecard SMS failed: %s", exc)
        return False
