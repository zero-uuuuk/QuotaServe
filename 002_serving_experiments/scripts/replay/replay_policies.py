"""Replay the same workload for each requested vLLM eviction policy."""

import argparse
import ast
import asyncio
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from experiment_config import (
    DEFAULT_BLOCK_SIZE,
    DEFAULT_REPLAY_INPUT,
    VLLM_CONFIG,
    WORKSPACE,
    configured_block_size,
    digest,
    load_replay_input,
    load_yaml,
)
from vllm_metrics import fetch_cache_block_size, fetch_evictions

from .replay_sessions import PORT, replay
from .vllm_server import VLLM, serve

DEFAULT_POLICIES = ("lru", "lfu", "fifo", "quotaserve")
SUPPORTED_POLICIES = DEFAULT_POLICIES + (
    "unicache",
    "quotaserve_active_only",
    "quotaserve_no_reuse",
)


def engine_git_metadata():
    if not (VLLM / ".git").exists():
        return {}
    try:
        status = subprocess.check_output(
            ["git", "--no-optional-locks", "-C", str(VLLM), "status", "--porcelain=v2", "--branch"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).splitlines()
    except (OSError, subprocess.CalledProcessError):
        return {}
    for line in status:
        if line.startswith("# branch.oid ") and not line.endswith("(initial)"):
            return {
                "engine_revision": line.split()[-1],
                "engine_dirty": any(not entry.startswith("# ") for entry in status),
            }
    return {}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=VLLM_CONFIG)
    parser.add_argument("--case", type=Path, help="Evaluation YAML with replay policies")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--repeats", type=int)
    parser.add_argument("--policies", nargs="+", choices=SUPPORTED_POLICIES)
    parser.add_argument("--trace", type=Path, default=DEFAULT_REPLAY_INPUT)
    parser.add_argument(
        "--turns", type=int, help="Replay only the first N turns of every session"
    )
    args = parser.parse_args(argv)

    case = load_yaml(args.case) if args.case else {}
    repeats = args.repeats if args.repeats is not None else case.get("repeats", 1)
    policies = args.policies or case.get("policies", DEFAULT_POLICIES)
    if type(repeats) is not int or repeats < 1:
        parser.error("The repeat count must be a positive integer")
    if (
        not policies
        or not set(policies).issubset(SUPPORTED_POLICIES)
        or len(set(policies)) != len(policies)
    ):
        parser.error("Select distinct supported replay policies")
    root = args.output.resolve()
    if root.exists():
        parser.error(f"Output path already exists: {root}")
    rows, trace_hash = load_replay_input(args.trace)
    sessions = len({(row["app"], row["session"]) for row in rows})
    turns = sorted({row["turn"] for row in rows})
    if args.turns is not None:
        assert 1 <= args.turns <= len(turns)
        turns = turns[: args.turns]
        rows = [row for row in rows if row["turn"] in turns]
    assert sessions and len(rows) == len(turns) * sessions

    plan = load_yaml(args.config)
    if plan.get("model_sha256"):
        weights = WORKSPACE / plan["model"] / "model.safetensors"
        assert digest(weights) == plan["model_sha256"]
    if args.limit is not None:
        plan["max_num_seqs"] = args.limit
    assert plan["max_num_seqs"] > 0
    block_size_option = configured_block_size(plan["server_args"])
    engine = engine_git_metadata()

    root.mkdir(parents=True, exist_ok=False)
    trace = root / "trace.json"
    if args.turns is not None:
        trace.write_text(json.dumps(rows, indent=2))
    elif args.trace.resolve() != DEFAULT_REPLAY_INPUT:
        shutil.copyfile(args.trace, trace)
    if trace.exists():
        trace_hash = digest(trace)

    measurements = []
    settings = {}
    logs = []
    for repeat in range(repeats):
        for policy in policies if repeat % 2 == 0 else reversed(policies):
            name = policy if repeats == 1 else f"r{repeat}_{policy}"
            prefix = root / name
            log_path = prefix.with_suffix(".server.log")
            logs.append(log_path)
            with serve(policy, plan, PORT, log_path) as applied:
                if settings.setdefault(policy, applied) != applied:
                    raise RuntimeError(f"Engine changed settings for policy {policy!r}")
                block_size = block_size_option or fetch_cache_block_size(PORT) or DEFAULT_BLOCK_SIZE
                before = fetch_evictions(PORT, policy)
                elapsed = asyncio.run(replay(rows, policy, prefix, block_size=block_size))
                time.sleep(6)
                after = fetch_evictions(PORT, policy)
                evictions = {
                    key: after.get(key, 0) - before.get(key, 0)
                    for key in after.keys() | before.keys()
                }
                assert all(value >= 0 for value in evictions.values())
                if policy.startswith("quotaserve"):
                    counts = [
                        ast.literal_eval(value)
                        for value in re.findall(
                            r"sessions=(\{[^\n]*?\}) blocks=", log_path.read_text()
                        )
                    ]
                    assert counts, "Session-aware policy was not observed in server logs"
                    assert 1 < max(sum(count.values()) for count in counts) <= sessions
                    assert all(
                        max(count.get(app, 0) for count in counts) > 1
                        for app in ("chat", "agent")
                    )
                measurements.append(
                    dict(
                        repeat=repeat,
                        policy=policy,
                        elapsed_s=elapsed,
                        evictions=evictions,
                        input_sha256=trace_hash,
                        block_size=block_size,
                        settings=applied,
                        gpu={
                            key: plan[key]
                            for key in ("model_revision", "max_num_seqs", "server_args")
                            if key in plan
                        },
                        **engine,
                    )
                )
                print("COMPLETE", repeat, policy, flush=True)

    temporary = root / "run_metrics.jsonl.tmp"
    with temporary.open("w") as file:
        for measurement in measurements:
            file.write(json.dumps(measurement) + "\n")
    temporary.replace(root / "run_metrics.jsonl")
    for log in logs:
        log.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
