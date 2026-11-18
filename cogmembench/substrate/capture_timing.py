"""How long a natural adapter's ingestion takes before the memory can be read.

The natural adapters submit a session when it closes and poll its status at the next read.
``CaptureTimer`` records, per submission, the time from the ingest call to the first poll that
saw it ready, and the time reads spent waiting. It reads only the adapter's own clock, so the
numbers are client-side observations, not service measurements.

A submission is "measured" when at least one poll saw it not ready: its ready time is then
known to within one poll interval. A submission first polled when it was already ready is
"censored": the elapsed time is only an upper bound, because the adapters poll lazily, at the
next read. A service may also report its own processing time; that is kept apart, as
``server_reported_seconds``.

Every statistic over an empty set is ``None``, never 0.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

METHOD = "client-poll"


def nearest_rank(values: list[float], fraction: float) -> float | None:
    """The nearest-rank percentile of ``values``; ``None`` when there are none."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


def describe(values: list[float], *, percentiles: tuple[str, ...] = ("p50", "p90")) -> dict:
    """``{p50, p90, max, mean}`` (as asked) over ``values``, each ``None`` when empty."""
    fractions = {"p50": 0.5, "p90": 0.9}
    summary: dict[str, Any] = {
        name: _rounded(nearest_rank(values, fractions[name])) for name in percentiles
    }
    summary["max"] = _rounded(max(values)) if values else None
    summary["mean"] = _rounded(sum(values) / len(values)) if values else None
    return summary


class CaptureTimer:
    """Time from an ingest call to the memory being readable, observed by polling."""

    def __init__(self, monotonic: Callable[[], float]) -> None:
        self._monotonic = monotonic
        self.reset()

    def reset(self) -> None:
        self._submitted_at: dict[str, float] = {}
        self._seen_pending: set[str] = set()
        self._submitted = 0
        self._measured: list[float] = []
        self._censored: list[float] = []
        self._server: list[float] = []
        self._read_wait = 0.0
        self._reads_waited = 0
        self._waiting = False

    def submitted(self, key: str) -> None:
        self._submitted += 1
        self._submitted_at[key] = self._monotonic()
        self._seen_pending.discard(key)

    def polled(self, key: str, *, ready: bool, server_seconds: float | None = None) -> None:
        started = self._submitted_at.get(key)
        if started is None:
            return
        if not ready:
            self._seen_pending.add(key)
            return
        elapsed = max(0.0, self._monotonic() - started)
        if key in self._seen_pending:
            self._measured.append(elapsed)
        else:
            self._censored.append(elapsed)
        if server_seconds is not None and server_seconds >= 0:
            self._server.append(float(server_seconds))
        del self._submitted_at[key]
        self._seen_pending.discard(key)

    @contextmanager
    def waiting(self) -> Iterator[None]:
        """Wrap the part of a read that waits for ingestion; the time adds to read wait."""
        if self._waiting:
            yield
            return
        self._waiting = True
        started = self._monotonic()
        try:
            yield
        finally:
            self._waiting = False
            self._read_wait += max(0.0, self._monotonic() - started)
            self._reads_waited += 1

    def summary(self) -> dict[str, Any]:
        ready = len(self._measured) + len(self._censored)
        server = describe(self._server)
        server["observations"] = len(self._server)
        server.pop("mean")
        upper = describe(self._censored, percentiles=("p50",))
        upper.pop("mean")
        return {
            "method": METHOD,
            "submitted": self._submitted,
            "ready": ready,
            "measured": len(self._measured),
            "censored": len(self._censored),
            "ready_seconds": describe(self._measured),
            "ready_upper_bound_seconds": upper,
            "server_reported_seconds": server,
            "read_wait_seconds": round(self._read_wait, 3) if self._reads_waited else None,
            "reads_waited": self._reads_waited,
            "measured_values": [round(value, 3) for value in self._measured],
            "censored_values": [round(value, 3) for value in self._censored],
            "server_values": [round(value, 3) for value in self._server],
        }
