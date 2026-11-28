"""Plot TTFT, prefix-cache hit rate, and evictions from recorded replay runs."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import StrMethodFormatter

from experiment_config import ROOT

from .aggregate_replay_results import aggregate_runs

PLOT_RESULTS = (
    ROOT.parent / "003_baseline_comparison/results",
    ROOT.parent / "004_ablation_study/results",
)
APPS = ("chat", "agent", "all")


def style_axis(ax):
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#c7c7c7", linewidth=1.2, linestyle="--")
    ax.tick_params(width=2.0, length=5)


def plot_policies(folders, name, output_dir, selected_policies=None, baseline=None):
    """Plot the selected policies from the validated measurements."""
    result = aggregate_runs(folders, baseline, policies=selected_policies)
    policies = selected_policies or result["policies"]
    colors = {
        "lru": "#6f8fc4",
        "lfu": "#d69b58",
        "fifo": "#9b80bc",
        "quotaserve": "#57a865",
        "unicache": "#be6a83",
        "quotaserve_active_only": "#d69b58",
        "quotaserve_no_reuse": "#6f8fc4",
    }
    labels = {"lru": "LRU", "lfu": "LFU", "fifo": "FIFO", "quotaserve": "QuotaServe"}
    labels.update(
        {
            "unicache": "UniCache",
            "quotaserve_active_only": "w/o idle demand",
            "quotaserve_no_reuse": "w/o reuse guard",
        }
    )
    fig, axes = plt.subplots(1, 4, figsize=(26, 5.2))
    width = 0.8 / len(policies)
    for ax, (key, scale, title, ylabel) in zip(
        axes,
        (
            ("ttft_ms_mean", 1, "(a) Mean TTFT", "TTFT (ms)"),
            ("ttft_ms_p95", 1, "(b) p95 TTFT", "TTFT (ms)"),
            ("cache_hit_rate", 100, "(c) Prefix cache hit rate", "Cache hit rate (%)"),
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
            ax.bar_label(
                bars,
                fmt="%.1f" if key == "cache_hit_rate" else "%.0f",
                padding=4,
                fontsize=10,
            )
        ax.set(xticks=range(3), xticklabels=["Chat", "Agent", "Overall"], ylabel=ylabel)
        ax.set_ylim(
            bottom=0, top=100 if key == "cache_hit_rate" else ax.get_ylim()[1] * 1.15
        )
        ax.set_title(title, loc="left", fontsize=16, fontweight="bold")
    ax = axes[3]
    style_axis(ax)
    for index, policy in enumerate(policies):
        runs = [run for run in result["runs"] if run["policy"] == policy]
        # Count every eviction route, including both QuotaServe LRU fallbacks.
        # Average per run so different repeat counts do not inflate a policy's bar.
        count = sum(sum(run["evictions"].values()) for run in runs) / len(runs)
        bars = ax.bar(
            index,
            count,
            width=0.65,
            color=colors.get(policy, f"C{index % 10}"),
            edgecolor="white",
            hatch=("\\", "//", "..", "/")[index % 4],
        )
        ax.bar_label(bars, labels=[f"{count:,.0f}"], padding=5, fontsize=11)
    ax.set(
        xticks=range(len(policies)),
        xticklabels=[
            {
                "quotaserve_active_only": "w/o idle\ndemand",
                "quotaserve_no_reuse": "w/o reuse\nguard",
            }.get(p, labels.get(p, p))
            for p in policies
        ],
        ylabel="Block evictions / run",
        ylim=(0, ax.get_ylim()[1] * 1.15),
    )
    ax.tick_params(axis="x", labelsize=14)
    ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.set_title(
        "(d) Cache block evictions", loc="left", fontsize=16, fontweight="bold"
    )
    handles, legend = axes[0].get_legend_handles_labels()
    fig.legend(handles, legend, loc="upper center", ncol=len(policies), frameon=False)
    fig.subplots_adjust(top=0.82, bottom=0.15, left=0.04, right=0.99, wspace=0.34)
    output_dir.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "svg"):
        fig.savefig(
            output_dir / f"{name}.{extension}", dpi=220, bbox_inches="tight", facecolor="white"
        )
    plt.close(fig)
    print(json.dumps({k: v for k, v in result.items() if k != "overlap"}, indent=2))


def main(argv=None):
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
        nargs="+",
        required=True,
        help="Directories with recorded runs",
    )
    parser.add_argument("--name", help="Output figure basename")
    parser.add_argument(
        "--output-dir", type=Path, required=True, help="Directory under 003 or 004 results"
    )
    parser.add_argument(
        "--policies", nargs="+", help="Measured policies to show, in order"
    )
    parser.add_argument("--baseline", help="Measured policy used as the reference")
    args = parser.parse_args(argv)
    output_dir = args.output_dir.resolve()
    if not any(output_dir.is_relative_to(results) for results in PLOT_RESULTS):
        parser.error("Set --output-dir inside the 003 or 004 results directory.")
    name = args.name or "gpu_policy_comparison"
    assert Path(name).name == name
    plot_policies(args.runs, name, output_dir, args.policies, args.baseline)


if __name__ == "__main__":
    main()
