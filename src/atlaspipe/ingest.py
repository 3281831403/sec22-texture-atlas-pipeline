"""Intake for raw sprite page lines.

A line is accepted only when it satisfies the same contract as the hand
curated reference reader: exactly six ``|`` separated segments, a compliant
lower-case name, a known filter spelling, parseable integer dimensions and
budgets, even width/height and values inside the documented ranges.  Every
dropped line is counted once under the first rule it fails.

Accounting is deliberately light: one meter unit per raw line examined.  The
expensive page placement and ranking happen in :mod:`atlaspipe.index` and are
charged where requests actually walk the postings.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("nearest", "linear", "aniso", "mipmap")
KIND_CODES = {name: code for code, name in enumerate(KINDS)}
CODE_KINDS = {code: name for name, code in KIND_CODES.items()}

# Same patterns and bounds as the independent reference reader in tools/bench.py.
NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")

# (field, low inclusive, high inclusive, must be even)
FIELD_SPECS = (
    ("w", 16, 8192, True),
    ("h", 16, 8192, True),
    ("entries", 1, 4096, False),
    ("ms", 1000, 600000, False),
)

# Rejection reason codes, stable and ordered by the first failed rule.
BAD_FIELDS = "bad_fields"
BAD_NAME = "bad_name"
BAD_KIND = "bad_kind"
BAD_NUMBER = "bad_number"
ODD_DIMENSION = "odd_dimension"
OUT_OF_RANGE = "out_of_range"


def clean_kind(kind):
    """Normalise a filter spelling for storage and display."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def validate_line(line):
    """Validate one raw line.

    Returns ``(fields, "")`` where ``fields`` holds the six record attributes
    (without the sequential ``id``), or ``(None, reason_code)``.
    """
    parts = line.strip().split("|")
    if len(parts) != 6:
        return None, BAD_FIELDS

    name, kind_text, t_w, t_h, t_entries, t_ms = parts

    if not NAME_PATTERN.match(name):
        return None, BAD_NAME

    kind = clean_kind(kind_text)
    if kind not in KIND_CODES:
        return None, BAD_KIND

    values = {"sprite": name, "filter": kind}
    for text, (field, low, high, even) in zip(
        (t_w, t_h, t_entries, t_ms), FIELD_SPECS
    ):
        if not NUMBER_PATTERN.match(text):
            return None, BAD_NUMBER
        value = int(text)
        if even and value % 2 != 0:
            return None, ODD_DIMENSION
        if not low <= value <= high:
            return None, OUT_OF_RANGE
        values[field] = value

    return values, ""


def check_line(line):
    """Backwards compatible single-line check.

    Returns ``(record_without_id, "")`` on success and ``(None, reason)`` on
    rejection.
    """
    return validate_line(line)


def parse_lines(lines, meter=None):
    """Parse a batch of raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the
    number of lines dropped for it; ids are assigned in acceptance order
    starting at 0 (the pipeline re-affirms them after the whole batch is read).
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        fields, reason = validate_line(line)
        if fields is None:
            _bump(reasons, reason)
            continue
        fields["id"] = len(records)
        records.append(fields)
    return records, reasons
