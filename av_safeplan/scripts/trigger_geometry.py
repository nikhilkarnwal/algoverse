#!/usr/bin/env python3
"""Why the scalar and independent triggers tie: decision-boundary geometry on real ticks.

Usage: PYTHONPATH=<av_safeplan/src> trigger_geometry.py TEST_TICKS_DIR RISK_MODEL SELECTION_DIR OUT_DIR
  TEST_TICKS_DIR  test_v1 (seed*/Town*/none/ticks/*.jsonl.gz; Behavior Agent, no supervisor)
  SELECTION_DIR   selection_v1 (primary.json, budget0.05.json, budget0.08.json)

A scalar trigger w_c*p_c + w_r*p_r > tau fires, when one risk is ~0, exactly when the other
exceeds its 'effective threshold' tau/w_c or tau/w_r. So it equals the independent trigger
E = (p_c > tau/w_c) or (p_r > tau/w_r) everywhere except where both risks are elevated.
We decompose every tick on which the frozen scalar (S) and frozen independent (I) triggers
disagree into:
  geometry   S != E: the linear vs L-shaped boundary matters (both risks elevated)
  allocation S == E != I: same boundary shape, different per-hazard thresholds
Open-loop on no-supervisor ticks (the states the supervisors would first see).
Labels: tick positive for a hazard if that hazard's first event is within the next 2 s
(40 ticks); ticks after an episode's first hazard event are dropped, as in training.
"""
import glob
import gzip
import json
import sys
from pathlib import Path

import numpy as np

from av_safeplan.experiments.features import FEATURE_NAMES
from av_safeplan.experiments.risk_model import score_hazard

H = 40
SETS = {"indist": ("Town01", "Town02", "Town03", "Town04"), "town05": ("Town05",)}


def load_set(root, towns):
    X, yc, yr, fam, ep = [], [], [], [], []
    for town in towns:
        for f in sorted(glob.glob(str(Path(root) / "seed*" / town / "none" / "ticks" / "*.jsonl.gz"))):
            T = [json.loads(l) for l in gzip.open(f, "rt")]
            ev = [set(t.get("events", [])) for t in T]
            first = {h: next((i for i, e in enumerate(ev) if h in e), None) for h in ("collision", "red_light_violation")}
            stop = min([v for v in first.values() if v is not None] or [len(T)])
            name = Path(f).name
            family = name.split("-s")[0].split("-", 1)[1]
            for i in range(min(stop, len(T))):
                X.append([T[i]["features"][k] for k in FEATURE_NAMES])
                yc.append(first["collision"] is not None and i < first["collision"] <= i + H)
                yr.append(first["red_light_violation"] is not None and i < first["red_light_violation"] <= i + H)
                fam.append(family)
                ep.append(name)
    return np.array(X), np.array(yc), np.array(yr), np.array(fam), np.array(ep)


def rules(selection_dir):
    out = {}
    for tag, f in (("primary", "primary.json"), ("budget0.05", "budget0.05.json"), ("budget0.08", "budget0.08.json")):
        d = json.loads((Path(selection_dir) / f).read_text())["chosen"]
        s, i = d["scalar-model"]["condition"], d["independent-model"]["condition"]
        out[tag] = dict(w_c=s["w_c"], w_r=s["w_r"], tau=s["tau"], tau_c=i["tau_c"], tau_r=i["tau_r"],
                        eff_c=s["tau"] / s["w_c"], eff_r=s["tau"] / s["w_r"])
    return out


def analyse(pc, pr, yc, yr, fam, r):
    S = r["w_c"] * pc + r["w_r"] * pr > r["tau"]
    I = (pc > r["tau_c"]) | (pr > r["tau_r"])
    E = (pc > r["eff_c"]) | (pr > r["eff_r"])
    dis = S != I
    geo = dis & (S != E)
    alloc = dis & (S == E)
    res = {"ticks": int(len(pc)), "scalar_fire": float(S.mean()), "indep_fire": float(I.mean()),
           "disagree": float(dis.mean()), "disagree_geometry": float(geo.mean()),
           "disagree_allocation": float(alloc.mean()),
           "share_of_disagreement_from_geometry": float(geo.sum() / max(dis.sum(), 1)),
           "scalar_vs_effective_mismatch": float((S != E).mean()),
           "both_risks_above_0.02": float(((pc > 0.02) & (pr > 0.02)).mean()),
           "scalar_only": float((S & ~I).mean()), "indep_only": float((I & ~S).mean()),
           "scalar_only_red_driven": float(((S & ~I) & (pr * r["w_r"] > pc * r["w_c"])).sum() / max((S & ~I).sum(), 1)),
           "indep_only_collision_driven": float(((I & ~S) & (pc > r["tau_c"])).sum() / max((I & ~S).sum(), 1)),
           "pos_collision_ticks": int(yc.sum()), "pos_red_ticks": int(yr.sum()),
           "recall_collision": {"scalar": float(S[yc].mean()), "indep": float(I[yc].mean())},
           "recall_red": {"scalar": float(S[yr].mean()), "indep": float(I[yr].mean())},
           "fire_on_negative_ticks": {"scalar": float(S[~(yc | yr)].mean()), "indep": float(I[~(yc | yr)].mean())}}
    res["by_family"] = {}
    for f in sorted(set(fam)):
        m = fam == f
        res["by_family"][f] = {"ticks": int(m.sum()), "disagree": float(dis[m].mean()),
                               "share_geometry": float(geo[m].sum() / max(dis[m].sum(), 1)),
                               "both_risks_above_0.02": float(((pc[m] > 0.02) & (pr[m] > 0.02)).mean())}
    return res


def plot(data, R, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    pc, pr, yc, yr = data
    lo = 1e-5
    fig, axes = plt.subplots(1, 2, figsize=(8.6, 4.0))
    for ax, tag in zip(axes, ("primary", "budget0.05")):
        r = R[tag]
        neg = ~(yc | yr)
        ax.hexbin(np.log10(np.clip(pc[neg], lo, 1)), np.log10(np.clip(pr[neg], lo, 1)), gridsize=55,
                  bins="log", cmap="Greys", mincnt=1, linewidths=0)
        ax.scatter(np.log10(np.clip(pc[yc], lo, 1)), np.log10(np.clip(pr[yc], lo, 1)), s=3, color="#f47230",
                   alpha=0.5, linewidths=0, label="collision within 2 s")
        ax.scatter(np.log10(np.clip(pc[yr], lo, 1)), np.log10(np.clip(pr[yr], lo, 1)), s=3, color="#257de0",
                   alpha=0.5, linewidths=0, label="red-light violation within 2 s")
        xs = np.logspace(np.log10(lo), 0, 400)
        ys = (r["tau"] - r["w_c"] * xs) / r["w_r"]
        ok = ys > lo
        ax.plot(np.log10(xs[ok]), np.log10(ys[ok]), color="#1a1a1a", lw=1.6, label="scalar boundary")
        ax.plot([np.log10(r["tau_c"])] * 2, [np.log10(lo), np.log10(r["tau_r"])], color="#7a3cc8", lw=1.6, ls="--")
        ax.plot([np.log10(lo), np.log10(r["tau_c"])], [np.log10(r["tau_r"])] * 2, color="#7a3cc8", lw=1.6, ls="--",
                label="independent boundary")
        ax.set_xlim(np.log10(lo), 0); ax.set_ylim(np.log10(lo), 0)
        ax.set_xlabel("p_collision (log10)"); ax.set_ylabel("p_red_light (log10)")
        name = {"primary": "primary operating points", "budget0.05": "braking budget 5%"}[tag]
        ax.set_title("%s\nscalar acts like (%.2f, %.2f); independent (%.2f, %.2f)" % (
            name, r["eff_c"], r["eff_r"], r["tau_c"], r["tau_r"]), fontsize=8)
        ax.spines[["top", "right"]].set_visible(False)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, fontsize=7, frameon=False, loc="lower center", ncol=4, markerscale=3)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    for ext in ("pdf", "png"):
        fig.savefig(out / ("trigger_geometry.%s" % ext), dpi=200)


def main():
    root, model_path, sel, out = sys.argv[1:5]
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    hz = json.loads(Path(model_path).read_text())["hazards"]
    R = rules(sel)
    report = {"rules": R}
    keep = None
    for s, towns in SETS.items():
        X, yc, yr, fam, ep = load_set(root, towns)
        pc, pr = score_hazard(hz["p_collision"], X), score_hazard(hz["p_red_light"], X)
        report[s] = {"episodes": int(len(set(ep))), **{tag: analyse(pc, pr, yc, yr, fam, r) for tag, r in R.items()}}
        if s == "indist":
            keep = (pc, pr, yc, yr)
    (out / "report.json").write_text(json.dumps(report, indent=1))
    plot(keep, R, out)
    for s in SETS:
        print("==", s, "episodes", report[s]["episodes"])
        for tag in R:
            a = report[s][tag]
            print("  %-10s fire S %.3f I %.3f | disagree %.3f (geometry %.3f, allocation %.3f; geometry share %.2f) | "
                  "both>0.02 %.3f | recall coll S %.2f I %.2f, red S %.2f I %.2f | fire on neg S %.3f I %.3f" % (
                      tag, a["scalar_fire"], a["indep_fire"], a["disagree"], a["disagree_geometry"],
                      a["disagree_allocation"], a["share_of_disagreement_from_geometry"], a["both_risks_above_0.02"],
                      a["recall_collision"]["scalar"], a["recall_collision"]["indep"], a["recall_red"]["scalar"],
                      a["recall_red"]["indep"], a["fire_on_negative_ticks"]["scalar"], a["fire_on_negative_ticks"]["indep"]))
            for f, b in a["by_family"].items():
                print("      %-15s disagree %.3f geometry share %.2f both>0.02 %.3f" % (f, b["disagree"], b["share_geometry"], b["both_risks_above_0.02"]))


if __name__ == "__main__":
    main()
