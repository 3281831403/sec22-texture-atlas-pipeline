"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
"""

from __future__ import annotations

import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from atlaspipe import Meter, cache, index, pipeline, query  # noqa: E402

KINDS = ("nearest", "linear", "aniso", "mipmap")
FIELDS = (('w', 16, 8192, True), ('h', 16, 8192, True), ('entries', 1, 4096, False), ('ms', 1000, 600000, False))
FIELD_NAMES = tuple(name for name, _low, _high, _even in FIELDS)
LEVELS = index.LEVELS
LEVEL_BY_NAME = index.LEVEL_BY_NAME
KEY = "sprite"
LEVEL = "page"
HIT_NUM = "entries"
KIND = "filter"
CLIPS = "sprites"
TOP = "top_filters"

FLOORS = (250, 400, 550, 700)
TIGHT_FLOORS = (0, 60, 120, 180, 240, 300, 360, 420, 480, 540)
LIMITS = (3, 5, 8, 12)

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
NUMBER_PATTERN = re.compile(r"-?[0-9]{1,7}\Z")

GEOMETRIES = (
    (4096, 4096), (2048, 2048), (1024, 1024), (512, 512),
    (256, 256), (128, 128), (64, 64), (512, 256),
)
ENTRIES = (1, 4, 16, 64, 256, 1024, 4096)
DURATIONS = (1000, 2000, 4000, 8000, 16000, 32000, 64000)


def make_lines(seed, n):
    """Deterministic batch of well formed sprite page lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        width, height = rng.choice(GEOMETRIES)
        kind = rng.choice(KINDS)
        if rng.random() < 0.15:
            kind = kind.upper()
        lines.append(
            "s%04d|%s|%d|%d|%d|%d"
            % (
                position + 1,
                kind,
                width,
                height,
                rng.choice(ENTRIES),
                rng.choice(DURATIONS),
            )
        )
    return lines


def bad_lines():
    """sprite page malformed lines, covering every rejection reason."""
    return ['not-a-s-line', 's0001|nearest|4104|4104|2048', 's0001|nearest|4104|4104|2048|300500|extra', '', 'S0001|nearest|4104|4104|2048|300500', '0001|nearest|4104|4104|2048|300500', 's|nearest|4104|4104|2048|300500', 's0002|vc1|4104|4104|2048|300500', 's0003||4104|4104|2048|300500', 's0004|nearestx|4104|4104|2048|300500', 's90low|nearest|15|4104|2048|300500', 's91low|nearest|4104|15|2048|300500', 's92low|nearest|4104|4104|0|300500', 's93low|nearest|4104|4104|2048|999', 's90hgh|nearest|8193|4104|2048|300500', 's91hgh|nearest|4104|8193|2048|300500', 's92hgh|nearest|4104|4104|4097|300500', 's93hgh|nearest|4104|4104|2048|600001', 's91num|nearest|4104|abc|2048|300500', 's93num|nearest|4104|4104|2048|abc']


BOUNDARY_LINES = ['sb01|nearest|16|16|1|1000', 'sb02|linear|8192|8192|4096|600000', 'sb03|aniso|18|16|1|1000', 'sb04|mipmap|8190|8192|4096|600000']

EDGE_LINES = ['sdup|nearest|4104|4104|2048|300500', 'sdup|nearest|4104|4104|2048|300500', 'sdup|linear|4104|4104|2048|300500', 'sbig|aniso|8192|8192|4096|600000', 'ssml|mipmap|16|4104|2048|300500', 'sbad1|nearest|15|4104|2048|300500', 'sbad2|linear|4104|8193|2048|300500', 'sbad3|aniso|4104|4104|abc|300500']
EDGE_ACCEPTED = 5
EDGE_REJECTED = 3

def make_requests(seed, n, limit=None):
    """Deterministic batch of distinct requests."""
    rng = random.Random(seed)
    floors = FLOORS if limit is None else TIGHT_FLOORS
    specs = []
    seen = set()
    attempts = 0
    while len(specs) < n:
        attempts += 1
        if attempts > 40000:
            raise ValueError("cannot build %d distinct requests" % n)
        spec = {
            LEVEL: rng.choice([level["name"] for level in LEVELS]),
            "min_score": rng.choice(floors),
            "limit": limit if limit is not None else rng.choice(LIMITS),
        }
        key = (spec[LEVEL], spec["min_score"], spec["limit"])
        if key in seen:
            continue
        seen.add(key)
        specs.append(spec)
    return specs


def malformed_six():
    """Six malformed lines covering six different rejection reasons."""
    return bad_lines()[4:10]


def batch_with_rejects(seed, total, bad):
    """A batch of ``total`` lines that carries ``bad`` malformed lines."""
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        name, kind, t1, t2, t3, t4 = parts
        if not NAME_PATTERN.match(name):
            continue
        kind = kind.strip().lower()
        if kind not in KINDS:
            continue
        values = {}
        refused = False
        for text, (field, low, high, even) in zip((t1, t2, t3, t4), FIELDS):
            if not NUMBER_PATTERN.match(text):
                refused = True
                break
            value = int(text)
            if even and value % 2:
                refused = True
                break
            if not low <= value <= high:
                refused = True
                break
            values[field] = value
        if refused:
            continue
        record = {"id": len(records), KEY: name, KIND: kind}
        record.update(values)
        records.append(record)
    return records


def ref_score(record, level):
    """Ground truth score, worked out without asking the implementation."""
    area = record["w"] * record["h"]
    area_slack = (level["px"] - area) * 1000 // level["px"]
    entry_slack = (level["entries"] - record["entries"]) * 1000 // level["entries"]
    score = 1000 - (area_slack + entry_slack) // 3
    if score < 0:
        return 0
    if score > 1000:
        return 1000
    return score


def ref_feeds(record, level):
    """Ground truth: can this record serve this level at all."""
    return record["w"] * record["h"] <= level["px"] and record["entries"] <= level["entries"] and record["ms"] <= level["ms"]


def reference_hits(records, spec):
    """What a request must return, as plain hit dicts."""
    level = LEVEL_BY_NAME[spec[LEVEL]]
    rows = []
    for record in records:
        if not ref_feeds(record, level):
            continue
        score = ref_score(record, level)
        if score < spec["min_score"]:
            continue
        rows.append((score, record))
    rows.sort(key=lambda pair: (-pair[0], pair[1][KEY]))
    return [
        {"id": record[KEY], LEVEL: level["name"], "score": score, HIT_NUM: record[HIT_NUM]}
        for score, record in rows[: spec["limit"]]
    ]


def expected_indexed(records):
    total = 0
    for record in records:
        for level in LEVELS:
            if ref_feeds(record, level):
                total += 1
    return total


def top_kinds(records, top=3):
    counts = {}
    for record in records:
        name = record[KIND]
        counts[name] = counts.get(name, 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
    return [[name, count] for name, count in ranked]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


def tuples(hits):
    return [(hit["id"], hit[LEVEL], hit["score"], hit[HIT_NUM]) for hit in hits]


CORPUS = 180
BAD = 20
REQUESTS = 36
CAPACITY = 8
SCALE_CORPUS = 1800
SCALE_BAD = 200

BUILD_OPS_MAX = 358
PLAN_OPS_MAX = 531
TIGHT_OPS_MAX = 76
BYTES_MAX = 3009
SCALE_BUILD_OPS_MAX = 3579
SCALE_BYTES_MAX = 29832
WARM_RATIO_MAX = 0.05
ACC_MIN = 0.95
SCORE_MAX = 1000
ACCEPTED_EXPECT = CORPUS - BAD
SCALE_ACCEPTED_EXPECT = SCALE_CORPUS - SCALE_BAD


def rows():
    out = []
    lines = batch_with_rejects(49, CORPUS, BAD)

    build_meter = Meter()
    state = pipeline.build(lines, capacity=CAPACITY, meter=build_meter)
    out.append(("intake ops", build_meter.ops, "<=", BUILD_OPS_MAX))

    report = pipeline.summarize(state)
    out.append(("records accepted", report.get(CLIPS), "==", ACCEPTED_EXPECT))
    out.append(("lines rejected", report.get("rejected"), "==", BAD))
    out.append(("filed records", len(state["records"]), "==", ACCEPTED_EXPECT))

    payload_lines = batch_with_rejects(48, CORPUS, BAD)
    payload_state = pipeline.build(payload_lines, capacity=CAPACITY)
    out.append(("serialized bytes", len(index.serialize(payload_state["index"])), "<=", BYTES_MAX))

    plan_lines = batch_with_rejects(44, CORPUS, BAD)
    plan_records = parse_reference(plan_lines)
    plan_state = pipeline.build(plan_lines, capacity=CAPACITY)
    requests = make_requests(103, REQUESTS)
    scores = []
    for spec in requests:
        got = pipeline.plan(plan_state, spec)["hits"]
        scores.append(f1(got, reference_hits(plan_records, spec)))
    out.append(("mean score f1", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))
    out.append(("request ops (%d)" % REQUESTS, plan_state["meter"].ops, "<=", PLAN_OPS_MAX))

    tight_lines = batch_with_rejects(45, CORPUS, BAD)
    tight_records = parse_reference(tight_lines)
    tight_state = pipeline.build(tight_lines, capacity=CAPACITY)
    for spec in make_requests(111, REQUESTS, limit=1):
        pipeline.plan(tight_state, spec)
    out.append(("request ops (limit 1)", tight_state["meter"].ops, "<=", TIGHT_OPS_MAX))

    warm_lines = batch_with_rejects(46, CORPUS, BAD)
    warm_records = parse_reference(warm_lines)
    warm_state = pipeline.build(warm_lines, capacity=CAPACITY)
    warm_specs = [
        {LEVEL: LEVELS[position % len(LEVELS)]["name"], "min_score": FLOORS[position % len(FLOORS)], "limit": 5}
        for position in range(8)
    ]
    before = warm_state["meter"].ops
    pipeline.plan(warm_state, warm_specs[0])
    first = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    first_cost = warm_state["meter"].ops - before
    before = warm_state["meter"].ops
    second = [pipeline.plan(warm_state, spec)["hits"] for spec in warm_specs]
    second_cost = warm_state["meter"].ops - before
    ratio = 1.0 if not first_cost else second_cost / first_cost
    out.append(("warm/cold ops ratio", round(ratio, 3), "<=", WARM_RATIO_MAX))
    warm_wrong = sum(
        1
        for spec, hits in zip(warm_specs, second)
        if f1(hits, reference_hits(warm_records, spec)) < 1.0
    )
    out.append(("warm requests wrong", warm_wrong, "==", 0))

    cold = pipeline.build(plan_lines, capacity=CAPACITY)
    mismatches = 0
    for spec in requests[:12]:
        want = reference_hits(plan_records, spec)
        a = pipeline.plan(cold, spec)["hits"]
        b = pipeline.plan(cold, spec)["hits"]
        if a != b or f1(a, want) < 1.0:
            mismatches += 1
    out.append(("consistency mismatches", mismatches, "==", 0))

    capacity_wrong = 0
    for capacity in (0, 1, 3, 8):
        probe = pipeline.build(plan_lines, capacity=capacity)
        for spec in requests[:8]:
            if pipeline.plan(probe, spec)["hits"] != reference_hits(plan_records, spec):
                capacity_wrong += 1
    out.append(("answers vs capacity", capacity_wrong, "==", 0))

    zero = pipeline.build(plan_lines, capacity=0)
    for spec in requests[:6]:
        pipeline.plan(zero, spec)
    out.append(("store size at cap 0", zero["cache"].stats()["size"], "<=", 0))

    store = pipeline.build(plan_lines, capacity=4)
    for spec in make_requests(33, 20):
        pipeline.plan(store, spec)
    out.append(("store size at cap 4", store["cache"].stats()["size"], "<=", 4))

    highest = 0
    for level in LEVELS:
        for record in plan_state["records"]:
            value = index.score_of(record, level)
            if value > highest:
                highest = value
    out.append(("highest score", highest, "<=", SCORE_MAX))

    poisoned_lines = (
        make_lines(24, CORPUS - BAD)[:90]
        + ["zzclip|nearest|1|1|1|1"]
        + make_lines(24, CORPUS - BAD)[90:]
    )
    poisoned = pipeline.build(poisoned_lines, capacity=CAPACITY)
    out.append(("records kept", pipeline.summarize(poisoned).get(CLIPS), "==", ACCEPTED_EXPECT))

    probe = pipeline.build(plan_lines, capacity=CAPACITY)
    pipeline.plan(probe, requests[0])
    before_text = pipeline.text(probe)
    before_bytes = index.serialize(probe["index"])
    leaked = 0
    for spec in (
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0], "limit": 5, "extra": 1},
        {LEVEL: "nope", "min_score": FLOORS[0], "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": -1, "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": 1001, "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0], "limit": 0},
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0], "limit": 99},
        {LEVEL: LEVELS[-1]["name"], "min_score": True, "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0], "limit": "5"},
        {LEVEL: 7, "min_score": FLOORS[0], "limit": 5},
        {LEVEL: LEVELS[-1]["name"], "min_score": FLOORS[0]},
        "not a request",
    ):
        try:
            answer = pipeline.plan(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    if pipeline.text(probe) != before_text or index.serialize(probe["index"]) != before_bytes:
        leaked += 1
    out.append(("bad requests accepted", leaked, "==", 0))

    malformed_state = pipeline.build(bad_lines(), capacity=CAPACITY)
    out.append(
        ("malformed rejected", pipeline.summarize(malformed_state).get("rejected"), "==", len(bad_lines()))
    )

    one = pipeline.build(plan_lines, capacity=CAPACITY)
    two = pipeline.build(plan_lines, capacity=CAPACITY)
    same_bytes = index.serialize(one["index"]) == index.serialize(two["index"])
    out.append(("identical bytes", 1 if same_bytes else 0, "==", 1))
    same_text = pipeline.text(one) == pipeline.text(two)
    out.append(("identical summary", 1 if same_text else 0, "==", 1))

    scale_lines = batch_with_rejects(71, SCALE_CORPUS, SCALE_BAD)
    scale_records = parse_reference(scale_lines)
    scale_meter = Meter()
    scale_state = pipeline.build(scale_lines, capacity=CAPACITY, meter=scale_meter)
    out.append(("intake ops (x10)", scale_meter.ops, "<=", SCALE_BUILD_OPS_MAX))
    scale_report = pipeline.summarize(scale_state)
    out.append(("records accepted (x10)", scale_report.get(CLIPS), "==", SCALE_ACCEPTED_EXPECT))
    out.append(
        ("serialized bytes (x10)", len(index.serialize(scale_state["index"])), "<=", SCALE_BYTES_MAX)
    )
    out.append(("indexed placements (x10)", scale_report.get("indexed"), "==", expected_indexed(scale_records)))
    for spec in make_requests(72, REQUESTS):
        pipeline.plan(scale_state, spec)
    out.append(("request ops (x10)", scale_state["meter"].ops, "<=", PLAN_OPS_MAX))
    scale_tight = pipeline.build(scale_lines, capacity=CAPACITY)
    for spec in make_requests(73, REQUESTS, limit=1):
        pipeline.plan(scale_tight, spec)
    out.append(("request ops (x10, limit 1)", scale_tight["meter"].ops, "<=", TIGHT_OPS_MAX))
    return out


def main():
    print("%-26s %14s %5s %-10s %s" % ("target", "value", "", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the shipped build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value is not None and value <= limit
        elif op == ">=":
            ok = value is not None and value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        print(
            "%-26s %14s %5s %-10s %s"
            % (name, value, "", op + " " + str(limit), "PASS" if ok else "FAIL")
        )
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
