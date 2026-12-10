"""Point your Twilio account at this server.

    python -m scripts.twilio_setup YOUR-PUBLIC-HOST

YOUR-PUBLIC-HOST is the address Twilio can reach, for example
abc123.ngrok-free.app (a leading https:// is fine). Run it again whenever that hostname changes.

It needs TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN in .env, and does three
things:

1. Sets "A call comes in" on your Twilio phone number to https://HOST/twiml.
2. Creates (or updates) a TwiML App with the same address, for browser calls.
3. Creates an API key for browser calls, the first time only.

It prints the lines to add to .env. Nothing is written for you.
"""

from __future__ import annotations

import sys

from twilio.rest import Client

from app import config

APP_NAME = "The Haggle Line (browser calls)"
KEY_NAME = "The Haggle Line"


def clean_host(value: str) -> str:
    """Accept 'host', 'https://host' or 'https://host/': return just the host."""
    host = value.strip()
    for prefix in ("https://", "http://", "wss://"):
        if host.lower().startswith(prefix):
            host = host[len(prefix):]
    host = host.split("/")[0]
    return host if "." in host and " " not in host else ""


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    host = clean_host(sys.argv[1])
    if not host:
        print(f"That does not look like a hostname: {sys.argv[1]!r}\n"
              "Give the address ngrok shows, for example abc123.ngrok-free.app")
        return 2
    if not (config.TWILIO_ACCOUNT_SID and config.TWILIO_AUTH_TOKEN):
        print("Set TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN in .env first.")
        return 1
    client = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN)
    voice_url = f"https://{host}/twiml"
    env_lines: list[str] = [f"PUBLIC_HOST={host}"]

    # 1. Phone number
    numbers = client.incoming_phone_numbers.list(limit=20)
    if not numbers:
        print("No phone number on this account yet. Buy one with Voice in the "
              "Twilio Console (Phone Numbers > Buy a number), then run this again.")
    else:
        if len(numbers) > 1:
            print("Several numbers found; using the first. Others are left untouched:")
            for number in numbers:
                print(f"  {number.phone_number}  {number.friendly_name}")
        number = numbers[0]
        number.update(voice_url=voice_url, voice_method="POST")
        print(f"Phone number {number.phone_number} now sends calls to {voice_url}")
        env_lines.append(f"PUBLIC_PHONE_NUMBER={number.phone_number}")

    # 2. TwiML App for browser calls
    apps = [a for a in client.applications.list(limit=50) if a.friendly_name == APP_NAME]
    if apps:
        app = apps[0].update(voice_url=voice_url, voice_method="POST")
        print(f"Updated TwiML App {app.sid}")
    else:
        app = client.applications.create(
            friendly_name=APP_NAME, voice_url=voice_url, voice_method="POST"
        )
        print(f"Created TwiML App {app.sid}")
    env_lines.append(f"TWILIO_TWIML_APP_SID={app.sid}")

    # 3. API key (its secret is shown only once, so never recreate needlessly)
    if config.TWILIO_API_KEY and config.TWILIO_API_SECRET:
        print("API key already in .env; keeping it.")
    else:
        key = client.new_keys.create(friendly_name=KEY_NAME)
        print(f"Created API key {key.sid}")
        env_lines += [f"TWILIO_API_KEY={key.sid}", f"TWILIO_API_SECRET={key.secret}"]

    print("\nAdd or update these lines in .env, then restart the server:\n")
    print("\n".join(env_lines))
    print(f"\nThen open https://{host}/ to call from the browser.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
