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
    fig.text(0.99, 0.01, "dashed: progress floor; ringed: chosen on validation; n=%d paired episodes"
             % sel["n_paired_episodes"], ha="right", fontsize=7, color=TEXT2)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    for ext in ("pdf", "png"):
        fig.savefig(out / ("safety_progress_%s.%s" % (risk, ext)), dpi=200, bbox_inches="tight")
    plt.close(fig)


def reliability(rep, out, split):
    names = {"p_collision": "collision", "p_red_light": "red light"}
    fig, axes = plt.subplots(1, 2, figsize=(5.6, 2.7), sharey=True)
    for ax, (key, title) in zip(axes, names.items()):
        d = rep["hazards"][key][split]
        for kind, color, marker, label in (("raw", "#9c9c9c", "o", "raw"),
                                           ("calibrated", "#257de0", "s", "Platt-calibrated")):
            bins = [b for b in d[kind]["reliability"] if b.get("count")]
            ax.plot([b["mean_probability"] for b in bins], [b["observed_frequency"] for b in bins],
                    marker=marker, markersize=4, linewidth=2, color=color,
                    label="%s (ECE %.3f)" % (label, d[kind]["ece"]))
        ax.plot([0, 1], [0, 1], color=TEXT2, linestyle="--", linewidth=1)
        ax.set_title("%s (%s, %d of %d ticks positive)" % (title, split, d["positives"], d["n"]), fontsize=9, color=TEXT)
        ax.set_xlabel("mean predicted probability")
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.legend(loc="upper left", fontsize=7)
    axes[0].set_ylabel("observed frequency")
    fig.tight_layout()
    for ext in ("pdf", "png"):
        fig.savefig(out / ("reliability_%s.%s" % (split, ext)), dpi=200, bbox_inches="tight")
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
        safety_progress(json.loads(args.selection.read_text()), args.output, args.risk)
    if args.train_report:
        reliability(json.loads(args.train_report.read_text()), args.output, args.split)


if __name__ == "__main__":
    main()
