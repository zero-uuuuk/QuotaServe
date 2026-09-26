"""Build a fresh workload from 001's source loaders, then group its sessions."""

from __future__ import annotations

import importlib.util
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


def _analysis_module(name: str):
    path = Path(__file__).resolve().parents[2] / "001_workload_analysis" / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"workload_analysis_{name}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _with_prefix(records: list[dict[str, Any]], reuse: str) -> list[dict[str, Any]]:
    """Keep a marker for the whole session or rotate it every two steps."""
    markers: dict[tuple[str, int], int] = {}
    result = []
    for record in records:
        marker = 0
        if reuse == "low":
            key = (record["group_id"], (record["step_id"] - 1) // 2)
            marker = markers.setdefault(key, len(markers) + 1)
        item = record.copy()
        messages = [message.copy() for message in record["messages"]]
        messages[0]["content"] = f"{marker:08d}\n{messages[0]['content']}"
        item["messages"] = messages
        result.append(item)
    return result


def prepare_workloads(config: dict[str, Any], output_dir: Path) -> dict[str, dict[str, int]]:
    """Load source data once, then write eight fixed case workloads."""
    dataset = _analysis_module("dataset")
    tokenizer = _analysis_module("tokenizer")
    raw = dataset.load_dataset(config)
    normalized = dataset.normalize_dataset(raw, config)
    by_app = {
        app: [row for row in normalized if row["workload"] == app]
        for app in ("chat", "agent")
    }
    for spec in config["workloads"]:
        app = spec["type"]
        if len(by_app[app]) != spec["count"]:
            raise ValueError(f"{app}: expected {spec['count']} requests, got {len(by_app[app])}")

    variants = {
        (app, reuse): tokenizer.tokenize_workloads(
            _with_prefix(by_app[app], reuse), config
        )
        for app in by_app
        for reuse in ("high", "low")
    }
    for app in by_app:
        for high, low in zip(variants[app, "high"], variants[app, "low"]):
            if high["prompt_token_len"] != low["prompt_token_len"]:
                raise ValueError(f"prefix variants changed token length: {high['request_id']}")

    output_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for case, spec in config["cases"].items():
        rows = []
        counts[case] = {}
        for app in by_app:
            count = int(spec["counts"][app])
            selected = variants[app, spec["reuse"][app]][:count]
            if len(selected) != count:
                raise ValueError(f"{case}/{app}: expected {count} requests")
            rows.extend(selected)
            counts[case][app] = count
        output = output_dir / f"{case}.jsonl"
        temporary = output.with_suffix(".jsonl.tmp")
        tokenizer.save_tokenized_workloads(rows, temporary)
        temporary.replace(output)
    return counts


def load_workloads(path: Path) -> dict[str, list[list[dict[str, Any]]]]:
    """Group the prepared 002 JSONL by application and session."""
    groups: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            for key in (
                "workload", "request_id", "group_id", "step_id", "messages",
                "prompt_token_len", "output_token_len",
            ):
                if key not in record:
                    raise ValueError(f"{path}:{line_number}: missing {key}")
            groups[record["workload"]][record["group_id"]].append(record)

    sessions: dict[str, list[list[dict[str, Any]]]] = {}
    for workload, workload_groups in groups.items():
        sessions[workload] = []
        for group_id, records in workload_groups.items():
            records.sort(key=lambda row: row["step_id"])
            steps = [row["step_id"] for row in records]
            if len(steps) != len(set(steps)):
                raise ValueError(f"duplicate step_id in {workload}/{group_id}")
            sessions[workload].append(records)
    return sessions
