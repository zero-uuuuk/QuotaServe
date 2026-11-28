"""Plot BurstGPT Chat waits and TraceLab v1 Table 7 individual tool times."""

import argparse
from io import StringIO
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--summary", type=Path, default=ROOT / "results/burstgpt/chat_wait_summary.json"
    )
    parser.add_argument(
        "--output-dir", type=Path, default=ROOT / "results/comparison"
    )
    args = parser.parse_args()
    chat = json.loads(args.summary.read_text())["gap"]
    if not 0 < chat["p50_s"] <= chat["p90_s"]:
        raise ValueError("Chat wait percentiles must be positive and ordered")

    series = (
        (1, ("Chat", "Post-response wait", "(BurstGPT)"), chat["p50_s"], chat["p90_s"], "#6f8fc4"),
        (0, ("Agent", "Tool execution", "(TraceLab)"), 0.3, 13.6, "#57a865"),
    )
    plt.rcParams.update(
        {
            "font.family": "DejaVu Serif",
            "font.size": 12,
            "svg.fonttype": "none",
            "axes.linewidth": 1.1,
        }
    )
    fig, (labels, ax) = plt.subplots(
        ncols=2,
        sharey=True,
        figsize=(9, 3.5),
        width_ratios=(1, 4),
        layout="constrained",
    )
    labels.set_axis_off()
    for y, lines, lo, hi, color in series:
        for line, offset in zip(lines, (14, 0, -14)):
            labels.annotate(
                line,
                (1, y),
                xycoords=labels.get_yaxis_transform(),
                xytext=(0, offset),
                textcoords="offset points",
                ha="right",
                va="center",
            )
        ax.plot([lo, hi], [y, y], color=color, lw=2.5)
        ax.scatter(lo, y, s=85, marker="o", color=color, zorder=3)
        ax.scatter(
            hi, y, s=90, marker="D", facecolor="white", edgecolor=color,
            linewidth=2, zorder=3,
        )
        for x in (lo, hi):
            ax.annotate(
                f"{x:,.0f} s" if x == int(x) else f"{x:g} s",
                (x, y),
                xytext=(0, 12),
                textcoords="offset points",
                ha="center",
            )

    ax.set(xscale="log", xlim=(0.1, 10000), ylim=(-0.55, 1.65), yticks=[])
    ax.set_xticks(
        [0.1, 1, 10, 100, 1000, 10000], ["0.1", "1", "10", "100", "1,000", "10,000"]
    )
    ax.set_xlabel("Duration (s, logarithmic scale)")
    ax.grid(axis="x", which="major", color="#cccccc", ls="--", lw=0.8)
    ax.set_axisbelow(True)
    ax.legend(
        handles=[
            Line2D([], [], color="#333333", marker="o", linestyle="none", label="Median"),
            Line2D(
                [], [], color="#333333", marker="D", markerfacecolor="white",
                linestyle="none", label="90th percentile",
            ),
        ],
        loc="upper left",
        ncol=2,
        frameon=False,
        fontsize=11,
    )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / "chat_wait_and_agent_tool_time"
    fig.savefig(output.with_suffix(".png"), dpi=240, bbox_inches="tight")
    svg = StringIO()
    fig.savefig(svg, format="svg", dpi=240, bbox_inches="tight")
    svg_text = "\n".join(line.rstrip() for line in svg.getvalue().splitlines())
    output.with_suffix(".svg").write_text(svg_text + "\n", encoding="utf-8")
    plt.close(fig)
    print(f"Wrote {output}.{{png,svg}}")


if __name__ == "__main__":
    main()
