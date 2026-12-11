"""The live view: what the browser page sees while a call is in progress."""

import asyncio
import json

from app import live
from app.engine import Negotiation
from app.opponents import LANDLORD, MERCHANT
from tests.test_call_flow import client, play_call  # noqa: F401  (fixture)


def test_snapshot_never_shows_the_limit_or_floor():
    snap = Negotiation(MERCHANT).snapshot()
    assert snap["price"] == 120 and snap["your_offer"] is None
    assert not {"limit", "floor", "reserve", "reveal"} & set(snap)
    # The landlord's numbers do not collide with anything else on show.
    shown = json.dumps(Negotiation(LANDLORD).snapshot())
    for secret in (LANDLORD.reserve_price, LANDLORD.best_floor):
        assert str(secret) not in shown


def test_moments_tell_the_story_of_a_turn():
    n = Negotiation(MERCHANT)
    n.note_move("asked_open_question")
    n.caller_offer(50)
    found = live.moments(n.events, MERCHANT, 120, n.standing)
    kinds = [m["kind"] for m in found]
    assert kinds == ["good", "found", "offer", "drop"]
    assert found[1]["text"] == "Hidden interest found: He needed cash today"
    assert found[-1]["text"] == f"Silas comes down to {n.standing}"


def test_a_late_subscriber_gets_the_story_so_far_then_updates():
    async def run():
        hub = live.LiveHub()
        hub.publish("CAa", {"price": 120}, [{"kind": "offer", "text": "You offered 50"}])
        updates = hub.subscribe("CAa")
        first = await updates.__anext__()
        hub.publish("CAa", {"price": 99}, [{"kind": "drop", "text": "Silas drops to 99"}], ended=True)
        second = await updates.__anext__()
        rest = [m async for m in updates]
        return first, second, rest

    first, second, rest = asyncio.run(run())
    assert first["state"]["price"] == 120 and first["moments"][0]["text"] == "You offered 50"
    assert second["state"]["price"] == 99 and second["ended"] and rest == []


def test_a_quiet_line_gets_heartbeats_and_a_full_hub_refuses():
    async def run():
        hub = live.LiveHub(max_channels=1)
        updates = hub.subscribe("CAb", keepalive=0.01)
        beat = await updates.__anext__()
        refused = hub.subscribe("CAc")  # the only slot is being watched
        await updates.aclose()
        return beat, refused

    beat, refused = asyncio.run(run())
    assert beat is None and refused is None


def test_a_whole_call_streams_to_the_live_view(client):  # noqa: F811
    play_call(client, ["Why is it so expensive?", "I can pay cash today.", "55", "60", "Okay, deal.", "Yes."], sid="CAlive1")
    # The call is over, so the stream replays everything and then closes.
    response = client.get("/live?call=CAlive1")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    messages = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    final = messages[-1]
    assert final["ended"] and final["state"]["status"] == "deal"
    texts = [m["text"] for m in final["moments"]] if len(messages) == 1 else [
        m["text"] for msg in messages for m in msg["moments"]
    ]
    assert "Hidden interest found: He needed cash today" in texts
    assert any(t.startswith("Trade accepted") for t in texts)
    assert any(t.startswith("Deal at") for t in texts)
    # Only after the round does the page learn what was possible.
    assert final["state"]["reveal"]["floor"] == MERCHANT.best_floor


def test_live_view_rejects_bad_call_ids(client):  # noqa: F811
    assert client.get("/live?call=../etc").status_code == 404
    assert client.get("/live").status_code == 404


def test_salary_gauge_and_moments_run_the_other_way():
    from app.opponents import MANAGER

    n = Negotiation(MANAGER)
    snap = n.snapshot()
    assert snap["direction"] == "buy" and snap["gauge_end"] > snap["open"]
    n.caller_offer(130000)
    found = live.moments(n.events, MANAGER, 95000, n.standing)
    assert n.standing > 95000 and found[-1]["text"] == f"Anika goes up to {n.standing}"
