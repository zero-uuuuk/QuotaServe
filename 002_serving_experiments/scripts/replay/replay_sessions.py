"""Replay concurrent sessions and collect server metrics."""

import asyncio
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import math
import time

from experiment_config import THINK_SECONDS
from vllm_metrics import fetch_server_gauges

from .vllm_client import complete

PORT = 8146


async def replay(rows, policy, output, *, block_size):
    sessions = defaultdict(list)
    for row in rows:
        sessions[row["app"], row["session"]].append(row)
    asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=len(sessions) + 4)
    )
    states = {key: "not_started" for key in sessions}
    footprint = {key: 0 for key in sessions}
    completed_requests = 0
    sample_count = 0
    start = time.perf_counter()
    done = False

    async def monitor():
        nonlocal sample_count
        with output.with_suffix(".metrics.jsonl").open("w") as file:
            while not done:
                try:
                    values = await asyncio.to_thread(fetch_server_gauges, PORT)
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
                    file.write(json.dumps(sample) + "\n")
                    file.flush()
                    sample_count += 1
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
        nonlocal completed_requests
        think_seconds = THINK_SECONDS[key[0]]
        await asyncio.sleep(
            max(0, start + requests[0]["session_start_s"] - time.perf_counter())
        )
        end = None
        for index, row in enumerate(requests):
            if end is not None:
                await asyncio.sleep(
                    max(0, end + think_seconds - time.perf_counter())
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
                session_id=row["session"],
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
                assert record["actual_think_s"] >= think_seconds - 0.001
            file.write(json.dumps(record) + "\n")
            file.flush()
            completed_requests += 1
            footprint[key] = math.ceil(
                (record["prompt_tokens"] + record["completion_tokens"]) / block_size
            )
            states[key] = "thinking" if index + 1 < len(requests) else "finished"
            end = finished
            if completed_requests % 10 == 0:
                print(
                    output.name,
                    policy,
                    completed_requests,
                    "/",
                    len(rows),
                    "elapsed",
                    round(end - start),
                    flush=True,
                )

    monitor_task = asyncio.create_task(monitor())
    try:
        with output.with_suffix(".requests.jsonl").open("w") as file:
            await asyncio.gather(*(session(k, r, file) for k, r in sessions.items()))
    finally:
        done = True
        await monitor_task
    elapsed = time.perf_counter() - start
    assert completed_requests == len(rows) and sample_count
    return elapsed
