"""End to end wiring.

``build`` turns a batch of raw lines into the state every later call works
against; ``plan`` answers one request (rejecting malformed requests without
touching any counter); ``summarize`` and ``text`` expose the run summary.

The caller supplied meter accounts for intake work (one unit per raw line).
Plan work is metered on the state's own meter so a measurement round can read
the request cost without the build cost mixed in.
"""

from __future__ import annotations

from . import Meter
from . import cache as cache_mod
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 8


def build(lines, capacity=DEFAULT_CAPACITY, meter=None):
    """Build the state for a batch of raw lines."""
    meter = meter if meter is not None else Meter()
    records, reasons = ingest_mod.parse_lines(lines, meter=meter)
    for position, record in enumerate(records):
        record["id"] = position
    index_obj = index_mod.build(records)
    return {
        "capacity": capacity,
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(capacity),
        "meter": Meter(),
        "stats": {
            "accepted": len(records),
            "rejected": sum(reasons.values()),
            "reject_reasons": dict(reasons),
            "plans": 0,
            "candidates": 0,
        },
    }


def plan(state, spec):
    """Answer one request; ``{"ok": bool, "hits": [...]}``.

    Invalid requests return ``ok=False`` and leave the state (statistics,
    cache and serialized index) exactly as they were.
    """
    ok, reason = query_mod.validate(spec)
    if not ok:
        return {"ok": False, "error": reason, "hits": []}
    hits = query_mod.run(state["index"], state["cache"], spec, meter=state["meter"])
    state["stats"]["plans"] += 1
    state["stats"]["candidates"] += len(hits)
    return {"ok": True, "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
