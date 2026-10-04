"""Analyze BurstGPT v2.0's original BurstGPT_3.csv, including failed requests.

python 001_request_timing/runner.py analyze /path/to/BurstGPT_3.csv
Analysis uses the standard library; figure export additionally needs matplotlib.
"""
import bisect
import csv
import hashlib
import json
import math
import argparse
from collections import Counter, defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parents[1]
SOURCE = "https://github.com/HPMLL/BurstGPT/releases/download/v2.0/BurstGPT_3.csv"
EXPECTED = "2299986a07388aa303ec2c41d1131e756db650a39ed6ef9dfe7cc3d7f9a43b8f"


def describe(values):
    a = sorted(values)
    if not a:
        return {"n": 0}
    return {"n": len(a), "mean_s": sum(a) / len(a), "min_s": a[0],
            "max_s": a[-1],
            **{f"p{p}_s": a[max(0, math.ceil(len(a) * p / 100) - 1)]
               for p in (10, 25, 50, 75, 90, 95, 99)},
            "fraction_le": {str(t): bisect.bisect_right(a, t) / len(a)
                            for t in (0, 1, 5, 10, 20, 30, 60, 300, 600,
                                      1800, 3600, 86400)}}


def main(path):
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    assert digest == EXPECTED, "Unexpected source contents or incomplete download"
    counts = Counter()
    sessions = defaultdict(list)
    bounds = [math.inf, -math.inf]
    models = Counter()
    with path.open(newline="") as f:
        for index, r in enumerate(csv.DictReader(f)):
            counts["all_rows"] += 1
            counts[r["Log Type"]] += 1
            t = float(r["Timestamp"])
            bounds = [min(bounds[0], t), max(bounds[1], t)]
            if r["Log Type"] != "Conversation log":
                continue
            sid = r["Session ID"].strip()
            if sid.lower() in ("", "nan", "none", "null"):
                counts["missing_session_rows"] += 1
                continue
            try:
                elapsed = float(r["Elapsed time"])
                valid = (math.isfinite(t) and math.isfinite(elapsed) and elapsed >= 0
                         and int(r["Response tokens"]) > 0)
            except (ValueError, TypeError):
                elapsed, valid = 0, False
            counts["valid_conversation_rows" if valid else "invalid_conversation_rows"] += 1
            models[r["Model"]] += 1
            sessions[sid].append((t, index, elapsed, valid, r["Model"]))

    gaps, arrivals = defaultdict(list), []
    equal_session_medians = []
    active_hours = []
    daily = defaultdict(list)
    for rows in sessions.values():
        rows.sort()
        times = Counter(r[0] for r in rows)
        session_gaps = []
        previous_end = -math.inf
        for prev, cur in zip(rows, rows[1:]):
            t, _, elapsed, valid, model = prev
            previous_end = max(previous_end, t + elapsed if valid else t)
            counts["adjacent_pairs"] += 1
            if not valid or not cur[3]:
                counts["pairs_with_failed_or_invalid_row"] += 1
                continue
            if model != cur[4]:
                counts["model_switch_pairs"] += 1
                continue
            if times[t] > 1 or times[cur[0]] > 1:
                counts["ambiguous_timestamp_pairs"] += 1
                continue
            gap = cur[0] - (t + elapsed)
            if gap < 0:
                counts["negative_gap_pairs"] += 1
                continue
            if cur[0] < previous_end:
                counts["overlaps_earlier_response_pairs"] += 1
                continue
            counts["usable_pairs"] += 1
            counts["zero_gap_pairs"] += gap == 0
            gaps[model].append(gap)
            arrivals.append(cur[0] - t)
            session_gaps.append(gap)
            daily[int((cur[0] - bounds[0]) // 86400)].append(gap)
        if session_gaps:
            equal_session_medians.append(describe(session_gaps)["p50_s"])
            active_hours.extend(x for x in session_gaps if x <= 3600)
    all_gaps = sorted(x for a in gaps.values() for x in a)
    assert len(all_gaps) == counts["usable_pairs"]
    assert counts["adjacent_pairs"] == sum(counts[k] for k in (
        "pairs_with_failed_or_invalid_row", "model_switch_pairs",
        "ambiguous_timestamp_pairs", "negative_gap_pairs",
        "overlaps_earlier_response_pairs", "usable_pairs"))
    assert all(x >= 0 for x in all_gaps)
    assert describe([0, 10, 20, 100])["p50_s"] == 10
    summary = {
        "source_url": SOURCE, "sha256": digest,
        "source_bytes": path.stat().st_size,
        "metric": "next submission - (previous submission + previous elapsed time)",
        "population": "Adjacent conversation records in the same Session ID, same model; both successful; no tied arrival timestamp or overlap with earlier valid response.",
        "quantile": "Empirical inverse CDF (nearest rank)",
        "source_timestamp_bounds_s": bounds,
        "source_span_days": (bounds[1] - bounds[0]) / 86400,
        "counts": dict(counts), "conversation_model_rows": dict(models),
        "sessions": len(sessions),
        "sessions_with_multiple_rows": sum(len(r) > 1 for r in sessions.values()),
        "sessions_with_usable_pairs": len(equal_session_medians),
        "gap": describe(all_gaps),
        "gap_by_model": {m: describe(a) for m, a in gaps.items()},
        "arrival_to_arrival": describe(arrivals),
        "conditional_gap_le_1h": describe(active_hours),
        "distribution_of_session_medians": describe(equal_session_medians),
        "notes": [
            "No failed records are removed before forming adjacent pairs.",
            "No upper cutoff in the main distribution; conditional <=1h is sensitivity only.",
            "No prompt contents, parent request IDs, or cache-hit counters: sequential pairs do not prove context or KV reuse.",
            "Negative gaps are recorded, never clipped to zero; ambiguous timestamp pairs are excluded.",
            "Observed idle gaps include reading, typing and absence, not pure cognitive think time.",
            "Final unfinished waits have no next request and are not represented.",
            "Main distribution weights transitions equally, not users or sessions.",
        ],
    }
    (OUT / "burstgpt_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    with (OUT / "gap_cdf.csv").open("w", newline="") as f:
        w = csv.writer(f); w.writerow(["gap_seconds", "count", "cumulative_fraction"])
        cumulative = 0
        for value, n in sorted(Counter(all_gaps).items()):
            cumulative += n
            w.writerow([value, n, cumulative / len(all_gaps)])
    with (OUT / "daily_summary.csv").open("w", newline="") as f:
        w = csv.writer(f); w.writerow(["day_from_trace_start", "n", "p50_s", "p90_s", "fraction_le_20s"])
        for day, a in sorted(daily.items()):
            d = describe(a)
            w.writerow([day, d["n"], d["p50_s"], d["p90_s"], d["fraction_le"]["20"]])
    print(json.dumps(summary, indent=2))
    plot(gaps, all_gaps)


def plot(gaps, all_gaps):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    plt.rcParams.update({"font.family": "DejaVu Serif", "font.size": 11,
                         "svg.fonttype": "none", "axes.linewidth": 1.1})
    fig, axes = plt.subplots(1, 2, figsize=(11.4, 4.1))
    series = [("All", all_gaps, "#333333")]
    series.extend((m, sorted(a), c) for (m, a), c in zip(sorted(gaps.items()), ("#547eae", "#57a865")))
    for ax in axes:
        for label, a, color in series:
            freq = Counter(a); x, y, n = [], [], 0
            for v, count in sorted(freq.items()):
                n += count; x.append(v); y.append(n / len(a))
            ax.step(x, y, where="post", label=label, color=color, lw=1.8)
        ax.axvline(20, color="#a15b30", ls="--", lw=1.2)
        ax.set_ylim(0, 1)
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(alpha=0.25, ls="--")
        ax.set_xlabel("Response completion to next request (s)")
    axes[0].set(xlim=(0, 300), ylabel="Cumulative share of transitions", title="(a) First five minutes")
    axes[0].text(24, 0.08, "20 s", color="#a15b30")
    axes[1].set_xscale("symlog", linthresh=1)
    axes[1].set(xlim=(0, max(all_gaps)), title="(b) Full observed range")
    axes[0].legend(loc="lower right", frameon=False)
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(OUT / f"burstgpt_gap_cdf.{ext}", dpi=220, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="Path to BurstGPT_3.csv")
    main(parser.parse_args().csv)
