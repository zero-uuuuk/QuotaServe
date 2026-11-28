"""Streaming HTTP measurements and paired summaries for session replay."""

from __future__ import annotations

import json
import math
import statistics
import time
from urllib.request import Request, urlopen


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
        "model": "quotaserve",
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


def compare(records, baseline="lru"):
    """Summarize each policy and compare every candidate with one baseline."""
    result = {}
    for app in ("all", "chat", "agent"):
        values = {
            policy: summarize([r for r in rows if app == "all" or r["app"] == app])
            for policy, rows in records.items()
        }
        base = values[baseline]
        gains = {
            policy: dict(
                ttft_reduction_pct=100
                * (1 - value["ttft_ms_mean"] / base["ttft_ms_mean"]),
                hit_gain_pp=100 * (value["cache_hit_rate"] - base["cache_hit_rate"]),
            )
            for policy, value in values.items()
            if policy != baseline
        }
        result[app] = dict(**values, versus_baseline=gains)
        # Preserve the two-policy saved-result interface.
        if baseline == "lru" and "quotaserve" in gains:
            result[app].update(gains["quotaserve"])
    return result
