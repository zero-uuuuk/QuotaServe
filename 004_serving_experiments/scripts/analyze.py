"""Validate saved requests and recompute performance and session overlap."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from client import compare, summarize
from overlap import details

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUNS = [ROOT / "results/gpu_baselines", ROOT / "results/gpu_quotaserve"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def analyze(folder):
    checksums = folder / "SHA256SUMS.json"
    if checksums.exists():
        for name, expected in json.loads(checksums.read_text()).items():
            assert digest(folder / name) == expected, (
                f"Changed measurement artifact: {name}"
            )
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["status"] == "complete"
    policies = manifest.get("policies", ["lru", "quotaserve"])
    assert policies and len(set(policies)) == len(policies)
    baseline = "lru" if "lru" in policies else policies[0]
    trace = json.loads((folder / "trace.json").read_text())
    assert digest(folder / "trace.json") == manifest["input_sha256"]
    if manifest.get("trace_selection_sha256"):
        assert (
            digest(folder / "trace_selection.json")
            == manifest["trace_selection_sha256"]
        )
    inputs = {(r["app"], r["session"], r["turn"]): r for r in trace}
    assert len(inputs) == len(trace)
    records = {p: [] for p in policies}
    pairs = {}
    overlaps = []
    seen_runs = set()
    for run in manifest["runs"]:
        repeat, policy = run["repeat"], run["policy"]
        assert (repeat, policy) not in seen_runs
        seen_runs.add((repeat, policy))
        path = folder / f"r{repeat}_{policy}"
        rows = [
            json.loads(s) for s in (path / "requests.jsonl").read_text().splitlines()
        ]
        assert len(rows) == len(trace)
        for r in rows:
            key = r["app"], r["session"], r["turn"]
            original = inputs[key]
            assert r["policy"] == policy
            assert r["prompt_tokens"] == len(original["tokens"])
            assert (
                r["completion_tokens"]
                == original["max_tokens"]
                == len(r["output_token_ids"])
            )
            assert 0 <= r["cached_tokens"] <= r["prompt_tokens"]
            assert math.isfinite(r["ttft_ms"]) and r["ttft_ms"] > 0
            if r["actual_think_s"] is not None:
                assert r["actual_think_s"] >= (20 if r["app"] == "chat" else 1) - 0.001
            pair = pairs.setdefault((repeat, *key), {})
            assert policy not in pair
            pair[policy] = r
        records[policy].extend(rows)
        for app in ("all", "chat", "agent"):
            actual = summarize([r for r in rows if app == "all" or r["app"] == app])
            for k, value in actual.items():
                assert math.isclose(
                    value, run["summary"][app][k], rel_tol=1e-12, abs_tol=1e-9
                )
        overlap = details(run, path, folder / "trace.json")
        for app in ("all", "chat", "agent"):
            o = overlap[app]
            assert math.isclose(
                o["live_sessions"]["time_mean"],
                o["inflight_sessions"]["time_mean"]
                + o["thinking_sessions"]["time_mean"],
                abs_tol=1e-6,
            )
        overlaps.append(
            dict(
                repeat=repeat,
                policy=policy,
                session_overlap=overlap,
                observed=run["observed"],
                evictions=run["evictions"],
            )
        )
    assert seen_runs == {(r, p) for r in range(manifest["repeats"]) for p in policies}
    assert len(pairs) == len(trace) * manifest["repeats"]
    mismatch_counts = {p: 0 for p in policies if p != baseline}
    for pair in pairs.values():
        assert set(pair) == set(policies)
        for policy in mismatch_counts:
            for key in ("prompt_tokens", "completion_tokens"):
                assert pair[baseline][key] == pair[policy][key]
            mismatch_counts[policy] += (
                pair[baseline]["output_token_ids"] != pair[policy]["output_token_ids"]
            )
    mismatches = sum(mismatch_counts.values())
    totals = compare(records, baseline)
    # Verify the recorded snapshots, not today's potentially edited implementation.
    snapshots = list((folder / "sources").rglob("*.py"))
    source_hashes = dict(manifest["source_sha256"])
    for run in manifest["runs"]:
        # Each repeat can have its own recorded launcher revision.
        for original, expected in run.get("source_sha256", {}).items():
            assert any(
                p.name == Path(original).name and digest(p) == expected
                for p in (
                    folder / "sources" / f"r{run['repeat']}_{run['policy']}"
                ).rglob("*.py")
            ), original
    for original, expected in source_hashes.items():
        assert any(
            p.name == Path(original).name and digest(p) == expected for p in snapshots
        ), original
    reference = folder / "comparison.json"
    if reference.exists():
        previous = json.loads(reference.read_text())
        assert mismatches == 0
        for app, actual in totals.items():
            for policy in policies:
                for k, value in actual[policy].items():
                    assert math.isclose(
                        value,
                        previous["totals"][app][policy][k],
                        rel_tol=1e-12,
                        abs_tol=1e-9,
                    )
        assert overlaps == previous["overlap"]
    return dict(
        status="complete",
        policies=policies,
        baseline=baseline,
        paired_requests=len(pairs),
        output_token_mismatches_by_policy=mismatch_counts,
        output_token_mismatches=mismatches,
        saved_sources_verified=True,
        totals=totals,
        overlap=overlaps,
    )


def analyze_many(folders):
    """Pool validated runs with identical inputs and resources, retaining run counts."""
    assert folders and len({f.resolve() for f in folders}) == len(folders)
    analyses = [analyze(f) for f in folders]
    manifests = [json.loads((f / "manifest.json").read_text()) for f in folders]
    reference = manifests[0]
    records = {}
    repeats = {}
    overlaps = []
    runs = []
    for folder, manifest, analysis in zip(folders, manifests, analyses):
        for key in ("input_sha256", "plan", "workload", "max_num_seqs"):
            assert manifest[key] == reference[key], f"Different {key}: {folder}"
        for run in manifest["runs"]:
            policy = run["policy"]
            path = folder / f"r{run['repeat']}_{policy}"
            rows = [
                json.loads(s)
                for s in (path / "requests.jsonl").read_text().splitlines()
            ]
            records.setdefault(policy, []).extend(rows)
            repeats[policy] = repeats.get(policy, 0) + 1
            runs.append(dict(folder=folder.name, **run))
        overlaps.extend(dict(folder=folder.name, **o) for o in analysis["overlap"])
    policies = list(records)
    baseline = "lru" if "lru" in policies else policies[0]

    def key(row):
        return row["app"], row["session"], row["turn"]

    # Compare every candidate repeat to the first saved baseline, without
    # treating that baseline as an independently repeated measurement.
    count = len(json.loads((folders[0] / "trace.json").read_text()))
    first = {key(r): r for r in records[baseline][:count]}
    mismatches = {
        p: sum(r["output_token_ids"] != first[key(r)]["output_token_ids"] for r in rows)
        for p, rows in records.items()
        if p != baseline
    }
    return dict(
        status="complete",
        policies=policies,
        baseline=baseline,
        repeats_by_policy=repeats,
        selection_by_folder={
            f.name: m["run_selection"]
            for f, m in zip(folders, manifests)
            if "run_selection" in m
        },
        requests_per_run=count,
        input_sha256=reference["input_sha256"],
        saved_sources_verified=True,
        output_token_mismatches_by_policy=mismatches,
        totals=compare(records, baseline),
        overlap=overlaps,
        runs=[
            {
                k: r[k]
                for k in (
                    "folder",
                    "repeat",
                    "policy",
                    "summary",
                    "elapsed_s",
                    "evictions",
                )
            }
            for r in runs
        ],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, nargs="+", default=DEFAULT_RUNS)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output and any(
        args.output.resolve().is_relative_to(f.resolve()) for f in args.runs
    ):
        parser.error(
            "Write recomputed analysis outside the original measurement directory."
        )
    result = analyze_many(args.runs)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "overlap"}, indent=2))
