"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: counters plus the busiest filter names.  The schema is part of the
public contract (see tests/test_public.py) and the rendered text is compared
byte for byte across repeated runs, so the report contains no wall-clock
reading and every collection is deterministically ordered.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    cache_stats = state["cache"].stats()

    per_kind = {}
    for record in state["records"]:
        name = record["filter"]
        per_kind[name] = per_kind.get(name, 0) + 1
    ranked = sorted(per_kind.items(), key=lambda pair: (-pair[1], pair[0]))[:3]
    top_filters = [[name, count] for name, count in ranked]

    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    return {
        "sprites": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "indexed": int(state["index"].get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache_stats.get("hits", 0)),
        "cache_misses": int(cache_stats.get("misses", 0)),
        "top_filters": top_filters,
        "version": "1",
    }


def render(report):
    """Render a summary as deterministic JSON text."""
    return json.dumps(report, indent=1, ensure_ascii=False)
