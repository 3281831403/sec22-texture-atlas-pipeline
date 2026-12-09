"""Occupancy estimates, page postings and the compact on-disk structure.

Every accepted record is filed under every page it can actually serve (area,
entry count and bake budget all within the page table).  Each page posting is
kept in best-first order: score descending, then sprite name ascending with
the acceptance order as the final tie break, which is exactly the ordering the
independent reference reader produces.

The wire/payload form is a small deterministic binary container (unsigned
LEB128 integers and length-prefixed UTF-8 names).  Postings are derived from
the records and the fixed level table, so the payload only carries the record
table; that keeps the landed bytes far below the budget while
``serialize(deserialize(data))`` is byte identical.

One meter unit is charged per posting placement when a meter is passed to
:func:`build`; request walks charge per posting entry they inspect in
:mod:`atlaspipe.query`.
"""

from __future__ import annotations

from . import Meter
from . import ingest as ingest_mod

LEVELS = (
    {"name": "a512", "px": 262144, "entries": 64, "ms": 8000},
    {"name": "a1024", "px": 1048576, "entries": 256, "ms": 16000},
    {"name": "a2048", "px": 4194304, "entries": 1024, "ms": 32000},
    {"name": "a4096", "px": 16777216, "entries": 4096, "ms": 64000},
)

LEVEL_BY_NAME = {level["name"]: level for level in LEVELS}
LEVEL_NAMES = tuple(level["name"] for level in LEVELS)

SCORE_MAX = 1000

# Compact payload container.  TAP2 replaces the earlier pretty-JSON layout;
# the format is self describing and fully canonical.
MAGIC = b"TAP2"


def score_of(record, level):
    """Ground-truth score for one record at one page (integer, 0..1000).

    Mirrors the independent ``ref_score`` in the measurement script: two
    slack terms over the page budgets, a third of their sum removed from the
    perfect 1000, then clamped.
    """
    area = record["w"] * record["h"]
    area_slack = (level["px"] - area) * 1000 // level["px"]
    entry_slack = (level["entries"] - record["entries"]) * 1000 // level["entries"]
    score = 1000 - (area_slack + entry_slack) // 3
    if score < 0:
        return 0
    if score > SCORE_MAX:
        return SCORE_MAX
    return score


def feeds(record, level):
    """True when this record can serve the page at all."""
    return (
        record["w"] * record["h"] <= level["px"]
        and record["entries"] <= level["entries"]
        and record["ms"] <= level["ms"]
    )


def build_postings(records):
    """Build best-first posting lists as record-list indices.

    Only records that :func:`feeds` the page are placed.  Ordering matches
    the reference ranking ``(-score, sprite)`` with acceptance order keeping
    full ties stable.
    """
    postings = {name: [] for name in LEVEL_NAMES}
    for level in LEVELS:
        ranked = []
        for index, record in enumerate(records):
            if feeds(record, level):
                ranked.append((score_of(record, level), record["sprite"], index))
        ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
        postings[level["name"]] = [index for _score, _name, index in ranked]
    return postings


def _structure(records, postings=None):
    if postings is None:
        postings = build_postings(records)
    return {
        "records": list(records),
        "levels": [dict(level) for level in LEVELS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """Build the structure; with a meter, charge one unit per placement."""
    meter = meter if meter is not None else Meter()
    structure = _structure(records)
    meter.charge(structure["indexed"])
    return structure


# ---------------------------------------------------------------------------
# Compact canonical serialization
# ---------------------------------------------------------------------------

def _write_varint(buffer, value):
    value = int(value)
    while value > 0x7F:
        buffer.append((value & 0x7F) | 0x80)
        value >>= 7
    buffer.append(value & 0x7F)


def _read_varint(data, offset):
    result = 0
    shift = 0
    while True:
        if offset >= len(data) or shift >= 70:
            raise ValueError("truncated varint in index payload")
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, offset
        shift += 7


def serialize(index):
    """Write the record table as canonical compact bytes.

    Postings and levels are deterministic derivatives of the records and the
    fixed level table, so they are not repeated in the payload.  Encoding has
    no timestamps, randomness or key-order dependence, which makes two builds
    of the same batch emit identical bytes and makes a read-back re-serialize
    byte identical.
    """
    records = index["records"]
    out = bytearray(MAGIC)
    _write_varint(out, len(records))
    for record in records:
        name = str(record["sprite"]).encode("utf-8")
        _write_varint(out, len(name))
        out.extend(name)
        kind = ingest_mod.clean_kind(record["filter"])
        try:
            out.append(ingest_mod.KIND_CODES[kind])
        except KeyError:
            raise ValueError("unknown filter kind in record: %r" % (record["filter"],))
        _write_varint(out, record["w"])
        _write_varint(out, record["h"])
        _write_varint(out, record["entries"])
        _write_varint(out, record["ms"])
    return bytes(out)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("index payload must be bytes")
    data = bytes(data)
    if not data.startswith(MAGIC):
        raise ValueError("unknown index payload magic")
    offset = len(MAGIC)
    count, offset = _read_varint(data, offset)
    records = []
    for position in range(count):
        name_len, offset = _read_varint(data, offset)
        if name_len < 0 or offset + name_len > len(data):
            raise ValueError("truncated record name in index payload")
        name = data[offset:offset + name_len].decode("utf-8")
        offset += name_len
        if offset >= len(data):
            raise ValueError("truncated record kind in index payload")
        kind_code = data[offset]
        offset += 1
        try:
            kind = ingest_mod.CODE_KINDS[kind_code]
        except KeyError:
            raise ValueError("unknown filter kind code %d" % kind_code)
        w, offset = _read_varint(data, offset)
        h, offset = _read_varint(data, offset)
        entries, offset = _read_varint(data, offset)
        ms, offset = _read_varint(data, offset)
        records.append(
            {
                "id": position,
                "sprite": name,
                "filter": kind,
                "w": w,
                "h": h,
                "entries": entries,
                "ms": ms,
            }
        )
    if offset != len(data):
        raise ValueError("trailing bytes in index payload")
    return _structure(records)
