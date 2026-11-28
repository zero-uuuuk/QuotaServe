"""Paired vLLM serving with concurrent sessions and fixed replay inputs."""

import argparse
import ast
import asyncio
import json
from pathlib import Path
import re
import shutil
import time

import replay
from client import compare, summarize
from metrics import fetch_evictions
from server import WORKSPACE, VLLM, digest, serve


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--config", type=Path, default=replay.ROOT / "configs/gpu_quotaserve.json"
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument(
        "--policies",
        nargs="+",
        choices=replay.POLICIES,
        default=replay.BASELINE_POLICIES,
    )
    parser.add_argument("--trace", type=Path)
    parser.add_argument(
        "--turns", type=int, help="Replay only the first N turns of every session"
    )
    args = parser.parse_args()
    assert args.repeats > 0
    assert len(set(args.policies)) == len(args.policies), "Duplicate policies"
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    trace = args.trace or replay.ROOT / "workloads/gpu_180sessions_10turns.json"
    rows = json.loads(trace.read_text())
    sessions = len({(r["app"], r["session"]) for r in rows})
    turns = sorted({r["turn"] for r in rows})
    if args.turns is not None:
        assert 1 <= args.turns <= len(turns)
        rows = [r for r in rows if r["turn"] in turns[: args.turns]]
    turns_per_session = len({r["turn"] for r in rows})
    assert len(rows) == turns_per_session * sessions
    plan = json.loads(args.config.read_text())
    model = Path(plan["model"])
    if not model.is_absolute():
        model = WORKSPACE / model
    if plan.get("model_sha256"):
        assert digest(model / "model.safetensors") == plan["model_sha256"]
    plan = {
        **plan,
        "model": str(model),
        "max_num_seqs": args.limit or plan["max_num_seqs"],
    }
    limit = plan["max_num_seqs"]
    assert limit > 0
    if args.turns is None:
        shutil.copyfile(trace, root / "trace.json")
    else:
        replay.save(root / "trace.json", rows)
    manifest = dict(
        status="running",
        started_at=time.time(),
        sessions=sessions,
        max_num_seqs=limit,
        repeats=args.repeats,
        policies=args.policies,
        policy_settings={},
        session_metadata="Same explicit session IDs for both policies; no end-of-session or future-turn information",
        input_sha256=digest(root / "trace.json"),
        trace_source=str(trace.resolve()),
        plan=plan,
        runs=[],
        comparisons=[],
        source_sha256={},
    )
    manifest["workload"] = dict(
        sessions_by_app={
            app: len({r["session"] for r in rows if r["app"] == app})
            for app in ("chat", "agent")
        },
        requests_by_app={
            app: sum(r["app"] == app for r in rows) for app in ("chat", "agent")
        },
        turns_per_session=turns_per_session,
        arrivals="Fixed session start offsets in trace.json; sequential turns after response completion",
        session_start_range_s=[
            min(r["session_start_s"] for r in rows),
            max(r["session_start_s"] for r in rows),
        ],
        think_seconds={"chat": 20, "agent": 1},
        output="Original reference token lengths; generated text not fed to next turn",
    )
    sources = [
        replay.ROOT / "scripts" / name
        for name in ("run.py", "replay.py", "client.py", "server.py", "metrics.py")
    ]
    sources.append(replay.ROOT / "runner.py")
    sources += [
        replay.ROOT / "scripts/prepare_sessions.py",
        replay.ROOT / "scripts/workload_dataset.py",
    ]
    selection = trace.with_suffix(".selection.json")
    if selection.exists():
        (root / "trace_selection.json").write_bytes(selection.read_bytes())
        manifest["trace_selection_sha256"] = digest(root / "trace_selection.json")
    sources += [
        VLLM / path
        for path in (
            "vllm/entrypoints/serve/cache/api_router.py",
            "vllm/v1/request.py",
            "vllm/v1/core/quota_serve.py",
            "vllm/v1/core/unicache.py",
            "vllm/v1/core/eviction_policy.py",
            "vllm/v1/core/block_pool.py",
            "vllm/v1/core/kv_cache_manager.py",
            "vllm/v1/core/single_type_kv_cache_manager.py",
            "vllm/v1/core/sched/scheduler.py",
            "vllm/v1/engine/async_llm.py",
            "vllm/v1/engine/core.py",
            "vllm/v1/engine/core_client.py",
        )
    ]
    # Older engine checkouts embed request observation in scheduler.py.
    observation_source = VLLM / "vllm/v1/core/sched/request_observation.py"
    if observation_source.is_file():
        sources.append(observation_source)
    for src in sources:
        manifest["source_sha256"][str(src)] = digest(src)
    replay.save(root / "manifest.json", manifest)
    try:
        for repeat in range(args.repeats):
            pair = {}
            for policy in args.policies if repeat % 2 == 0 else args.policies[::-1]:
                folder = root / f"r{repeat}_{policy}"
                folder.mkdir()
                with serve(policy, plan, replay.PORT, folder / "server.log") as (
                    command,
                    applied,
                ):
                    previous = manifest["policy_settings"].setdefault(policy, applied)
                    if previous != applied:
                        raise RuntimeError(
                            f"Engine changed settings for policy {policy!r}: "
                            f"{previous!r} -> {applied!r}"
                        )
                    replay.save(root / "manifest.json", manifest)
                    before = fetch_evictions(f"http://127.0.0.1:{replay.PORT}", policy)
                    records, elapsed, observed = asyncio.run(
                        replay.replay(rows, policy, folder, session_ids=True)
                    )
                    time.sleep(6)
                    after = fetch_evictions(f"http://127.0.0.1:{replay.PORT}", policy)
                    evictions = {
                        key: after.get(key, 0) - before.get(key, 0)
                        for key in after.keys() | before.keys()
                    }
                    assert all(value >= 0 for value in evictions.values())
                    log = (folder / "server.log").read_text()
                    counts = [
                        ast.literal_eval(x)
                        for x in re.findall(r"sessions=(\{[^\n]*?\}) blocks=", log)
                    ]
                    quota_lines = [
                        s
                        for s in log.splitlines()
                        if "QuotaServe" in s and "quotas:" in s
                    ]
                    if policy.startswith("quotaserve"):
                        assert counts, (
                            "Session-aware policy was not observed in server logs"
                        )
                        assert 1 < max(sum(c.values()) for c in counts) <= sessions
                        assert all(
                            max(c.get(app, 0) for c in counts) > 1
                            for app in ("chat", "agent")
                        )
                    result = dict(
                        repeat=repeat,
                        policy=policy,
                        elapsed_s=elapsed,
                        summary={
                            app: summarize(
                                [r for r in records if app == "all" or r["app"] == app]
                            )
                            for app in ("all", "chat", "agent")
                        },
                        observed=observed,
                        evictions=evictions,
                        command=command,
                        max_logged_session_counts={
                            app: max((c.get(app, 0) for c in counts), default=0)
                            for app in ("chat", "agent")
                        },
                        final_quota_log_lines=quota_lines[-5:],
                    )
                    replay.save(folder / "summary.json", result)
                    manifest["runs"].append(result)
                    replay.save(root / "manifest.json", manifest)
                    pair[policy] = {
                        (r["app"], r["session"], r["turn"]): r for r in records
                    }
                    print(
                        "COMPLETE",
                        repeat,
                        policy,
                        json.dumps(result["summary"]),
                        flush=True,
                    )
            baseline = "lru" if "lru" in pair else args.policies[0]
            reference = pair[baseline]
            assert all(
                reference.keys() == candidate.keys() for candidate in pair.values()
            )
            comparison = dict(
                repeat=repeat,
                baseline=baseline,
                paired_requests=len(reference),
                output_token_mismatches={
                    policy: sum(
                        reference[k]["output_token_ids"]
                        != records[k]["output_token_ids"]
                        for k in reference
                    )
                    for policy, records in pair.items()
                    if policy != baseline
                },
                apps=compare({p: list(r.values()) for p, r in pair.items()}, baseline),
            )
            manifest["comparisons"].append(comparison)
            replay.save(root / "manifest.json", manifest)
            print("PAIRED", json.dumps(comparison), flush=True)
        manifest["status"] = "complete"
    except BaseException as error:
        manifest["status"] = "failed"
        manifest["error"] = repr(error)
        raise
    finally:
        replay.save(root / "manifest.json", manifest)


if __name__ == "__main__":
    main()
