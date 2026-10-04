"""Validate saved requests and recompute performance and session overlap."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from client import compare, summarize
from overlap import details

ROOT = Path(__file__).resolve().parents[1]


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
    for original, expected in manifest["source_sha256"].items():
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=ROOT / "results/cpu_validation")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output and args.output.resolve().is_relative_to(args.runs.resolve()):
        parser.error(
            "Write recomputed analysis outside the original measurement directory."
        )
    result = analyze(args.runs)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "overlap"}, indent=2))
