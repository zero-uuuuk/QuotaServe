"""Prepare a fresh mixed workload and run one vLLM policy condition."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from scripts.benchmark import make_schedule, run
from scripts.summary import summarize
from scripts.workload import load_workloads, prepare_workloads


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.yaml"))
    parser.add_argument("--prepare", action="store_true", help="Build 002's workload from source datasets")
    parser.add_argument("--scenario", default="chat_agent")
    parser.add_argument("--policy", help="Result label only; configure the server separately")
    parser.add_argument("--server-revision", default="unrecorded")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--result-info-file", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()

    config_path = args.config.expanduser().resolve()
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    workload_path = (config_path.parent / config["workload_output"]).resolve()
    if args.prepare:
        if args.policy or args.dry_run:
            parser.error("--prepare cannot be combined with --policy or --dry-run")
        counts = prepare_workloads(config, workload_path)
        print(f"prepared {workload_path}: {counts}")
        print(f"sha256={hashlib.sha256(workload_path.read_bytes()).hexdigest()}")
        return
    if not args.policy:
        parser.error("--policy is required unless --prepare is used")
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", args.policy):
        parser.error("--policy must be a lowercase name")
    if args.scenario not in config["scenarios"]:
        parser.error(f"unknown scenario {args.scenario!r}; choose from {list(config['scenarios'])}")
    if not workload_path.exists():
        parser.error(f"workload missing: {workload_path}; run --prepare first")
    selected = config["scenarios"][args.scenario]
    if any(app not in config["traffic"] for app in selected):
        parser.error("scenario references an unconfigured workload")

    sessions = load_workloads(workload_path)
    schedule = make_schedule(sessions, selected, config["traffic"], int(config["schedule"]["seed"]))
    counts = {app: sum(len(group) for _, name, group in schedule if name == app)
              for app in selected}
    print(f"scenario={args.scenario} policy={args.policy} requests={counts} sessions={len(schedule)}")
    if args.dry_run:
        print(f"last session arrival={schedule[-1][0]:.2f}s; no requests sent")
        return

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    result_dir = (config_path.parent / config["output_dir"] / args.policy /
                  args.scenario / run_id).resolve()
    result_dir.mkdir(parents=True, exist_ok=False)
    manifest = {
        "status": "running",
        "policy_label": args.policy,
        "scenario": args.scenario,
        "server_revision": args.server_revision,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "workload_file": str(workload_path),
        "workload_sha256": hashlib.sha256(workload_path.read_bytes()).hexdigest(),
        "config": config,
        "requests_by_workload": counts,
        "identity_field": "vllm_xargs.application_id",
        "cache_salt": "derived by the vLLM server from application_id",
    }
    manifest_path = result_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"results: {result_dir}")
    rows, duration = asyncio.run(run(schedule, config, result_dir / "requests.jsonl"))
    summary = {
        "overall": summarize(rows, duration),
        "by_workload": {
            app: summarize([row for row in rows if row["workload"] == app], duration)
            for app in selected
        },
    }
    (result_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    failed = summary["overall"]["failed"]
    manifest["status"] = "complete" if failed == 0 else "complete_with_errors"
    manifest["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.result_info_file:
        args.result_info_file.write_text(
            json.dumps(
                {
                    "summary": str(result_dir / "summary.json"),
                    "server_url": config["client"]["url"],
                    "policy": args.policy,
                }
            ),
            encoding="utf-8",
        )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["overall"]["success"] and summary["overall"]["cached_tokens"] == 0:
        print("warning: no cached tokens observed; check prefix-cache metrics", file=sys.stderr)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
