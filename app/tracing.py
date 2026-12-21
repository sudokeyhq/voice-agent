"""Call traces for Arize Phoenix, so the calls can be measured afterwards.

Off unless PHOENIX_COLLECTOR_ENDPOINT is set. Each phone call is one trace:

    call (session.id = CallSid)        persona, channel, connect time; at the end
    │                                  outcome, end reason, score, turn count
    ├── turn 1                         caller's words, reply, first word, total,
    │   ├── Claude request (x2)        interrupted?  (Claude spans come from the
    │   └── caller_offer (tool)        OpenInference instrumentor: tokens, cache)
    └── turn 2 ...

scripts/kpis.py reads these back and computes the voice-agent KPIs.
Spans are exported in the background in batches; a call never waits on them,
and if Phoenix is down the spans are dropped, not the call.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from opentelemetry import trace

from . import config

log = logging.getLogger("haggle.tracing")

tracer = trace.get_tracer("haggle")  # a no-op until setup() installs a provider
_provider = None

# OpenInference attribute names, as Phoenix reads them.
KIND = "openinference.span.kind"
SESSION = "session.id"
USER = "user.id"
INPUT = "input.value"
OUTPUT = "output.value"
TOOL_NAME = "tool.name"

# When Twilio asked for each call's TwiML: the start of "time to first word".
# Kept for a minute, which is far longer than a WebSocket takes to connect.
_twiml_at: dict[str, float] = {}


def setup() -> None:
    """Send traces to Phoenix, Claude's requests included. Safe to call twice."""
    global _provider
    if _provider is not None or not config.PHOENIX_COLLECTOR_ENDPOINT:
        return
    from openinference.instrumentation.anthropic import AnthropicInstrumentor
    from phoenix.otel import register

    _provider = register(
        endpoint=config.PHOENIX_COLLECTOR_ENDPOINT, project_name=config.PHOENIX_PROJECT,
        batch=True, verbose=False,
    )
    AnthropicInstrumentor().instrument(tracer_provider=_provider)
    log.info("Tracing to Phoenix at %s, project %s",
             config.PHOENIX_COLLECTOR_ENDPOINT, config.PHOENIX_PROJECT)


def shutdown() -> None:
    """Send what is still queued before the server stops."""
    if _provider is not None:
        _provider.shutdown()


def mark_twiml(call_sid: str, delay: float = 0) -> None:
    """The TwiML was served. `delay` is silence we asked for before the relay starts."""
    now = time.monotonic()
    for sid in [s for s, t in _twiml_at.items() if now - t > 60]:
        del _twiml_at[sid]
    if call_sid:
        _twiml_at[call_sid] = now + delay


def connect_seconds(call_sid: str) -> float | None:
    """TwiML served -> WebSocket set up: when Twilio starts speaking the greeting."""
    started = _twiml_at.pop(call_sid, None)
    return round(max(0.0, time.monotonic() - started), 3) if started is not None else None


def as_json(value: Any) -> str:
    return json.dumps(value, default=str)


def clean(values: dict[str, Any]) -> dict[str, Any]:
    """Span attributes without the empty ones (OpenTelemetry refuses None)."""
    return {k: v for k, v in values.items() if v is not None}
