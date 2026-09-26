"""Prepare workloads or run the configured cases against one vLLM policy."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

import yaml

from scripts.benchmark import make_schedule, run
from scripts.metrics import fetch_evictions, write_case_evictions
from scripts.summary import summarize
from scripts.workload import load_workloads, prepare_workloads


def _endpoint(client_url: str, path: str) -> str:
    server = urlsplit(client_url)
    if server.scheme != "http" or server.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("runner requires a local HTTP vLLM server")
    return urlunsplit((server.scheme, server.netloc, path, "", ""))


def _healthy(url: str) -> bool:
    try:
        with urlopen(url, timeout=2) as response:
            return response.status == 200
    except (URLError, TimeoutError):
        return False


def _reset_cache(url: str) -> None:
    # 완료 직후 남은 KV 참조 때문에 409가 나면 잠시 뒤 다시 시도한다.
    for attempt in range(10):
        try:
            with urlopen(Request(url, method="POST"), timeout=30) as response:
                if response.status != 200:
                    raise RuntimeError(
                        f"cache reset returned HTTP {response.status}"
                    )
            return
        except HTTPError as error:
            if error.code != 409 or attempt == 9:
                raise
            time.sleep(1)


def _server_revision(experiment_dir: Path) -> str:
    vllm_dir = experiment_dir.parent.parent / "vllm"
    revision = subprocess.check_output(
        ["git", "-C", str(vllm_dir), "rev-parse", "HEAD"], text=True
    ).strip()
    if subprocess.check_output(
        ["git", "-C", str(vllm_dir), "status", "--porcelain"]
    ):
        revision += "-dirty"
    return revision


def _mark_complete(summary_path: Path) -> None:
    manifest_path = summary_path.with_name("manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["status"] = "complete"
    manifest["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _run_case(
    config_path: Path,
    config: dict[str, Any],
    case: str,
    policy: str,
    server_revision: str,
    dry_run: bool,
) -> Path | None:
    workload_path = (
        config_path.parent / config["workload_dir"] / f"{case}.jsonl"
    ).resolve()
    selected = ["chat", "agent"]
    case_config = config["cases"][case]
    traffic = {
        app: {
            "qps": case_config["qps"][app],
            "think_seconds": config["think_seconds"][app],
        }
        for app in selected
    }

    sessions = load_workloads(workload_path)
    schedule = make_schedule(
        sessions, selected, traffic, int(config["schedule"]["seed"])
    )
    counts = {
        app: sum(len(group) for _, name, group in schedule if name == app)
        for app in selected
    }
    if counts != case_config["counts"]:
        raise ValueError(f"{case}: expected {case_config['counts']}, got {counts}")
    print(
        f"case={case} policy={policy} requests={counts} sessions={len(schedule)}",
        flush=True,
    )
    if dry_run:
        print(f"last session arrival={schedule[-1][0]:.2f}s; no requests sent")
        return None

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    result_dir = (
        config_path.parent / config["output_dir"] / policy / case / run_id
    ).resolve()
    result_dir.mkdir(parents=True, exist_ok=False)
    manifest = {
        "status": "running",
        "policy_label": policy,
        "case": case,
        "server_revision": server_revision,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "workload_file": str(workload_path),
        "workload_sha256": hashlib.sha256(workload_path.read_bytes()).hexdigest(),
        "config": {**config, "traffic": traffic},
        "requests_by_workload": counts,
        "identity_field": "vllm_xargs.application_id",
        "cache_salt": "derived by the vLLM server from application_id",
    }
    manifest_path = result_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"results: {result_dir}")
    rows, duration = asyncio.run(
        run(
            schedule,
            {**config, "traffic": traffic},
            result_dir / "requests.jsonl",
        )
    )
    summary = {
        "overall": summarize(rows, duration),
        "by_workload": {
            app: summarize(
                [row for row in rows if row["workload"] == app], duration
            )
            for app in selected
        },
    }
    summary_path = result_dir / "summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    failed = summary["overall"]["failed"]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["overall"]["success"] and summary["overall"]["cached_tokens"] == 0:
        print(
            "warning: no cached tokens observed; check prefix-cache metrics",
            file=sys.stderr,
        )
    if failed:
        manifest["status"] = "complete_with_errors"
        manifest["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        raise RuntimeError(f"{case}: {failed} requests failed")
    return summary_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path(__file__).with_name("config.yaml")
    )
    parser.add_argument(
        "--prepare", action="store_true", help="Build workloads from source datasets"
    )
    parser.add_argument("--case", help="Run one case instead of all configured cases")
    parser.add_argument("--policy", help="Policy label of the running vLLM server")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    config_path = args.config.expanduser().resolve()
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    workload_dir = (config_path.parent / config["workload_dir"]).resolve()
    if args.prepare:
        if args.policy or args.case or args.dry_run:
            parser.error(
                "--prepare cannot be combined with --policy, --case or --dry-run"
            )
        counts = prepare_workloads(config, workload_dir)
        for case, per_app in counts.items():
            path = workload_dir / f"{case}.jsonl"
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            print(f"prepared {path}: {per_app}, sha256={digest}")
        return

    configured_cases = list(config["cases"])
    if len(configured_cases) != 8:
        raise ValueError(f"expected eight cases, got {len(configured_cases)}")
    if args.case and args.case not in config["cases"]:
        parser.error(f"unknown case {args.case!r}; choose from {configured_cases}")
    cases = [args.case] if args.case else configured_cases
    for case in cases:
        path = workload_dir / f"{case}.jsonl"
        if not path.exists():
            parser.error(f"workload missing: {path}; run --prepare first")

    policy = args.policy or "dry-run"
    if not args.dry_run:
        if not args.policy:
            parser.error("--policy is required when running the experiment")
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", args.policy):
            parser.error("--policy must be a lowercase name")

    client_url = config["client"]["url"]
    reset_url = _endpoint(client_url, "/reset_prefix_cache")
    if args.dry_run:
        revision = "unrecorded"
    else:
        if not _healthy(_endpoint(client_url, "/health")):
            raise RuntimeError(
                "vLLM is not ready; start the server before running the experiment"
            )
        revision = _server_revision(config_path.parent)

    for index, case in enumerate(cases, 1):
        print(f"running {policy}/{case} ({index}/{len(cases)})", flush=True)
        before = None if args.dry_run else fetch_evictions(client_url, policy)
        summary_path = _run_case(
            config_path, config, case, policy, revision, args.dry_run
        )
        if not args.dry_run:
            assert before is not None and summary_path is not None
            write_case_evictions(summary_path, client_url, policy, before)
            _reset_cache(reset_url)
            _mark_complete(summary_path)
        print(f"completed {policy}/{case} ({index}/{len(cases)})", flush=True)

    print(f"all {len(cases)} {policy} case(s) completed", flush=True)


if __name__ == "__main__":
    main()
