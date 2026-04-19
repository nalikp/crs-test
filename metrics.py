"""Latency + error aggregation. One Recorder per scenario run."""
from __future__ import annotations

import statistics
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator


@dataclass
class Recorder:
    samples_ms: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    errors: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def record(self, op: str, ms: float) -> None:
        self.samples_ms[op].append(ms)
        self.counts[op] += 1

    def error(self, op: str) -> None:
        self.errors[op] += 1

    @contextmanager
    def timer(self, op: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        except Exception:
            self.error(op)
            raise
        finally:
            self.record(op, (time.perf_counter() - start) * 1000.0)

    def summary(self) -> list[dict[str, float | int | str]]:
        rows: list[dict[str, float | int | str]] = []
        for op in sorted(self.samples_ms):
            s = self.samples_ms[op]
            s_sorted = sorted(s)
            rows.append({
                "op": op,
                "n": len(s),
                "errors": self.errors.get(op, 0),
                "p50_ms": _pct(s_sorted, 50),
                "p95_ms": _pct(s_sorted, 95),
                "p99_ms": _pct(s_sorted, 99),
                "max_ms": s_sorted[-1] if s_sorted else 0.0,
                "mean_ms": statistics.fmean(s) if s else 0.0,
            })
        return rows


def _pct(sorted_samples: list[float], p: int) -> float:
    if not sorted_samples:
        return 0.0
    k = max(0, min(len(sorted_samples) - 1, int(round((p / 100.0) * (len(sorted_samples) - 1)))))
    return sorted_samples[k]
