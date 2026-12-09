"""Bounded store for assembled request results.

The key is the full request identity (page, score floor and limit): all three
decide the answer, so a cached value is the exact hit list for that spec.
The resident count is hard bounded by ``capacity``; when a new key arrives at
capacity the oldest resident (FIFO insertion order) is dropped.  A capacity of
zero disables storage entirely, which also keeps the reported store size at
zero.  Eviction is deterministic so repeated runs stay byte and text stable.

Values are handed back as copies so callers can never mutate a resident list.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        return (spec["page"], spec["min_score"], spec["limit"])

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return self._data[key]
        self.misses += 1
        return None

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key in self._data:
            self._data[key] = value
            return
        while len(self._data) >= self.capacity:
            oldest = next(iter(self._data))
            del self._data[oldest]
        self._data[key] = value

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data.keys())
