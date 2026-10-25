"""Replay concurrent sessions and collect server metrics."""

import asyncio
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import math
import time
from pathlib import Path
from urllib.request import urlopen

from client import complete

ROOT = Path(__file__).resolve().parents[1]

PORT = 8146
BASELINE_POLICIES = ["lru", "lfu", "fifo", "quotaserve"]
POLICIES = BASELINE_POLICIES + [
    "unicache",
    "quotaserve_active_only",
    "quotaserve_no_retired",
    "quotaserve_no_reuse",
    "quotaserve_no_retired_active_only",
    "quotaserve_no_retired_no_reuse",
]
GAUGES = [
    "vllm:num_requests_running",
    "vllm:num_requests_waiting",
    "vllm:kv_cache_usage_perc",
    "vllm:num_preemptions_total",
]


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2))
    temporary.replace(path)


def get_metrics():
    with urlopen(f"http://127.0.0.1:{PORT}/metrics", timeout=10) as response:
        body = response.read().decode()
    values = {name: 0.0 for name in GAUGES}
    seen = set()
    for line in body.splitlines():
        for name in GAUGES:
            if line.startswith(name + "{") or line.startswith(name + " "):
                values[name] += float(line.rsplit(" ", 1)[1])
                seen.add(name)
    assert set(GAUGES[:3]) <= seen
    return values


async def replay(rows, policy, output, *, session_ids=False):
    sessions = defaultdict(list)
    for row in rows:
        sessions[row["app"], row["session"]].append(row)
    asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=len(sessions) + 4)
    )
    states = {key: "not_started" for key in sessions}
    footprint = {key: 0 for key in sessions}
    records, samples = [], []
    start = time.perf_counter()
    done = False

    async def monitor():
        with (output / "metrics.jsonl").open("w") as file:
            while not done:
                try:
                    values = await asyncio.to_thread(get_metrics)
                    sample = dict(
                        at_s=time.perf_counter() - start, server=values, apps={}
                    )
                    for app in ("chat", "agent"):
                        keys = [k for k in sessions if k[0] == app]
                        sample["apps"][app] = {
                            status: sum(states[k] == status for k in keys)
                            for status in (
                                "not_started",
                                "inflight",
                                "thinking",
                                "finished",
                            )
                        }
                        sample["apps"][app]["thinking_footprint_blocks_upper_bound"] = (
                            sum(footprint[k] for k in keys if states[k] == "thinking")
                        )
                    samples.append(sample)
                    file.write(json.dumps(sample) + "\n")
                    file.flush()
                except Exception as error:
                    file.write(
                        json.dumps(
                            dict(at_s=time.perf_counter() - start, error=repr(error))
                        )
                        + "\n"
                    )
                    file.flush()
                await asyncio.sleep(1)

    async def session(key, requests, file):
        await asyncio.sleep(
            max(0, start + requests[0]["session_start_s"] - time.perf_counter())
        )
        end = None
        for index, row in enumerate(requests):
            if end is not None:
                await asyncio.sleep(
                    max(0, end + (20 if key[0] == "chat" else 1) - time.perf_counter())
                )
            sent = time.perf_counter()
            states[key] = "inflight"
            measured = await asyncio.to_thread(
                complete,
                PORT,
                row["app"],
                row["tokens"],
                row["max_tokens"],
                1800,
                session_id=row["session"] if session_ids else None,
            )
            finished = time.perf_counter()
            record = dict(
                **measured,
                session=row["session"],
                request_id=row["request_id"],
                turn=row["turn"],
                policy=policy,
                sent_at_s=sent - start,
                completed_at_s=finished - start,
                actual_think_s=None if end is None else sent - end,
            )
            assert record["prompt_tokens"] == len(row["tokens"])
            assert record["completion_tokens"] == row["max_tokens"]
            assert len(record["output_token_ids"]) == row["max_tokens"]
            assert 0 <= record["cached_tokens"] <= record["prompt_tokens"]
            assert math.isfinite(record["ttft_ms"]) and record["ttft_ms"] > 0
            if end is not None:
                assert (
                    record["actual_think_s"] >= (20 if key[0] == "chat" else 1) - 0.001
                )
            records.append(record)
            file.write(json.dumps(record) + "\n")
            file.flush()
            footprint[key] = math.ceil(
                (record["prompt_tokens"] + record["completion_tokens"]) / 16
            )
            states[key] = "thinking" if index + 1 < len(requests) else "finished"
            end = finished
            if len(records) % 10 == 0:
                print(
                    output.name,
                    policy,
                    len(records),
                    "/",
                    len(rows),
                    "elapsed",
                    round(end - start),
                    flush=True,
                )

    monitor_task = asyncio.create_task(monitor())
    try:
        with (output / "requests.jsonl").open("w") as file:
            await asyncio.gather(*(session(k, r, file) for k, r in sessions.items()))
    finally:
        done = True
        await monitor_task
    elapsed = time.perf_counter() - start
    assert len(records) == len(rows) and samples
    observed = dict(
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
    return records, elapsed, observed
