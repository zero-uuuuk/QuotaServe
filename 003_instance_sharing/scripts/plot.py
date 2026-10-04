"""Render concurrent routing results; --paper updates the manuscript figure."""

import argparse
import json
from pathlib import Path
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator, PercentFormatter

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--dense", action="store_true")
parser.add_argument("--paper", action="store_true")
args = parser.parse_args()
assert not (args.dense and args.paper), "Keep the overload probe separate from Figure 4"
result = json.loads(
    (
        ROOT
        / "results"
        / ("routing_dense_results.json" if args.dense else "routing_results.json")
    ).read_text()
)
assert len(result["runs"]) == (3 if args.dense else 9)
runs = [r for r in result["runs"] if r["concurrent_limit"] == 16]
plt.rcParams.update(
    {"font.family": "DejaVu Serif", "font.size": 12, "svg.fonttype": "none"}
)
fig, ax = plt.subplots(figsize=(7.3, 4.8))
styles = {
    "cache_first": ("Cache first", "#d27c3f", "s", (8, 0)),
    "least_work": ("Load first", "#567fb0", "^", (-8, 0)),
    "cache_load": ("Cache + load", "#579268", "o", (-8, 0)),
}
for r in runs:
    name, color, marker, offset = styles[r["policy"]]
    x, y = r["mean_pending_cv"], r["summary"]["all"]["hit_pct"]
    ax.scatter(x, y, s=95, color=color, marker=marker, zorder=3)
    ax.annotate(
        name,
        (x, y),
        xytext=offset,
        textcoords="offset points",
        ha="left" if offset[0] > 0 else "right",
        va="center",
        fontsize=11,
        linespacing=1.5,
    )
ax.set(
    xlim=(0.50, 0.98),
    ylim=(14, 30),
    xlabel="Load imbalance (mean pending-work CV; lower is better)",
    ylabel="Prefix cache hit rate (higher is better)",
    title="2× arrival rate; up to 16 concurrent requests per instance"
    if args.dense
    else "Up to 16 concurrent requests per instance",
)
if args.dense:
    ax.set_title(ax.get_title(), fontsize=11)
ax.set_xticks([0.5, 0.6, 0.7, 0.8, 0.9])
ax.set_yticks([15, 20, 25, 30])
if args.dense:
    xs = [r["mean_pending_cv"] for r in runs]
    ys = [r["summary"]["all"]["hit_pct"] for r in runs]
    dx = max(xs) - min(xs)
    dy = max(2, (max(ys) - min(ys)) / 2)
    ax.set(
        xlim=(max(0, min(xs) - 1.5 * dx), max(xs) + 1.5 * dx),
        ylim=(min(ys) - dy, max(ys) + dy),
    )
    ax.xaxis.set_major_locator(MaxNLocator(5))
    ax.yaxis.set_major_locator(MaxNLocator(5))
ax.yaxis.set_major_formatter(PercentFormatter(100, decimals=0))
ax.set_axisbelow(True)
ax.grid(color="#ddd", linestyle="--", linewidth=0.8)
ax.spines[["top", "right"]].set_visible(False)
fig.subplots_adjust(left=0.13, right=0.98, bottom=0.19, top=0.9)
for suffix in ("png", "svg"):
    name = "figure4_dense_16" if args.dense else "figure4_concurrent_16"
    destination = ROOT / "results" / f"{name}.{suffix}"
    if args.paper:
        destination = ROOT.parent / "docs/figures" / f"004_cache_load_tradeoff.{suffix}"
    fig.savefig(destination, dpi=240)
if args.paper:
    (ROOT / "results/plot_values.json").write_text(
        json.dumps(
            dict(
                source="results/routing_results.json",
                replicas=result["replicas"],
                requests=result["requests"],
                capacity_tokens=result["capacity_tokens"],
                concurrent_limit=16,
                routing=runs,
            ),
            indent=2,
        )
        + "\n"
    )
plt.close(fig)
