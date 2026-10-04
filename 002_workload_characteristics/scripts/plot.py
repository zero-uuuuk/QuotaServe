"""Recreate Figure 3 as SVG from stored token lengths and reported hit rates.

The hit rates are transcribed from the original figure, not recomputed:
the original per-request cache-hit logs are unavailable (paper footnote 4).
Run from the repository root: python 002_workload_characteristics/runner.py plot
"""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import PercentFormatter


ROOT = Path(__file__).resolve().parents[2]
rows = [json.loads(line) for line in
        (ROOT / "002_workload_characteristics/workloads/tokenized_workloads.jsonl").open()]
series = [
    ("chat", "ShareGPT", "#6f8fc4", "\\", 70.7),
    ("agent", "Terminal-Bench", "#57a865", "/", 75.8),
]
plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
    "font.size": 16,
    "axes.labelsize": 20,
    "axes.labelweight": "bold",
    "axes.linewidth": 2,
    "hatch.linewidth": 1.2,
    "svg.fonttype": "none",
})
fig, (hist, hit) = plt.subplots(
    1, 2, figsize=(12.4, 5.1), gridspec_kw={"width_ratios": [1.2, 1]})
for i, (app, name, color, hatch, reported_hit) in enumerate(series):
    lengths = [r["prompt_token_len"] for r in rows if r["workload"] == app]
    assert len(lengths) == 1000 and all(0 <= n < 2800 for n in lengths)
    hist.hist(lengths, bins=np.arange(0, 2801, 200), color=color,
              edgecolor=color, alpha=0.6, hatch=hatch, linewidth=1.5, label=name)
    bars = hit.bar(i, reported_hit, width=0.62, color=color,
                   edgecolor="white", hatch=hatch, linewidth=1)
    hit.bar_label(bars, labels=[f"{reported_hit:.1f}%"], padding=7,
                  fontsize=19, fontweight="bold")

hist.set(xlim=(0, 2800), ylim=(0, 192),
         xlabel="Input tokens per request", ylabel="Requests")
hist.set_xticks(np.arange(0, 2800, 500))
hist.set_yticks(np.arange(0, 176, 25))
hist.legend(loc="upper right", frameon=False)
hit.set(ylim=(0, 100), ylabel="KV-cache hit rate")
hit.set_xticks([0, 1], [s[1] for s in series])
hit.set_yticks(np.arange(0, 101, 20))
hit.yaxis.set_major_formatter(PercentFormatter(100, decimals=0))
for ax in (hist, hit):
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#c7c7c7", linewidth=1.2, linestyle="--")
    ax.tick_params(width=2, length=5)
fig.subplots_adjust(left=0.078, right=0.99, bottom=0.16, top=0.96, wspace=0.24)
output = ROOT / "docs/figures/003_workload_characteristics.svg"
fig.savefig(output, facecolor="white")
plt.close(fig)
print(f"Wrote {output}")
