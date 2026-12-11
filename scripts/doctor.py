"""Check your setup and say exactly what is missing.

    python -m scripts.doctor            # checks .env only; contacts nobody
    python -m scripts.doctor --online   # also asks Twilio about your account

Values are never printed, only whether each one is set.
"""

from __future__ import annotations

import sys
from pathlib import Path

from dotenv import find_dotenv

from app import config

OK, BAD, NOTE = "  ok      ", "  MISSING ", "  note    "


def check(label: str, present: bool, fix: str = "") -> bool:
    print(f"{OK if present else BAD}{label}" + ("" if present or not fix else f"\n            -> {fix}"))
    return bool(present)


def main() -> int:
    problems = 0
    env_path = find_dotenv(usecwd=True)
    print("\nSettings file")
    if not check(".env file found" + (f" ({env_path})" if env_path else ""), bool(env_path),
                 "Run: cp .env.example .env   (in the project folder), then fill it in."):
        problems += 1
    elif Path(env_path).resolve().parent != Path(__file__).resolve().parent.parent:
        print(f"{NOTE}That .env is not in the project folder. Check you are editing the right one.")

    print("\nThe character (needed for any conversation)")
    if config.LLM_PROVIDER == "anthropic":
        problems += not check("ANTHROPIC_API_KEY", config.ANTHROPIC_API_KEY, "Paste your Claude API key after ANTHROPIC_API_KEY= in .env.")
    elif config.LLM_PROVIDER == "gemini":
        problems += not check("GOOGLE_API_KEY", config.GOOGLE_API_KEY, "Paste your Gemini key after GOOGLE_API_KEY= in .env.")
    else:
        print(f"{NOTE}LLM_PROVIDER={config.LLM_PROVIDER}: the rule-based stand-in, no key needed.")

    print("\nTwilio account (needed for the setup script and scorecard texts)")
    account = check("TWILIO_ACCOUNT_SID", config.TWILIO_ACCOUNT_SID,
                    "Twilio Console home page > Account Info > Account SID (starts with AC).")
    if config.TWILIO_ACCOUNT_SID and not config.TWILIO_ACCOUNT_SID.startswith("AC"):
        print(f"{NOTE}TWILIO_ACCOUNT_SID should start with AC. An SK... value is an API key, not the account.")
        account = False
    token = check("TWILIO_AUTH_TOKEN", config.TWILIO_AUTH_TOKEN,
                  "Twilio Console home page > Account Info > Auth Token.")
    problems += (not account) + (not token)

    print("\nBrowser calling (the page at /)")
    web = [
        check("TWILIO_TWIML_APP_SID", config.TWILIO_TWIML_APP_SID),
        check("TWILIO_API_KEY", config.TWILIO_API_KEY),
        check("TWILIO_API_SECRET", config.TWILIO_API_SECRET),
    ]
    if not all(web):
        problems += 1
        if account and token:
            print("            -> Run: python -m scripts.twilio_setup YOUR-NGROK-HOST")
            print("               then paste the lines it prints into .env.")
        else:
            print("            -> Fill in the Twilio account lines above first, then run")
            print("               python -m scripts.twilio_setup YOUR-NGROK-HOST")

    print("\nSafety")
    problems += not check(
        "SECRET_KEY is long and not the default",
        not config.weak_secret_key(),
        'The server will not start without one. Make one with: python -c "import secrets; print(secrets.token_urlsafe(32))"',
    )
    problems += not check(
        "Twilio signature checks are on",
        config.VALIDATE_TWILIO_SIGNATURE and bool(config.TWILIO_AUTH_TOKEN),
        "Set TWILIO_AUTH_TOKEN and remove VALIDATE_TWILIO_SIGNATURE=false from .env.",
    )

    if "--online" in sys.argv and account and token:
        print("\nAsking Twilio")
        try:
            from twilio.rest import Client

            client = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN)
            info = client.api.accounts(config.TWILIO_ACCOUNT_SID).fetch()
            check(f"Credentials accepted (account status: {info.status})", True)
            if str(info.type).lower() == "trial":
                problems += 1
                print(f"{BAD}Account is a free trial. Conversation Relay needs an upgraded account:")
                print("            -> Console > Billing > Add funds > Redeem promo code.")
            else:
                check(f"Account type: {info.type}", True)
            numbers = client.incoming_phone_numbers.list(limit=5)
            if check("A phone number is on the account", bool(numbers),
                     "Console > Phone Numbers > Buy a number (with Voice)."):
                for number in numbers:
                    print(f"            {number.phone_number} -> {number.voice_url or '(no voice address set)'}")
            else:
                problems += 1
        except Exception as exc:
            problems += 1
            print(f"{BAD}Twilio refused or could not be reached: {exc}")

    print("\n" + ("Everything needed is set. If you changed .env, restart the server."
                   if not problems else
                   "Fix the MISSING items above, restart the server (python -m app.main), then reload the page."))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
