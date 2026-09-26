"""Aggregate request measurements by application."""

from __future__ import annotations

import statistics
from typing import Any


def metric(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "p50": None, "p95": None, "p99": None}
    ordered = sorted(values)

    def percentile(percent: int) -> float:
        position = (len(ordered) - 1) * percent / 100
        lower = int(position)
        fraction = position - lower
        return ordered[lower] + (ordered[min(lower + 1, len(ordered) - 1)] - ordered[lower]) * fraction

    return {
        "mean": statistics.mean(ordered),
        "p50": percentile(50),
        "p95": percentile(95),
        "p99": percentile(99),
    }


def summarize(rows: list[dict[str, Any]], duration: float) -> dict[str, Any]:
    good = [row for row in rows if row["status"] == "ok"]
    prompt = sum(row["prompt_tokens"] for row in good)
    cached = sum(row["cached_tokens"] for row in good)
    completion = sum(row["completion_tokens"] for row in good)
    return {
        "requests": len(rows),
        "success": len(good),
        "failed": len(rows) - len(good),
        "duration_seconds": duration,
        "throughput_requests_per_second": len(good) / duration if duration else None,
        "throughput_output_tokens_per_second": completion / duration if duration else None,
        "prompt_tokens": prompt,
        "cached_tokens": cached,
        "completion_tokens": completion,
        "token_weighted_cache_hit_rate": cached / prompt if prompt else None,
        **{
            key: metric([row[key] for row in good if row[key] is not None])
            for key in ("cache_hit_rate", "ttft_ms", "e2e_ms", "queue_delay_ms")
        },
    }


