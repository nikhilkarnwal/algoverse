#!/usr/bin/env python3
"""Paper figures from saved outputs (no simulator needed).

  safety_progress.(pdf|png)  from select_operating_points.py --output JSON:
      one panel per hazard (collision, red light, worst-hazard); x = mean route
      progress, y = hazard rate; every swept config as a point, the progress floor
      as a dashed line, the chosen operating point per group ringed.
  reliability.(pdf|png)      from train_state_risk.py report.json: per hazard,
      observed frequency vs mean predicted probability, raw vs Platt-calibrated.

Colors: default validated categorical palette (slot 1 blue = scalar, slot 2
orange = independent); references (none, random) in neutral gray.
"""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

TEXT, TEXT2, GRID = "#191919", "#666666", "#e5e5e5"
STYLE = {
    "scalar": ("#257de0", "o", "scalar score"),
    "independent": ("#f47230", "s", "independent thresholds"),
    "random": ("#9c9c9c", "x", "random (control)"),
}


def setup():
    plt.rcParams.update({
        "font.size": 9, "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT, "xtick.color": TEXT2,
        "ytick.color": TEXT2, "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "legend.frameon": False,
    })


def frontier(xs, ys):
    """Lower envelope: best (lowest) y reachable at cost <= x."""
    pts = sorted(zip(xs, ys))
    fx, fy, best = [], [], float("inf")
    for x, y in pts:
        if y < best:
            best = y
            fx.append(x)
            fy.append(y)
    return fx, fy


def safety_cost(sel, out, risk):
    """Hazard rate vs intervention rate (fraction of ticks braking), with frontiers."""
    panels = (("collision", "collision rate"), ("red_light_violation", "red-light violation rate"),
              ("worst_hazard", "worst-hazard rate"))
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.6), sharex=True, sharey=True)
    ref = sel["reference_none"]
    for ax, (key, title) in zip(axes, panels):
        for group, rows in sel["curves"].items():
            kind = group.split("-")[0]
            if kind == "none" or (kind != "random" and not group.endswith("-" + risk)):
                continue
            color, marker, label = STYLE[kind]
            xs = [r["intervention_rate"] for r in rows]
            ys = [r[key] for r in rows]
            ax.scatter(xs, ys, s=12, marker=marker, color=color, linewidths=1.0 if marker == "x" else 0,
                       alpha=0.45, zorder=3)
            fx, fy = frontier(xs, ys)
            ax.step(fx, fy, where="post", color=color, linewidth=2, label=label, zorder=4)
        ax.scatter([0.0], [ref[key]], s=40, marker="D", color=TEXT, label="no supervisor", zorder=5)
        ax.set_title(title, fontsize=9, color=TEXT)
        ax.set_xlabel("fraction of ticks braking")
        ax.set_ylim(bottom=0)
        ax.set_xlim(left=-0.005, right=0.2)
    axes[0].set_ylabel("rate per episode")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.04))
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    for ext in ("pdf", "png"):
        fig.savefig(out / ("safety_cost_%s.%s" % (risk, ext)), dpi=200, bbox_inches="tight")
    plt.close(fig)


def safety_progress(sel, out, risk):
    panels = (("collision", "collision rate"), ("red_light_violation", "red-light violation rate"),
              ("worst_hazard", "worst-hazard rate"))
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.5), sharex=True)
    ref = sel["reference_none"]
    for ax, (key, title) in zip(axes, panels):
        for group, rows in sel["curves"].items():
            kind = group.split("-")[0]
            if kind == "none" or (kind != "random" and not group.endswith("-" + risk)):
                continue
            color, marker, label = STYLE[kind]
            ax.scatter([r["progress"] for r in rows], [r[key] for r in rows], s=18, marker=marker,
                       color=color, linewidths=1.2 if marker == "x" else 0, alpha=0.85, label=label, zorder=3)
            best = sel["chosen"].get(group)
            if best:
                ax.scatter([best["progress"]], [best[key]], s=90, facecolors="none", edgecolors=color,
                           linewidths=2, zorder=4)
        ax.scatter([ref["progress"]], [ref[key]], s=40, marker="D", color=TEXT, label="no supervisor", zorder=5)
        ax.axvline(sel["progress_floor"], color=TEXT2, linestyle="--", linewidth=1)
        ax.set_title(title, fontsize=9, color=TEXT)
        ax.set_xlabel("mean route progress")
        ax.set_ylim(bottom=0)
    axes[0].set_ylabel("rate per episode")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.06))
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    for ext in ("pdf", "png"):
        fig.savefig(out / ("safety_progress_%s.%s" % (risk, ext)), dpi=200, bbox_inches="tight")
    plt.close(fig)


def reliability(rep, out, split):
    # Include at width=4.9in so fonts print at their set size. One shared
    # legend above the panels; ECE before/after goes in each panel title, so nothing
    # sits on top of the curves. Counts of positives belong in the paper caption.
    names = {"p_collision": "Collision", "p_red_light": "Red light"}
    fig, axes = plt.subplots(1, 2, figsize=(4.9, 2.75), sharey=True)
    handles = None
    for ax, (key, title) in zip(axes, names.items()):
        d = rep["hazards"][key][split]
        for kind, color, marker, label in (("raw", "#9c9c9c", "o", "raw"),
                                           ("calibrated", "#257de0", "s", "Platt-calibrated")):
            bins = [b for b in d[kind]["reliability"] if b.get("count")]
            ax.plot([b["mean_probability"] for b in bins], [b["observed_frequency"] for b in bins],
                    marker=marker, markersize=3.5, linewidth=1.8, color=color, label=label)
        ax.plot([0, 1], [0, 1], color=TEXT2, linestyle="--", linewidth=1, label="perfect calibration")
        ax.set_title("%s (ECE %.3f \u2192 %.3f)" % (title, d["raw"]["ece"], d["calibrated"]["ece"]),
                     fontsize=9, color=TEXT)
        ax.set_xlabel("mean predicted probability")
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.set_aspect("equal")
        handles = ax.get_legend_handles_labels()
    axes[0].set_ylabel("observed frequency")
    fig.legend(*handles, loc="upper center", ncol=3, fontsize=8, bbox_to_anchor=(0.5, 1.02))
    fig.tight_layout(rect=(0, 0, 1, 0.9), w_pad=1.0)
    for ext in ("pdf", "png"):
        fig.savefig(out / ("reliability_%s.%s" % (split, ext)), dpi=200, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selection", type=Path, help="select_operating_points.py output")
    ap.add_argument("--risk", default="model", choices=("model", "oracle"))
    ap.add_argument("--train-report", type=Path, help="train_state_risk.py report.json")
    ap.add_argument("--split", default="validation")
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    setup()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.selection:
        sel = json.loads(args.selection.read_text())
        safety_progress(sel, args.output, args.risk)
        safety_cost(sel, args.output, args.risk)
    if args.train_report:
        reliability(json.loads(args.train_report.read_text()), args.output, args.split)


if __name__ == "__main__":
    main()
