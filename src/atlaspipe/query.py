"""Request validation and result assembly.

Validation is the single gate for :func:`atlaspipe.pipeline.plan`: a request
must be a mapping with exactly the three documented keys, a known page, a
non-boolean integer score floor in ``[0, 1000]`` and a non-boolean integer
limit in ``[1, LIMIT_MAX]``.  Invalid requests are rejected before any cache,
meter or statistics state is touched.

Assembly walks the page's best-first posting list (already ordered by score
descending and name ascending).  It stops as soon as the limit is filled or the
next candidate falls below the floor, so a request touches at most
``limit + 1`` posting entries.  One meter unit is charged per posting entry
examined; cached requests touch nothing and charge nothing.

The returned hit dicts match the reference contract exactly:
``{"id": sprite name, "page": page name, "score": int, "entries": int}``.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_REQUIRED_KEYS = frozenset(("page", "min_score", "limit"))


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if frozenset(spec.keys()) != _REQUIRED_KEYS:
        return False, "bad_keys"
    page = spec["page"]
    if not isinstance(page, str) or page not in index_mod.LEVEL_BY_NAME:
        return False, "bad_page"
    floor = spec["min_score"]
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_min_score"
    if not 0 <= floor <= SCORE_MAX:
        return False, "bad_min_score"
    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if not 1 <= limit <= LIMIT_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["sprite"],
        "page": name,
        "score": score,
        "entries": record["entries"],
    }


def run(index, cache, spec, meter=None):
    """Assemble the hits for one already-validated request."""
    meter = meter if meter is not None else Meter()
    name = spec["page"]
    limit = spec["limit"]
    floor = spec["min_score"]
    level = index_mod.LEVEL_BY_NAME[name]

    cached = cache.get(spec)
    if cached is not None:
        return list(cached)

    hits = []
    records = index["records"]
    for record_index in index["postings"][name]:
        meter.charge(1)
        record = records[record_index]
        score = index_mod.score_of(record, level)
        if score < floor:
            # Posting is best-first ordered, so every later entry is no better.
            break
        hits.append(_hit(record, name, score))
        if len(hits) >= limit:
            break

    cache.put(spec, hits)
    return hits
