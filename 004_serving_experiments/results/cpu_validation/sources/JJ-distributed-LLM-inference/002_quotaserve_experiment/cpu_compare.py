"""Streaming HTTP measurements and paired summaries for CPU dialogue replay."""

from __future__ import annotations

import json
import math
import random
import statistics
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
VLLM = ROOT.parent.parent / "vllm"


def request_json(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    with urlopen(
        Request(url, data=data, headers={"Content-Type": "application/json"}),
        timeout=120,
    ) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def complete(port, app, tokens, max_tokens=1, timeout=120, session_id=None):
    body = {
        "model": "quotaserve-cpu",
        "prompt": tokens,
        "max_tokens": max_tokens,
        "temperature": 0,
        "ignore_eos": True,
        "return_token_ids": True,
        "stream": True,
        "stream_options": {"include_usage": True},
        "vllm_xargs": {"application_id": app},
    }
    if session_id is not None:
        body["vllm_xargs"]["session_id"] = session_id
    start = time.perf_counter()
    ttft = None
    usage = None
    output = ""
    output_token_ids = []
    with urlopen(
        Request(
            f"http://127.0.0.1:{port}/v1/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        ),
        timeout=timeout,
    ) as response:
        for line in response:
            if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                continue
            event = json.loads(line[6:])
            if "error" in event:
                raise RuntimeError(event)
            for choice in event.get("choices", []):
                token_ids = choice.get("token_ids") or []
                if token_ids and ttft is None:
                    ttft = (time.perf_counter() - start) * 1000
                output_token_ids.extend(token_ids)
                output += choice.get("text", "")
            if event.get("usage"):
                usage = event["usage"]
    if (
        ttft is None
        or usage is None
        or usage.get("completion_tokens") != max_tokens
        or len(output_token_ids) != max_tokens
    ):
        raise RuntimeError(f"Missing first token/usage: {usage}, output={output!r}")
    # This vLLM completion endpoint omits details when cached_tokens == 0.
    # Startup verifies a repeated prompt reports a real nonzero hit.
    details = usage.get("prompt_tokens_details") or {"cached_tokens": 0}
    if usage["prompt_tokens"] != len(tokens):
        raise RuntimeError("Tokenized input length changed")
    return {
        "app": app,
        "ttft_ms": ttft,
        "prompt_tokens": len(tokens),
        "cached_tokens": details["cached_tokens"],
        "completion_tokens": usage["completion_tokens"],
        "output": output,
        "output_token_ids": output_token_ids,
        "e2e_ms": (time.perf_counter() - start) * 1000,
    }


def quantile(values, q):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def summarize(rows):
    return {
        "requests": len(rows),
        "cache_hit_rate": sum(r["cached_tokens"] for r in rows)
        / sum(r["prompt_tokens"] for r in rows),
        "ttft_ms_mean": statistics.mean(r["ttft_ms"] for r in rows),
        "ttft_ms_p50": statistics.median(r["ttft_ms"] for r in rows),
        "ttft_ms_p95": quantile([r["ttft_ms"] for r in rows], 0.95),
    }


def bootstrap_ci(values):
    rng = random.Random(765)
    means = [statistics.mean(rng.choices(values, k=len(values))) for _ in range(10000)]
    return [quantile(means, 0.025), quantile(means, 0.975)]


def compare(records):
    result = {}
    for case in sorted({r["case"] for r in records}):
        result[case] = {}
        for app in ["all", "chat", "agent"]:
            rows = [
                r
                for r in records
                if r["case"] == case and (app == "all" or r["app"] == app)
            ]
            by_policy = {
                p: summarize([r for r in rows if r["policy"] == p])
                for p in ["lru", "quotaserve"]
            }
            differences = []
            for trial in sorted({r["trial"] for r in rows}):
                means = {
                    p: statistics.mean(
                        r["ttft_ms"]
                        for r in rows
                        if r["trial"] == trial and r["policy"] == p
                    )
                    for p in by_policy
                }
                differences.append(means["lru"] - means["quotaserve"])
            low, high = bootstrap_ci(differences)
            by_policy["paired_mean_ttft_saved_ms_95ci"] = [low, high]
            by_policy["paired_mean_ttft_saved_ms"] = differences
            by_policy["hit_rate_gain_pp"] = 100 * (
                by_policy["quotaserve"]["cache_hit_rate"]
                - by_policy["lru"]["cache_hit_rate"]
            )
            by_policy["paired_trials"] = len(differences)
            by_policy["confirmed_improvement"] = (
                len(differences) >= 3 and low > 0 and by_policy["hit_rate_gain_pp"] > 0
            )
            result[case][app] = by_policy
    return result
