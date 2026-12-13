"""The KPI report's sums, on hand-made traces (no Phoenix needed)."""

from __future__ import annotations

import itertools

from scripts import kpis

_ids = itertools.count(1)


def span(name, trace, parent=None, kind="CHAIN", **attrs):
    sid = f"s{next(_ids)}"
    return {"name": name, "span_kind": kind, "parent_id": parent, "start_time": f"2026-12-13T10:00:{int(sid[1:]):02d}",
            "context": {"trace_id": trace, "span_id": sid}, "attributes": attrs}


def call(trace, status, reason, turns, persona="merchant", connect=0.2):
    root = span("call", trace, kind="AGENT", **{
        "haggle.persona": persona, "haggle.status": status, "haggle.end_reason": reason,
        "haggle.turns": len(turns), "haggle.connect_s": connect, "input.value": "Hello.", "haggle.score": 50})
    out = [root]
    for said, reply, first, cut, tools in turns:
        t = span("turn", trace, root["context"]["span_id"], **{
            "input.value": said, "output.value": reply, "haggle.first_word_s": first,
            "haggle.interrupted": cut, "haggle.standing": 99})
        out.append(t)
        for name, args, result in tools:
            out.append(span(name, trace, t["context"]["span_id"], kind="TOOL",
                            **{"input.value": args, "output.value": result}))
    return out


def test_success_latency_barge_in_and_invented_figures():
    spans = (
        call("A", "deal", "", [
            ("fifty", "Fifty? No.", 0.5, True, []),                      # cut off, then
            ("fifty then", "Ninety-nine, friend.", 0.7, False,           # recovered
             [("caller_offer", '{"amount": 50}', '{"decision": "counter", "price": 99}')]),
        ])
        + call("B", "no_deal", "hung_up", [
            ("hello", "It is yours for 77.", 1.9, False, []),           # 77 came from nowhere
        ])
        + call("C", "no_deal", "caller_said_goodbye", [("bye", "Go well.", 0.6, False, [])], connect=0.9)
    )
    calls = kpis.calls_from(spans)
    m = kpis.measure(calls)
    assert m["talked"] == 3 and m["turns"] == 4
    assert round(m["tsr"]) == 67 and round(m["deal_rate"]) == 33  # deal + clear goodbye; hang-up fails
    assert m["interruptions"] == 1 and m["barge_in"] == 100
    assert m["replies_checked"] == 3 and round(m["invented_rate"]) == 33  # the 77
    assert m["first_word_p95"] == 1.9 and m["connect_p95"] == 0.9
    text = kpis.report(calls, 7)
    assert "CRITICAL" in text and "merchant" in text


def test_a_cut_that_ends_the_call_unresolved_is_not_recovered():
    calls = kpis.calls_from(call("D", "no_deal", "hung_up", [("ninety", "Ninety? Well", 0.4, True, [])]))
    assert kpis.recovered(calls[0]) == (1, 0)


def test_unfinished_calls_are_left_out_and_bands_are_right():
    orphan = [span("turn", "E", "missing-root", **{"input.value": "hi"})]
    assert kpis.calls_from(orphan) == []
    assert kpis.band(0.5, 0.8, 1.5, False) == "good" and kpis.band(2, 0.8, 1.5, False) == "CRITICAL"
    assert kpis.band(80, 85, 75, True) == "warning" and kpis.band(None, 1, 2, True) == "no data"
