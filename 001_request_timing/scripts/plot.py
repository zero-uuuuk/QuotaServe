"""Plot measured Chat gaps and published Agent tool latencies (seconds).

python 001_request_timing/runner.py plot
Agent values: TraceLab arXiv:2606.30560v1, Table 7, per individual latency,
positive tool execution. These are not full inter-invocation gaps.
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
chat = json.loads((ROOT / "burstgpt_summary.json").read_text())["gap"]
data = [
    {"name": "Chat", "metric": "Post-response wait", "source": "BurstGPT v2.0",
     "median_s": chat["p50_s"], "p90_s": chat["p90_s"]},
    {"name": "Agent", "metric": "Individual tool execution", "source": "TraceLab v1, Table 7",
     "median_s": 0.3, "p90_s": 13.6},
]
assert chat["n"] == 171431
assert all(0 < r["median_s"] <= r["p90_s"] for r in data)
plt.rcParams.update({"font.family": "DejaVu Serif", "font.size": 12,
                     "svg.fonttype": "none", "axes.linewidth": 1.1})
fig, ax = plt.subplots(figsize=(9.0, 3.5))
for row, y, color in zip(data, (1, 0), ("#6f8fc4", "#57a865")):
    lo, hi = row["median_s"], row["p90_s"]
    ax.plot([lo, hi], [y, y], color=color, lw=2.5)
    ax.scatter(lo, y, s=85, marker="o", color=color, zorder=3)
    ax.scatter(hi, y, s=90, marker="D", facecolor="white", edgecolor=color,
               linewidth=2, zorder=3)
    for x in (lo, hi):
        ax.annotate(f"{x:,.0f} s" if x == int(x) else f"{x:g} s",
                    (x, y), xytext=(0, 12), textcoords="offset points",
                    ha="center", fontsize=12)
ax.set_xscale("log")
ax.set_xlim(0.1, 10000)
ax.set_ylim(-0.55, 1.65)
ax.set_yticks([1, 0], ["Chat\nPost-response wait\n(BurstGPT)",
                       "Agent\nTool execution\n(TraceLab)"])
ax.tick_params(axis="y", length=0, pad=12)
ax.set_xticks([0.1, 1, 10, 100, 1000, 10000], ["0.1", "1", "10", "100", "1,000", "10,000"])
ax.set_xlabel("Duration (s, logarithmic scale)")
ax.grid(axis="x", which="major", color="#cccccc", ls="--", lw=0.8)
ax.set_axisbelow(True)
ax.legend(handles=[
    Line2D([], [], color="#333333", marker="o", linestyle="none", label="Median"),
    Line2D([], [], color="#333333", marker="D", markerfacecolor="white",
           linestyle="none", label="90th percentile"),
], loc="upper left", ncol=2, frameon=False, fontsize=11)
fig.tight_layout()
output = ROOT.parent / "docs/02_undergraduate/figures/002_waiting_time"
for ext in ("png", "svg"):
    fig.savefig(output.with_suffix(f".{ext}"), dpi=240, bbox_inches="tight")
plt.close(fig)
(ROOT / "figure_values.json").write_text(json.dumps(data, indent=2) + "\n")
print("Wrote waiting-time figure using empirical/published quantiles.")
