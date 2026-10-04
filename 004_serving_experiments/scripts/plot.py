"""Regenerate the paper's held-out result plots from saved request records.

Run with Python and matplotlib: python 004_serving_experiments/runner.py plot
No serving run is started. Outputs are PNG and SVG files in docs/figures.
"""

import argparse
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

from client import summarize


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results" / "cpu_validation"
OUT = ROOT.parent / "docs" / "figures"
POLICIES = ("lru", "quotaserve")
LABELS = ("Global LRU", "QuotaServe")
# Match the reference figure's palette, serif type, boxed axes, and hatching.
COLORS = ("#6f8fc4", "#57a865")
APPS = ("chat", "agent", "all")


def read_results():
    manifest = json.loads((DATA / "manifest.json").read_text())
    expected = json.loads((DATA / "comparison.json").read_text())["totals"]
    assert manifest["status"] == "complete" and len(manifest["runs"]) == 6
    rows = []
    for run in manifest["runs"]:
        folder = DATA / f"r{run['repeat']}_{run['policy']}"
        rows.extend(
            {**json.loads(line), "repeat": run["repeat"]}
            for line in (folder / "requests.jsonl").read_text().splitlines()
        )
    assert len(rows) == 1800 and {r["repeat"] for r in rows} == {0, 1, 2}
    paired = {}
    for r in rows:
        assert math.isfinite(r["ttft_ms"]) and r["ttft_ms"] > 0
        assert 0 <= r["cached_tokens"] <= r["prompt_tokens"]
        key = (r["repeat"], r["app"], r["session"], r["turn"])
        pair = paired.setdefault(key, {})
        assert r["policy"] not in pair
        pair[r["policy"]] = r
    assert len(paired) == 900
    for pair in paired.values():
        assert set(pair) == set(POLICIES)
        for field in ("prompt_tokens", "completion_tokens", "output_token_ids"):
            assert pair["lru"][field] == pair["quotaserve"][field]
    summaries = {}
    for app in APPS:
        summaries[app] = {}
        for policy in POLICIES:
            selected = [
                r
                for r in rows
                if r["policy"] == policy and (app == "all" or r["app"] == app)
            ]
            actual = summarize(selected)
            for key, value in expected[app][policy].items():
                assert math.isclose(actual[key], value, rel_tol=1e-12, abs_tol=1e-9), (
                    app,
                    policy,
                    key,
                )
            summaries[app][policy] = actual
    for run in manifest["runs"]:
        for app in APPS:
            selected = [
                r
                for r in rows
                if r["repeat"] == run["repeat"]
                and r["policy"] == run["policy"]
                and (app == "all" or r["app"] == app)
            ]
            actual = summarize(selected)
            assert all(
                math.isclose(actual[k], v, rel_tol=1e-12, abs_tol=1e-9)
                for k, v in run["summary"][app].items()
            )
    return rows, summaries, manifest


def style_axis(ax):
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#c7c7c7", linewidth=1.2, linestyle="--")
    ax.tick_params(width=2.0, length=5)


def save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "svg"):
        fig.savefig(
            OUT / f"{name}.{extension}", dpi=220, bbox_inches="tight", facecolor="white"
        )
    plt.close(fig)


def plot_comparison(summaries, manifest):
    fig, axes = plt.subplots(1, 4, figsize=(24.8, 5.1))
    specs = (
        ("ttft_ms_mean", 0.001, "(a) Mean TTFT", "TTFT (s)", 20),
        ("ttft_ms_p95", 0.001, "(b) p95 TTFT", "TTFT (s)", 40),
        ("cache_hit_rate", 100, "(c) Prefix cache hit rate", "KV-cache hit rate", 100),
    )
    for ax, (metric, scale, title, ylabel, ymax) in zip(axes, specs):
        style_axis(ax)
        for j, (policy, label, color) in enumerate(zip(POLICIES, LABELS, COLORS)):
            values = [summaries[app][policy][metric] * scale for app in APPS]
            positions = [i + (j - 0.5) * 0.38 for i in range(len(APPS))]
            bars = ax.bar(
                positions,
                values,
                width=0.31,
                color=color,
                edgecolor="white",
                linewidth=1.0,
                hatch=("\\", "/")[j],
                label=label,
            )
            suffix = "%" if metric == "cache_hit_rate" else ""
            ax.bar_label(
                bars,
                labels=[f"{v:.1f}{suffix}" for v in values],
                padding=6,
                fontsize=14,
                fontweight="bold",
            )
        ax.set(
            xticks=range(3),
            xticklabels=["Chat", "Agent", "Overall"],
            ylim=(0, ymax),
            ylabel=ylabel,
        )
        ax.set_title(title, loc="left", pad=12, fontsize=17, fontweight="bold")
        ax.set_yticks(range(0, ymax + 1, 20 if metric == "cache_hit_rate" else 5))
        if metric == "cache_hit_rate":
            ax.yaxis.set_major_formatter(PercentFormatter(100, decimals=0))
    counts = {}
    for policy in POLICIES:
        runs = [r for r in manifest["runs"] if r["policy"] == policy]
        counts[policy] = {
            key: sum(r["evictions"].get(key, 0) for r in runs)
            for key in ("lru", "quotaserve_expired", "quotaserve")
        }
        assert sum(counts[policy].values()) == sum(
            sum(r["evictions"].values()) for r in runs
        )
    ax = axes[3]
    style_axis(ax)
    lru_total = sum(counts["lru"].values())
    baseline = ax.bar(
        0, lru_total, width=0.6, color=COLORS[0], edgecolor="white", hatch="\\"
    )
    ax.bar_label(
        baseline, labels=[f"{lru_total:,}"], padding=6, fontsize=14, fontweight="bold"
    )
    bottom = 0
    routes = (
        ("quotaserve_expired", "Expired sessions", COLORS[1], "/"),
        ("quotaserve", "Above quota", "#a8d5ac", "//"),
        ("lru", "Protection fallback", "#dddddd", "xx"),
    )
    for key, name, color, hatch in routes:
        count = counts["quotaserve"][key]
        if count:
            ax.bar(
                1,
                count,
                bottom=bottom,
                width=0.6,
                color=color,
                edgecolor="white",
                hatch=hatch,
            )
            ax.text(
                1,
                bottom + count / 2,
                f"{name}\n{count:,}",
                ha="center",
                va="center",
                fontsize=12,
                bbox=dict(facecolor=color, edgecolor="none", pad=2),
            )
        bottom += count
    ax.annotate(
        f"{bottom:,}",
        (1, bottom),
        xytext=(0, 6),
        textcoords="offset points",
        ha="center",
        va="bottom",
        fontsize=14,
        fontweight="bold",
    )
    if not counts["quotaserve"]["lru"]:
        ax.text(
            0.97,
            0.97,
            "Protection fallback: 0",
            transform=ax.transAxes,
            ha="right",
            va="top",
            fontsize=12,
        )
    ax.set(
        xticks=[0, 1],
        xticklabels=LABELS,
        xlim=(-0.6, 1.6),
        ylim=(0, 15000),
        ylabel="Block evictions",
    )
    ax.set_yticks([0, 5000, 10000, 15000], ["0", "5,000", "10,000", "15,000"])
    ax.set_title(
        "(d) Cache block evictions", loc="left", pad=12, fontsize=17, fontweight="bold"
    )
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        ncol=2,
        frameon=False,
        bbox_to_anchor=(0.5, 1.025),
    )
    fig.subplots_adjust(top=0.82, bottom=0.14, left=0.035, right=0.995, wspace=0.32)
    save(fig, "006_validation_app_results")


def plot_policies(folder, name):
    """Plot any policy set from the validated run manifest."""
    from analyze import analyze

    result = analyze(folder)
    policies = result["policies"]
    colors = {
        "lru": "#6f8fc4",
        "lfu": "#d69b58",
        "fifo": "#9b80bc",
        "quotaserve": "#57a865",
    }
    labels = {"lru": "LRU", "lfu": "LFU", "fifo": "FIFO", "quotaserve": "QuotaServe"}
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))
    width = 0.8 / len(policies)
    for ax, (key, scale, title, ylabel) in zip(
        axes,
        (
            ("ttft_ms_mean", 0.001, "(a) Mean TTFT", "TTFT (s)"),
            ("cache_hit_rate", 100, "(b) Prefix cache hit rate", "Cache hit rate (%)"),
        ),
    ):
        style_axis(ax)
        for index, policy in enumerate(policies):
            values = [result["totals"][app][policy][key] * scale for app in APPS]
            positions = [
                i + (index - (len(policies) - 1) / 2) * width for i in range(len(APPS))
            ]
            bars = ax.bar(
                positions,
                values,
                width=width * 0.9,
                color=colors.get(policy, f"C{index % 10}"),
                label=labels.get(policy, policy),
                edgecolor="white",
                hatch=("\\", "//", "..", "/")[index % 4],
            )
            ax.bar_label(bars, fmt="%.1f", padding=4, fontsize=10)
        ax.set(xticks=range(3), xticklabels=["Chat", "Agent", "Overall"], ylabel=ylabel)
        ax.set_ylim(
            bottom=0, top=100 if key == "cache_hit_rate" else ax.get_ylim()[1] * 1.15
        )
        ax.set_title(title, loc="left", fontsize=16, fontweight="bold")
    handles, legend = axes[0].get_legend_handles_labels()
    fig.legend(handles, legend, loc="upper center", ncol=len(policies), frameon=False)
    fig.subplots_adjust(top=0.82, bottom=0.15, left=0.07, right=0.99, wspace=0.22)
    save(fig, name)
    print(json.dumps({k: v for k, v in result.items() if k != "overlap"}, indent=2))


if __name__ == "__main__":
    plt.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
            "font.size": 16,
            "axes.labelsize": 20,
            "axes.labelweight": "bold",
            "axes.linewidth": 2.0,
            "hatch.linewidth": 1.2,
            "svg.fonttype": "none",
        }
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs",
        type=Path,
        help="Additional comparison; default is the original validation figure",
    )
    parser.add_argument(
        "--name",
        default="policy_comparison",
        help="Output figure basename for --runs",
    )
    args = parser.parse_args()
    if args.runs:
        assert Path(args.name).name == args.name
        plot_policies(args.runs, args.name)
        raise SystemExit(0)
    rows, summaries, manifest = read_results()
    plot_comparison(summaries, manifest)
    print(
        json.dumps(
            {
                "verified_request_pairs": 900,
                "pooled": summaries,
                "runs": [
                    {
                        k: r[k]
                        for k in (
                            "repeat",
                            "policy",
                            "elapsed_s",
                            "evictions",
                            "summary",
                        )
                    }
                    for r in manifest["runs"]
                ],
            },
            indent=2,
        )
    )
