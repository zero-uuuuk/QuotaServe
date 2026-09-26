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


def prepare_workloads(config: dict[str, Any], output: Path) -> dict[str, int]:
    """Download, normalize and tokenize raw data; replace output only when complete."""
    dataset = _analysis_module("dataset")
    tokenizer = _analysis_module("tokenizer")
    raw = dataset.load_dataset(config)
    normalized = dataset.normalize_dataset(raw, config)
    tokenized = tokenizer.tokenize_workloads(normalized, config)
    counts = {spec["type"]: sum(row["workload"] == spec["type"] for row in tokenized)
              for spec in config["workloads"]}
    for spec in config["workloads"]:
        if counts[spec["type"]] != spec["count"]:
            raise ValueError(f"{spec['type']}: expected {spec['count']} requests, got {counts[spec['type']]}")
    temporary = output.with_suffix(output.suffix + ".tmp")
    tokenizer.save_tokenized_workloads(tokenized, temporary)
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

