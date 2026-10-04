"""Replay original conversations on local CPU vLLM with paired cache policies."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import random
import signal
import statistics
import subprocess
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError

from cpu_compare import VLLM, compare, complete, request_json, summarize
from scripts.metrics import fetch_evictions

ROOT = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(source, model, destination):
    from transformers import AutoTokenizer

    destination.mkdir(parents=True, exist_ok=False)
    tokenizer = AutoTokenizer.from_pretrained(model, local_files_only=True)
    assert tokenizer.chat_template, "Use a model with its own chat template"
    groups = defaultdict(list)
    for line in source.read_text().splitlines():
        row = json.loads(line)
        if row["workload"] in ("chat", "agent"):
            groups[row["workload"], row["group_id"]].append(row)
    eligible = {"chat": [], "agent": []}
    rejected = []
    for (app, session), rows in sorted(groups.items()):
        rows = sorted(rows, key=lambda row: row["step_id"])
        if len(rows) < 10:
            continue
        converted = []
        for row in rows[:10]:
            tokens = tokenizer.apply_chat_template(
                row["messages"],
                tokenize=True,
                add_generation_prompt=True,
                return_dict=False,
            )
            assert isinstance(tokens, list) and all(isinstance(t, int) for t in tokens)
            target = max(
                1, len(tokenizer.encode(row["output_text"], add_special_tokens=False))
            )
            converted.append(
                {
                    "app": app,
                    "session": session,
                    "request_id": row["request_id"],
                    "turn": len(converted),
                    "messages": row["messages"],
                    "reference_output": row["output_text"],
                    "tokens": tokens,
                    "max_tokens": target,
                }
            )
        if max(len(r["tokens"]) + r["max_tokens"] for r in converted) > 8192:
            rejected.append([app, session])
        else:
            eligible[app].append(converted)
    # Three disjoint samples fixed before any performance measurements.
    for app in eligible:
        random.Random(42 + (app == "agent")).shuffle(eligible[app])
        assert len(eligible[app]) >= 3 * (10 if app == "chat" else 20)
    traces = []
    for trial in range(3):
        workload = []
        for app, count, rate in [("chat", 10, 0.05), ("agent", 20, 0.10)]:
            rng = random.Random(4200 + trial * 2 + (app == "agent"))
            arrival = 0.0 if app == "chat" else 0.5
            for session in eligible[app][trial * count : (trial + 1) * count]:
                workload.extend({**row, "session_start_s": arrival} for row in session)
                arrival += rng.expovariate(rate)
        traces.append(workload)
        (destination / f"trace_{trial}.json").write_text(
            json.dumps(workload, ensure_ascii=False)
        )
    # Size from sample 0 only; hold-out samples do not select policy or capacity.
    last = [r for r in traces[0] if r["turn"] == 9]
    final_footprint = sum(
        math.ceil((len(r["tokens"]) + r["max_tokens"]) / 16) for r in last
    )
    max_context = max(len(r["tokens"]) + r["max_tokens"] for r in traces[0])
    capacity = max(512, 64 * math.ceil(0.5 * final_footprint / 64))
    plan = {
        "source": str(source.resolve()),
        "source_sha256": digest(source),
        "model": str(model.resolve()),
        "model_sha256": digest(model / "model.safetensors"),
        "eligible_sessions": {app: len(v) for app, v in eligible.items()},
        "excluded_context_above_8192": rejected,
        "sampling": "seed 42 for Chat, 43 for Agent; shuffled disjoint slices",
        "sessions_per_trial": {"chat": 10, "agent": 20},
        "requests_per_session": 10,
        "think_seconds": {"chat": 20, "agent": 1},
        "session_arrival_rates_per_second": {"chat": 0.05, "agent": 0.10},
        "usable_blocks": capacity,
        "physical_blocks": capacity + 1,
        "block_size": 16,
        "max_model_len": 8192,
        "max_num_seqs": 4,
        "capacity_rule": (
            "max(512, round_up_64(0.5 * sum(sample0 final session footprint)))"
        ),
        "sample0_final_footprint_blocks": final_footprint,
        "sample0_max_input_plus_output": max_context,
        "trace_sha256": {
            str(i): digest(destination / f"trace_{i}.json") for i in range(3)
        },
        "format": (
            "model native chat template; original messages/reference continuations; "
            "no markers or padding"
        ),
        "output": (
            "retokenized reference output length, ignore_eos; "
            "generated text not fed to next turn"
        ),
    }
    (destination / "plan.json").write_text(json.dumps(plan, indent=2))
    print(json.dumps(plan, indent=2), flush=True)
    for trial, rows in enumerate(traces):
        for app in ("chat", "agent"):
            r = [x for x in rows if x["app"] == app]
            print(
                trial,
                app,
                "input_mean",
                statistics.mean(len(x["tokens"]) for x in r),
                "output_mean",
                statistics.mean(x["max_tokens"] for x in r),
                "max_context",
                max(len(x["tokens"]) + x["max_tokens"] for x in r),
                flush=True,
            )


@contextmanager
def serve(policy, plan, port, log_path):
    command = [
        str(VLLM / ".venv/bin/python"),
        "-m",
        "vllm.entrypoints.openai.api_server",
        "--model",
        plan["model"],
        "--served-model-name",
        "quotaserve-cpu",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--dtype",
        "float32",
        "--kv-cache-memory-bytes",
        "2147483648",
        "--max-model-len",
        "8192",
        "--num-gpu-blocks-override",
        str(plan["physical_blocks"]),
        "--block-size",
        "16",
        "--max-num-seqs",
        str(plan["max_num_seqs"]),
        "--max-num-batched-tokens",
        "1024",
        "--enforce-eager",
        "--distributed-executor-backend",
        "mp",
        "--enable-prefix-caching",
        "--enable-prompt-tokens-details",
        "--no-enable-log-requests",
    ]
    env = {
        **os.environ,
        "OMP_NUM_THREADS": "4",
        "VLLM_CPU_OMP_THREADS_BIND": "0-3",
        "VLLM_CPU_KVCACHE_SPACE": "2",
        "VLLM_SERVER_DEV_MODE": "1",
        "HF_HUB_OFFLINE": "1",
        "EVICTION_POLICY": policy,
        "QUOTASERVE_APPS": '["chat","agent"]',
    }
    with log_path.open("w") as log:
        process = subprocess.Popen(
            command,
            cwd=VLLM,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 240
            while True:
                if process.poll() is not None:
                    raise RuntimeError(f"Server failed: {log_path}")
                try:
                    request_json(f"http://127.0.0.1:{port}/health")
                    break
                except (URLError, TimeoutError) as error:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Server startup timeout") from error
                    time.sleep(1)
            warmup = None
            for _ in range(3):
                warmup = complete(port, "chat", [100] * 513, max_tokens=32, timeout=900)
            assert warmup["cached_tokens"] >= 512, warmup
            time.sleep(6)
            request_json(f"http://127.0.0.1:{port}/reset_prefix_cache", {})
            print("ready", policy, "warmup_e2e_ms", warmup["e2e_ms"], flush=True)
            yield command
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


async def replay(port, workload, record):
    start = time.perf_counter()
    sessions = defaultdict(list)
    for row in workload:
        sessions[row["app"], row["session"]].append(row)

    async def session(rows):
        await asyncio.sleep(
            max(0, start + rows[0]["session_start_s"] - time.perf_counter())
        )
        previous_end = None
        for row in rows:
            if previous_end is not None:
                gap = 20 if row["app"] == "chat" else 1
                await asyncio.sleep(max(0, previous_end + gap - time.perf_counter()))
            sent = time.perf_counter()
            measured = await asyncio.to_thread(
                complete, port, row["app"], row["tokens"], row["max_tokens"], 900
            )
            ended = time.perf_counter()
            record(
                {
                    **measured,
                    "session": row["session"],
                    "request_id": row["request_id"],
                    "turn": row["turn"],
                    "max_tokens": row["max_tokens"],
                    "sent_at_s": sent - start,
                    "completed_at_s": ended - start,
                    "actual_think_s": None
                    if previous_end is None
                    else sent - previous_end,
                }
            )
            previous_end = ended

    await asyncio.gather(*(session(rows) for rows in sessions.values()))
    return time.perf_counter() - start


def validate(rows, traces, trials, policies=("lru", "quotaserve")):
    assert len(rows) == len(trials) * 300 * len(policies)
    pairs = defaultdict(dict)
    for row in rows:
        key = row["trial"], row["app"], row["session"], row["turn"]
        assert row["policy"] not in pairs[key]
        pairs[key][row["policy"]] = row
        original = next(
            r
            for r in traces[row["trial"]]
            if r["request_id"] == row["request_id"] and r["app"] == row["app"]
        )
        assert row["prompt_tokens"] == len(original["tokens"])
        assert (
            row["completion_tokens"]
            == original["max_tokens"]
            == len(row["output_token_ids"])
        )
        assert 0 <= row["cached_tokens"] <= row["prompt_tokens"]
        assert math.isfinite(row["ttft_ms"]) and row["ttft_ms"] > 0
        if row["actual_think_s"] is not None:
            assert row["actual_think_s"] >= (20 if row["app"] == "chat" else 1) - 0.001
    mismatches = 0
    for pair in pairs.values():
        assert set(pair) == set(policies)
        if len(policies) == 2:
            assert pair["lru"]["workload_sha256"] == pair["quotaserve"]["workload_sha256"]
            mismatches += (
                pair["lru"]["output_token_ids"] != pair["quotaserve"]["output_token_ids"]
            )
    return {
        "requests_per_policy": len(pairs),
        "policies": list(policies),
        "output_token_mismatches": mismatches if len(policies) == 2 else None,
        "input_lengths_output_lengths_and_gaps_verified": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--model", type=Path)
    parser.add_argument(
        "--source",
        type=Path,
        default=ROOT.parent
        / "001_workload_analysis/workloads/tokenized_workloads.jsonl",
    )
    parser.add_argument("--traces", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--trials", type=int, nargs="+", default=[0])
    parser.add_argument("--port", type=int, default=8120)
    parser.add_argument(
        "--policies",
        nargs="+",
        choices=["lru", "quotaserve"],
        default=["lru", "quotaserve"],
    )
    args = parser.parse_args()
    if args.prepare:
        assert args.model is not None
        prepare(args.source, args.model, args.traces)
        return
    assert args.output is not None and len(set(args.trials)) == len(args.trials)
    args.output.mkdir(parents=True, exist_ok=False)
    plan = json.loads((args.traces / "plan.json").read_text())
    traces = {}
    for trial in args.trials:
        path = args.traces / f"trace_{trial}.json"
        assert digest(path) == plan["trace_sha256"][str(trial)]
        traces[trial] = json.loads(path.read_text())
    sources = [Path(__file__), ROOT / "cpu_compare.py", ROOT / "scripts/metrics.py"]
    changed = subprocess.check_output(
        ["git", "diff", "--name-only"], cwd=VLLM, text=True
    ).splitlines()
    sources.extend(
        VLLM / name
        for name in changed
        if name.startswith("vllm/") and name.endswith(".py")
    )
    hashes = {}
    for source in sources:
        name = (
            source.relative_to(VLLM)
            if source.is_relative_to(VLLM)
            else Path("experiment") / source.relative_to(ROOT)
        )
        destination = args.output / "sources" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
        hashes[str(name)] = digest(source)
    manifest = {
        "status": "running",
        "plan": plan,
        "trials": args.trials,
        "policies": args.policies,
        "platform": platform.platform(),
        "source_sha256": hashes,
        "vllm_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=VLLM, text=True
        ).strip(),
        "server_environment": {
            "OMP_NUM_THREADS": 4,
            "VLLM_CPU_OMP_THREADS_BIND": "0-3",
        },
        "runs": [],
    }
    manifest_path = args.output / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))
    records = []
    try:
        with (args.output / "requests.jsonl").open("w") as output:
            for trial in args.trials:
                order = (
                    ["lru", "quotaserve"] if trial % 2 == 0 else ["quotaserve", "lru"]
                )
                for policy in (p for p in order if p in args.policies):
                    with serve(
                        policy,
                        plan,
                        args.port,
                        args.output / f"server_{trial}_{policy}.log",
                    ) as command:
                        before = fetch_evictions(
                            f"http://127.0.0.1:{args.port}", policy
                        )
                        count = 0

                        def record(row, trial=trial, policy=policy):
                            nonlocal count
                            row.update(
                                case="original_dialogue",
                                trial=trial,
                                policy=policy,
                                workload_sha256=plan["trace_sha256"][str(trial)],
                            )
                            records.append(row)
                            output.write(json.dumps(row, ensure_ascii=False) + "\n")
                            output.flush()
                            count += 1
                            if count % 10 == 0:
                                print(
                                    "progress",
                                    trial,
                                    policy,
                                    count,
                                    "of",
                                    len(traces[trial]),
                                    flush=True,
                                )

                        elapsed = asyncio.run(replay(args.port, traces[trial], record))
                        time.sleep(6)
                        after = fetch_evictions(f"http://127.0.0.1:{args.port}", policy)
                        evictions = {
                            k: after.get(k, 0) - before.get(k, 0)
                            for k in after.keys() | before.keys()
                        }
                        assert all(v >= 0 for v in evictions.values())
                        run = {
                            "trial": trial,
                            "policy": policy,
                            "elapsed_s": elapsed,
                            "evictions": evictions,
                            "command": command,
                            "summary": {
                                app: summarize(
                                    [
                                        r
                                        for r in records
                                        if r["trial"] == trial
                                        and r["policy"] == policy
                                        and (app == "all" or r["app"] == app)
                                    ]
                                )
                                for app in ("all", "chat", "agent")
                            },
                        }
                        manifest["runs"].append(run)
                        manifest_path.write_text(json.dumps(manifest, indent=2))
                        print("completed", json.dumps(run), flush=True)
        integrity = validate(records, traces, args.trials, args.policies)
        (args.output / "integrity.json").write_text(json.dumps(integrity, indent=2))
        if len(args.policies) == 2:
            (args.output / "summary.json").write_text(
                json.dumps(compare(records), indent=2)
            )
        manifest["status"] = "complete"
    except BaseException as error:
        manifest["status"] = "failed"
        manifest["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        manifest_path.write_text(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
