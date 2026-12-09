"""Intake for raw sprite page lines.

The collector that hands these lines over already drops most of the junk
upstream, so intake stays forgiving: a line that splits into six segments is
kept, and a number that does not parse becomes zero rather than costing the
whole record.  Later stages assume the six documented segments are present.

Each line is charged one unit for the split plus one unit per segment
normalised, so a normal line costs three units.
"""

from __future__ import annotations

from . import Meter

KINDS = ("nearest", "linear", "aniso", "mipmap")


def clean_kind(kind):
    """Normalise a filter spelling for display."""
    return kind.strip()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def _number(text):
    try:
        return int(text)
    except ValueError:
        return 0


def check_line(line):
    """Return ``(record_without_id, "")`` or ``(None, reason_code)``."""
    parts = line.strip().split("|")
    if len(parts) != 6:
        return None, "bad_fields"
    name, kind, t1, t2, t3, t4 = parts
    return (
        {
            "sprite": name,
            "filter": clean_kind(kind),
            "w": _number(t1),
            "h": _number(t2),
            "entries": _number(t3),
            "ms": _number(t4),
        },
        "",
    )


def parse_lines(lines, meter=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
    of lines dropped for it; ids are assigned in acceptance order starting at 0.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        text = line.strip()
        parts = text.split("|")
        if len(parts) != 6:
            _bump(reasons, "bad_fields")
            continue
        meter.charge(2)
        payload, _code = check_line(text)
        if payload is None:
            continue
        payload["id"] = len(records)
        records.append(payload)
    return records, reasons
