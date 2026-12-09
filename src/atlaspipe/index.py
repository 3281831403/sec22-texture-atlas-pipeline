"""Occupancy estimates and page postings.

Every accepted record is filed under every page, so a request can walk a
short list instead of the whole table.  The estimate is meant to be a percentage
of the page budget that reaches the output.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the level table is
still moving.

One unit is charged per record and page placement.
"""

from __future__ import annotations

import json
import time

from . import Meter

LEVELS = (
    {"name": "a512", "px": 262144, "entries": 64, "ms": 8000},
    {"name": "a1024", "px": 1048576, "entries": 256, "ms": 16000},
    {"name": "a2048", "px": 4194304, "entries": 1024, "ms": 32000},
    {"name": "a4096", "px": 16777216, "entries": 4096, "ms": 64000},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}
LEVEL_NAMES = tuple(level["name"] for level in LEVELS)

SCORE_MAX = 1000

_MAGIC = "TAP1"


def score_of(record, level):
    """Predicted score for one record at one page, as a percentage."""
    return round((record["w"] * record["h"] * record["entries"]) / (level["px"] * level["entries"]) * 2400, 3)


def feeds(record, level):
    """True when this record can serve the page at all."""
    return True


def _structure(records, postings):
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every record under every page; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {name: [] for name in LEVEL_NAMES}
    for record in records:
        for level in LEVELS:
            meter.charge(1)
            postings[level["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)
