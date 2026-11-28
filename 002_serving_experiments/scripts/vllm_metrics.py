"""Read vLLM gauges and block eviction counters from Prometheus metrics."""

from __future__ import annotations

import re
from urllib.request import urlopen

GAUGES = [
    "vllm:num_requests_running",
    "vllm:num_requests_waiting",
    "vllm:kv_cache_usage_perc",
    "vllm:num_preemptions_total",
]


def _metrics_body(port):
    with urlopen(f"http://127.0.0.1:{port}/metrics", timeout=10) as response:
        return response.read().decode("utf-8")


def fetch_cache_block_size(port):
    sizes = {
        int(match.group(1))
        for line in _metrics_body(port).splitlines()
        if line.startswith("vllm:cache_config_info{")
        and (match := re.search(r'(?:[{,])block_size="([1-9][0-9]*)"(?:[,}])', line))
    }
    if len(sizes) > 1:
        raise ValueError(f"vLLM reported multiple cache block sizes: {sorted(sizes)}")
    return next(iter(sizes), None)


def fetch_server_gauges(port):
    values = dict.fromkeys(GAUGES, 0.0)
    seen = set()
    for line in _metrics_body(port).splitlines():
        for name in GAUGES:
            if line.startswith((name + "{", name + " ")):
                values[name] += float(line.rsplit(" ", 1)[1])
                seen.add(name)
    assert set(GAUGES[:3]) <= seen
    return values


def summarize_samples(samples):
    return dict(
        max_server_running=max(s["server"][GAUGES[0]] for s in samples),
        max_server_waiting=max(s["server"][GAUGES[1]] for s in samples),
        max_active_kv_fraction=max(s["server"][GAUGES[2]] for s in samples),
        sampled_mean_server_running=sum(s["server"][GAUGES[0]] for s in samples)
        / len(samples),
        apps={
            app: dict(
                max_thinking_sessions=max(s["apps"][app]["thinking"] for s in samples),
                max_thinking_footprint_blocks_upper_bound=max(
                    s["apps"][app]["thinking_footprint_blocks_upper_bound"]
                    for s in samples
                ),
            )
            for app in ("chat", "agent")
        },
        metric_samples=len(samples),
    )


def parse_evictions(body: str, policy: str) -> dict[str, int]:
    name = "vllm:kv_cache_evictions_total"
    if f"# TYPE {name} counter" not in body.splitlines():
        raise ValueError("vLLM /metrics has no cache eviction counter")
    totals = {"lru": 0, policy: 0}
    for line in body.splitlines():
        if not line.startswith(name + "{"):
            continue
        labels, value = line[len(name) + 1 :].split("}", 1)
        selection = re.search(r'(?:^|,)selection="([a-z][a-z0-9_-]*)"(?:,|$)', labels)
        if selection is None:
            raise ValueError("cache eviction counter has no selection label")
        key = selection.group(1)
        totals[key] = totals.get(key, 0) + int(float(value.split()[0]))
    return totals


def fetch_evictions(port: int, policy: str) -> dict[str, int]:
    return parse_evictions(_metrics_body(port), policy)
