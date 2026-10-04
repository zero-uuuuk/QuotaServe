"""Draw Figure 1 as editable SVG and PNG: python docs/figure_sources/001_cache_interference.py."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle


plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial Narrow", "DejaVu Sans"],
    "font.size": 14,
    "svg.fonttype": "none",
    "hatch.linewidth": 0.45,
})
CHAT, AGENT, RED = "#287ea9", "#38864a", "#bd3c35"
CHAT_FILL, AGENT_FILL = "#cbeafa", "#d6efce"
INK, GUIDE = "#111111", "#a0a7ae"
FRAME_LW, INNER_LW, GUIDE_LW = 1.3, 0.75, 0.8
fig, ax = plt.subplots(figsize=(15, 7.95))
fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
ax.set(xlim=(0, 15), ylim=(7.95, 0))
ax.axis("off")


def label(x, y, text, size=14, color=INK, **kwargs):
    return ax.text(x, y, text, fontsize=size, color=color, va="center", **kwargs)


def box(x, y, width, height, fill, edge=INK, lw=FRAME_LW, **kwargs):
    ax.add_patch(Rectangle((x, y), width, height, facecolor=fill,
                           edgecolor=edge, linewidth=lw, **kwargs))


def arrow(x1, y1, x2, y2, color, lw=1.5):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                                mutation_scale=12, linewidth=lw, color=color))


def cache_row(y, names, new=False, reuse=False):
    for i, name in enumerate(names):
        x = 7.65 + i * 1.16
        chat = name.startswith("C")
        box(x, y, 1.16, 0.66, CHAT_FILL if chat else AGENT_FILL, edge="none", lw=0)
        if new and i < 2:
            box(x, y, 1.16, 0.66, "none", AGENT, lw=0, hatch="////")
        label(x + 0.58, y + 0.33, name, 15,
              INK, ha="center")
    # One outer frame, with lighter internal separators.
    box(7.65, y, 6 * 1.16, 0.66, "none")
    for i in range(1, 6):
        x = 7.65 + i * 1.16
        ax.plot([x, x], [y, y + 0.66], color=INK, lw=INNER_LW)
    if reuse:
        box(7.65 + 4 * 1.16, y, 2.32, 0.66, "none", AGENT, lw=1.6)
        label(7.65 + 5 * 1.16, y - 0.26, "Reuse B1–B2", 14, AGENT,
              ha="center", fontweight="bold")


label(4.4, 0.3, "(a) Application activity", 17, ha="center", fontweight="bold")
label(11.13, 0.3, "(b) Shared KV cache under global LRU", 17, ha="center", fontweight="bold")

# All event-to-cache links use the same horizontal alignment.
events = (1.525, 3.12, 4.98, 6.53)
for y in events:
    ax.plot([6.8, 7.65], [y, y], color=GUIDE, lw=GUIDE_LW, ls=(0, (4, 3)), zorder=0)

box(2.0, 0.85, 4.8, 1.35, CHAT_FILL)
box(2.14, 1.40, 4.52, 0.68, "white", lw=INNER_LW)
label(2.22, 1.13, "Chat", 17, fontweight="bold")
label(2.22, 1.58, "User: Plan a trip to Seoul.")
label(2.22, 1.94, "Assistant: Here is an itinerary …")

box(2.0, 2.45, 4.8, 2.92, AGENT_FILL)
for y in (2.91, 3.80, 4.77):
    box(2.14, y, 4.52, 0.42, "white", lw=INNER_LW)
label(2.22, 2.74, "Agent B", 17, fontweight="bold")
label(2.22, 3.13, "Assistant: Run the tests.")
label(2.22, 3.58, "Tool", 17, fontweight="bold")
label(2.22, 4.02, "Tests failed: tokenizer error.")
label(2.22, 4.55, "Agent B", 17, fontweight="bold")
label(2.22, 4.99, "Next request: Inspect the tokenizer.")

box(2.0, 5.83, 4.8, 1.02, CHAT_FILL)
box(2.14, 6.33, 4.52, 0.40, "white", lw=INNER_LW)
label(2.22, 6.1, "Chat", 17, fontweight="bold")
label(2.22, 6.55, "User: Make it vegetarian-friendly.")

arrow(0.8, 0.85, 0.8, 6.85, CHAT)
for y, text in ((0.85, "t = 0"), (6.85, "t = 20 s")):
    ax.plot([0.7, 2.0], [y, y], color=GUIDE, lw=GUIDE_LW, ls=(0, (4, 3)), zorder=0)
    label(0.66, y - 0.23 if y < 2 else y + 0.23, text, 12,
          ha="center", fontstyle="italic")
label(0.34, 3.91, "Chat\n20 s", 14, CHAT, ha="center", linespacing=1.4,
      fontweight="bold")
arrow(1.83, 2.45, 1.83, 5.37, AGENT)
label(1.33, 3.91, "Agent\n1 s", 14, AGENT, ha="center", linespacing=1.4,
      fontweight="bold")

initial = ["C1", "C2", "A1", "A2", "B1", "B2"]
updated = ["B3", "B4", "A1", "A2", "B1", "B2"]
cache_row(events[0] - 0.33, initial)
label(7.65, 2.08, "Retained for Chat’s next turn", 13)
cache_row(events[1] - 0.33, initial, reuse=True)

for x, name in ((8.23, "C1"), (9.39, "C2")):
    label(x, 3.83, "×", 23, RED, ha="center")
    label(x, 4.15, name, 12, CHAT, ha="center")
    arrow(x, 4.61, x, 4.34, RED, 1.1)
label(10.15, 4.15, "Oldest eligible blocks", 13)
cache_row(events[2] - 0.33, updated, new=True)
label(7.65, 5.53, "Evict C1–C2; allocate B3–B4", 13, RED)
cache_row(events[3] - 0.33, updated, new=True)
label(7.65, 7.08, "Miss C1–C2; recompute prefix", 13, RED)

for x, fill, text, hatch in (
    (3.2, CHAT_FILL, "Chat KV", None),
    (5.7, AGENT_FILL, "Agent KV", None),
    (8.3, AGENT_FILL, "New KV", "////"),
):
    box(x, 7.48, 0.35, 0.3, fill, AGENT if hatch else INK, hatch=hatch)
    label(x + 0.5, 7.63, text, 12.5)
label(10.9, 7.63, "×", 22, RED)
label(11.35, 7.63, "Evicted", 12.5)

output = Path(__file__).resolve().parents[1] / "figures" / "001_cross_application_cache_interference"
for extension in ("svg", "png"):
    fig.savefig(output.with_suffix(f".{extension}"), dpi=240, facecolor="white")
plt.close(fig)
print(f"Wrote {output.name}.svg and .png")
