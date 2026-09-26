"""Schedule sessions and measure streamed vLLM requests."""

from __future__ import annotations

import asyncio
import json
import random
from pathlib import Path
from typing import Any

import aiohttp
from tqdm import tqdm


def make_schedule(
    sessions: dict[str, list[list[dict[str, Any]]]],
    selected: list[str],
    workload_config: dict[str, Any],
    seed: int,
) -> list[tuple[float, str, list[dict[str, Any]]]]:
    """Use an independent RNG for each application's session arrivals."""
    schedule = []
    for app_index, workload in enumerate(sorted(workload_config)):
        if workload not in selected:
            continue
        app_sessions = sessions.get(workload, [])
        if not app_sessions:
            raise ValueError(f"no sessions for {workload}")
        qps = float(workload_config[workload]["qps"])
        think = float(workload_config[workload]["think_seconds"])
        if qps <= 0 or think < 0:
            raise ValueError(f"invalid qps/think_seconds for {workload}")
        request_count = sum(len(group) for group in app_sessions)
        session_rate = qps * len(app_sessions) / request_count
        rng = random.Random(seed + app_index)
        arrival = 0.0
        for group in app_sessions:
            schedule.append((arrival, workload, group))
            arrival += rng.expovariate(session_rate)
    schedule.sort(key=lambda item: (item[0], item[1]))
    return schedule


async def send_request(
    http: aiohttp.ClientSession,
    record: dict[str, Any],
    config: dict[str, Any],
    scheduled_at: float,
    sent_at: float,
    run_started: float,
) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    client = config["client"]
    payload = {
        "model": config["tokenizer"]["name"],
        "messages": record["messages"],
        "max_tokens": max(1, int(record["output_token_len"])),
        "ignore_eos": True,
        "temperature": 0.0,
        "stream": True,
        "stream_options": {"include_usage": True},
        "return_token_ids": True,
        "vllm_xargs": {"application_id": record["workload"]},
    }
    prompt_tokens = completion_tokens = cached_tokens = ttft_ms = None
    error = None
    try:
        async with http.post(client["url"], json=payload) as response:
            if response.status != 200:
                error = f"HTTP {response.status}: {(await response.text())[:200]}"
            else:
                async for raw_line in response.content:
                    line = raw_line.decode("utf-8").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    if "error" in chunk:
                        error = str(chunk["error"])[:200]
                        break
                    if ttft_ms is None and any(
                        choice.get("token_ids")
                        or choice.get("delta", {}).get("content")
                        for choice in chunk.get("choices", [])
                    ):
                        ttft_ms = (loop.time() - run_started - sent_at) * 1000
                    usage = chunk.get("usage")
                    if usage:
                        prompt_tokens = usage.get("prompt_tokens")
                        completion_tokens = usage.get("completion_tokens")
                        details = usage.get("prompt_tokens_details") or {}
                        cached_tokens = details.get(
                            "cached_tokens", usage.get("num_cached_tokens", 0)
                        )
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
        error = f"{type(exc).__name__}: {exc}"

    if error is None and (prompt_tokens is None or completion_tokens is None):
        error = "stream ended without usage"
    completed_at = loop.time() - run_started
    if prompt_tokens is not None and cached_tokens is not None:
        cached_tokens = max(0, min(int(cached_tokens), int(prompt_tokens)))
    return {
        "workload": record["workload"],
        "request_id": record["request_id"],
        "group_id": record["group_id"],
        "step_id": record["step_id"],
        "tokenizer_prompt_tokens": record["prompt_token_len"],
        "target_output_tokens": payload["max_tokens"],
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cached_tokens": cached_tokens,
        "cache_hit_rate": (
            cached_tokens / prompt_tokens if prompt_tokens else None
        ) if cached_tokens is not None else None,
        "ttft_ms": ttft_ms,
        "e2e_ms": (completed_at - sent_at) * 1000,
        "scheduled_at": scheduled_at,
        "sent_at": sent_at,
        "completed_at": completed_at,
        "queue_delay_ms": (sent_at - scheduled_at) * 1000,
        "status": "error" if error else "ok",
        "error": error,
    }


async def run(
    schedule: list[tuple[float, str, list[dict[str, Any]]]],
    config: dict[str, Any],
    result_path: Path,
) -> tuple[list[dict[str, Any]], float]:
    loop = asyncio.get_running_loop()
    run_started = loop.time()
    client = config["client"]
    semaphore = asyncio.Semaphore(int(client["max_concurrency"]))
    results: list[dict[str, Any]] = []

    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=float(client["timeout_seconds"])),
        connector=aiohttp.TCPConnector(limit=int(client["max_concurrency"])),
    ) as http:
        with result_path.open("w", encoding="utf-8") as output, tqdm(
            total=sum(len(records) for _, _, records in schedule), desc="vllm"
        ) as progress:
            async def run_session(
                arrival: float, workload: str, records: list[dict[str, Any]]
            ) -> None:
                await asyncio.sleep(max(0.0, run_started + arrival - loop.time()))
                scheduled_at = arrival
                for record in records:
                    await asyncio.sleep(max(0.0, run_started + scheduled_at - loop.time()))
                    async with semaphore:
                        sent_at = loop.time() - run_started
                        row = await send_request(
                            http, record, config, scheduled_at,
                            sent_at, run_started,
                        )
                    results.append(row)
                    output.write(json.dumps(row, ensure_ascii=False) + "\n")
                    output.flush()
                    progress.update()
                    scheduled_at = row["completed_at"] + float(
                        config["traffic"][workload]["think_seconds"]
                    )

            await asyncio.gather(
                *(run_session(arrival, app, records) for arrival, app, records in schedule)
            )
    return results, loop.time() - run_started
