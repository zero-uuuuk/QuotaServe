"""Validate saved requests and recompute performance and session overlap."""

import argparse
import json
import math
from pathlib import Path
import statistics

from experiment_config import (
    DEFAULT_BLOCK_SIZE,
    DEFAULT_REPLAY_INPUT,
    THINK_SECONDS,
    configured_block_size,
    digest,
    load_replay_input,
)
from vllm_metrics import summarize_samples

from .session_overlap import summarize_session_overlap


def summarize_requests(rows):
    ttft = sorted(row["ttft_ms"] for row in rows)
    return {
        "requests": len(rows),
        "cache_hit_rate": sum(row["cached_tokens"] for row in rows)
        / sum(row["prompt_tokens"] for row in rows),
        "ttft_ms_mean": statistics.mean(ttft),
        "ttft_ms_p50": statistics.median(ttft),
        "ttft_ms_p95": ttft[math.ceil(0.95 * len(ttft)) - 1],
    }


def compare_policies(records, baseline):
    result = {}
    for app in ("all", "chat", "agent"):
        values = {
            policy: summarize_requests([row for row in rows if app == "all" or row["app"] == app])
            for policy, rows in records.items()
        }
        reference = values[baseline]
        gains = {
            policy: dict(
                ttft_reduction_pct=100
                * (1 - value["ttft_ms_mean"] / reference["ttft_ms_mean"]),
                hit_gain_pp=100 * (value["cache_hit_rate"] - reference["cache_hit_rate"]),
            )
            for policy, value in values.items()
            if policy != baseline
        }
        result[app] = dict(**values, versus_baseline=gains)
    return result


def read_jsonl(path):
    with path.open() as file:
        return [json.loads(line) for line in file]


def request_key(row):
    return row["app"], row["session"], row["turn"]


def run_files(folder):
    measurements = folder / "run_metrics.jsonl"
    if measurements.is_file():
        runs = read_jsonl(measurements)
        repeated = any(run["repeat"] for run in runs)
        trace = folder / "trace.json"
        files = []
        for run in runs:
            policy = run["policy"]
            name = f"r{run['repeat']}_{policy}" if repeated else policy
            if Path(name).name != name or name == "..":
                raise ValueError(f"Invalid run name: {name!r}")
            files.append(
                (run, folder / f"{name}.requests.jsonl", folder / f"{name}.metrics.jsonl")
            )
        return trace if trace.is_file() else DEFAULT_REPLAY_INPUT, files, None

    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"No completed measurement in {folder}")
    manifest = json.loads(manifest_path.read_text())
    if manifest["status"] != "complete":
        raise ValueError(f"Incomplete run: {folder}")
    checksums = folder / "SHA256SUMS.json"
    if checksums.is_file():
        for name, expected in json.loads(checksums.read_text()).items():
            assert digest(folder / name) == expected, f"Changed measurement artifact: {name}"
    if "trace_selection_sha256" in manifest:
        selection = folder / manifest.get("trace_selection_file", "trace_selection.json")
        assert digest(selection) == manifest["trace_selection_sha256"]
    expected = {
        (repeat, policy)
        for repeat in range(manifest["repeats"])
        for policy in manifest.get("policies", ["lru", "quotaserve"])
    }
    assert {(run["repeat"], run["policy"]) for run in manifest["runs"]} == expected
    files = []
    for run in manifest["runs"]:
        name = run.get("directory", f"r{run['repeat']}_{run['policy']}")
        if not isinstance(name, str) or not name or Path(name).name != name or name == "..":
            raise ValueError(f"Invalid run directory: {name!r}")
        path = folder / name
        policy = run["policy"]
        files.append(
            (
                {
                    **run,
                    "gpu": manifest["plan"],
                    "settings": manifest.get("policy_settings", {}).get(policy),
                },
                path / "requests.jsonl",
                path / "metrics.jsonl",
            )
        )
    trace = folder / manifest.get("trace_file", "trace.json")
    return trace, files, manifest["input_sha256"]


def aggregate_runs(folders, baseline=None, *, policies=None):
    """Validate each case against the same input, then compare the selected policies."""
    assert folders and len({f.resolve() for f in folders}) == len(folders)
    if policies is not None and (not policies or len(set(policies)) != len(policies)):
        raise ValueError("Select distinct measured policies")
    records = {}
    repeats = {}
    overlaps = []
    runs = []
    reference_hash = reference_gpu = reference_block_size = None
    settings = {}
    trace_inputs = {}
    for folder in folders:
        trace_path, files, expected_hash = run_files(folder)
        if trace_path not in trace_inputs:
            trace, trace_hash = load_replay_input(trace_path)
            inputs = {request_key(row): row for row in trace}
            assert len(inputs) == len(trace)
            trace_inputs[trace_path] = (inputs, trace_hash)
        inputs, trace_hash = trace_inputs[trace_path]
        assert expected_hash is None or trace_hash == expected_hash
        if reference_hash is None:
            reference_hash = trace_hash
        assert trace_hash == reference_hash, f"Different replay input: {folder}"
        assert files, f"No complete runs: {folder}"
        seen = set()
        for run, request_path, metrics_path in files:
            policy, repeat = run["policy"], run["repeat"]
            assert run.get("input_sha256", trace_hash) == trace_hash
            assert (repeat, policy) not in seen
            seen.add((repeat, policy))
            if policies is not None and policy not in policies:
                continue
            gpu = run.get("gpu")
            if gpu is not None:
                if reference_gpu is None:
                    reference_gpu = gpu
                if gpu != reference_gpu:
                    raise ValueError(f"Different GPU settings: {folder}")
            block_size = run.get("block_size")
            if block_size is None:
                block_size = configured_block_size((gpu or {}).get("server_args", [])) or DEFAULT_BLOCK_SIZE
            if type(block_size) is not int or block_size <= 0:
                raise ValueError(f"Invalid recorded cache block size: {block_size!r}")
            if reference_block_size is None:
                reference_block_size = block_size
            if block_size != reference_block_size:
                raise ValueError(f"Different cache block size: {folder}")
            if settings.setdefault(policy, run.get("settings")) != run.get("settings"):
                raise ValueError(f"Different engine settings for {policy!r}: {folder}")

            rows = read_jsonl(request_path)
            assert len(rows) == len(inputs)
            assert {request_key(row) for row in rows} == inputs.keys()
            for row in rows:
                original = inputs[request_key(row)]
                assert row["policy"] == policy
                assert row["prompt_tokens"] == len(original["tokens"])
                assert (
                    row["completion_tokens"]
                    == original["max_tokens"]
                    == len(row["output_token_ids"])
                )
                assert 0 <= row["cached_tokens"] <= row["prompt_tokens"]
                assert math.isfinite(row["ttft_ms"]) and row["ttft_ms"] > 0
                if row["actual_think_s"] is not None:
                    assert row["actual_think_s"] >= THINK_SECONDS[row["app"]] - 0.001

            summary = {
                app: summarize_requests([row for row in rows if app == "all" or row["app"] == app])
                for app in ("all", "chat", "agent")
            }
            if "summary" in run:
                for app, stats in summary.items():
                    for key, value in stats.items():
                        assert math.isclose(
                            value, run["summary"][app][key], rel_tol=1e-12, abs_tol=1e-9
                        )
            samples = [sample for sample in read_jsonl(metrics_path) if "server" in sample]
            session_overlap = summarize_session_overlap(
                rows, samples, inputs, run["elapsed_s"], block_size=block_size
            )
            records.setdefault(policy, []).extend(rows)
            repeats[policy] = repeats.get(policy, 0) + 1
            shared = dict(folder=folder.name, repeat=repeat, policy=policy, evictions=run["evictions"])
            overlaps.append(
                dict(**shared, session_overlap=session_overlap, observed=summarize_samples(samples))
            )
            provenance = {
                key: run[key] for key in ("block_size", "engine_revision", "engine_dirty")
                if key in run
            }
            runs.append(dict(**shared, elapsed_s=run["elapsed_s"], summary=summary, **provenance))

        measured = {policy for _, policy in seen}
        expected = {
            (repeat, policy)
            for repeat in range(max(repeat for repeat, _ in seen) + 1)
            for policy in measured
        }
        assert seen == expected, f"Incomplete policy repeat: {folder}"

    if policies is not None and records.keys() != set(policies):
        missing = ", ".join(sorted(set(policies) - records.keys()))
        raise ValueError(f"Missing measured policies: {missing}")
    baseline = baseline or ("lru" if "lru" in records else next(iter(records)))
    if baseline not in records:
        raise ValueError(f"Unknown baseline: {baseline}")
    count = len(inputs)
    first = {request_key(row): row for row in records[baseline][:count]}
    mismatches = {
        policy: sum(row["output_token_ids"] != first[request_key(row)]["output_token_ids"] for row in rows)
        for policy, rows in records.items()
        if policy != baseline
    }
    return dict(
        status="complete",
        policies=list(records),
        baseline=baseline,
        repeats_by_policy=repeats,
        requests_per_run=count,
        input_sha256=reference_hash,
        output_token_mismatches_by_policy=mismatches,
        totals=compare_policies(records, baseline),
        overlap=overlaps,
        runs=runs,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs", type=Path, nargs="+", required=True, help="Directories with recorded runs"
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--baseline", help="Measured policy used as the reference")
    parser.add_argument("--policies", nargs="+", help="Measured policies to include")
    args = parser.parse_args(argv)
    if args.output and any(
        args.output.resolve().is_relative_to(folder.resolve())
        for folder in args.runs
    ):
        parser.error("Write recomputed analysis outside the raw measurement directory.")
    result = aggregate_runs(args.runs, args.baseline, policies=args.policies)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "overlap"}, indent=2))


if __name__ == "__main__":
    main()
