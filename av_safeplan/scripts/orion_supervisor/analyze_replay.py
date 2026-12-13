#!/usr/bin/env python3
"""Score Nikhil's logged ORION episodes (offline replay) with the frozen risk model.

Input: the OUT dir of replay_orion_features.py (manifest.json + <episode>.jsonl.gz) and
models_v1/risk_model.json. Output: OUT_DIR/report.json and OUT_DIR/per_episode.csv.

Usage: PYTHONPATH=src analyze_replay.py REPLAY_DIR RISK_MODEL_JSON OUT_DIR

Labels (same rule as the Behavior Agent study, horizon from risk_model.json):
  y(t) = 1 if the episode's first contact of the given kind happens in (t, t + H].
  Ticks at or after the first contact of ANY kind are dropped (post-contact state).
  Episodes with no contact: the last H seconds are dropped (censored, outcome unknown).
Light state is not logged, so light features are "no light" and only p_collision is
meaningful; p_red_light is reported only to show what the scalar score adds.
"""
import csv
import gzip
import json
import sys
from pathlib import Path

import numpy as np


def rankdata(a):
    """Average ranks with ties (scipy.stats.rankdata 'average'), numpy only."""
    a = np.asarray(a, float)
    sorter = np.argsort(a, kind="mergesort")
    inv = np.empty_like(sorter); inv[sorter] = np.arange(len(a))
    a_s = a[sorter]
    obs = np.r_[True, a_s[1:] != a_s[:-1]]
    dense = obs.cumsum()[inv]
    count = np.r_[np.nonzero(obs)[0], len(obs)]
    return 0.5 * (count[dense] + count[dense - 1] + 1)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from av_safeplan.experiments.risk_model import score_hazard  # noqa: E402

SCALAR = dict(w_c=0.25, w_r=0.75, tau=0.03)     # frozen Behavior-Agent operating points
INDEP = dict(tau_c=0.05, tau_r=0.05)
RNG = np.random.default_rng(0)
N_BOOT = 500


def auroc(score, y):
    y = np.asarray(y, bool)
    n1, n0 = y.sum(), (~y).sum()
    if n1 == 0 or n0 == 0:
        return float("nan")
    r = rankdata(score)
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def main(replay_dir, model_path, out_dir):
    HERE = Path(out_dir); HERE.mkdir(parents=True, exist_ok=True)
    replay_dir = Path(replay_dir)
    model = json.loads(Path(model_path).read_text())
    H = float(model["horizon_s"])
    hz = model["hazards"]
    manifest = json.loads((replay_dir / "manifest.json").read_text())

    eps = []
    for e in manifest["episodes"]:
        if "skipped" in e:
            continue
        rows = [json.loads(l) for l in gzip.open(replay_dir / (e["name"] + ".jsonl.gz"), "rt")]
        t = np.array([r["t"] for r in rows])
        X = {k: np.array([[r["features"][n] for n in spec["features"]] for r in rows]) for k, spec in hz.items()}
        p_c = score_hazard(hz["p_collision"], X["p_collision"])
        p_r = score_hazard(hz["p_red_light"], X["p_red_light"])
        first_any = first_veh = None
        for r in rows:
            for c in r["collisions"] or []:
                typ = str(c.get("other_type", ""))
                if first_any is None:
                    first_any = r["t"]
                if first_veh is None and typ.startswith("vehicle"):
                    first_veh = r["t"]
        feats = {n: np.array([r["features"][n] for r in rows]) for n in ("ego_speed", "lead_present", "lead_ttc", "lead_gap")}
        eps.append(dict(name=e["name"], t=t, p_c=p_c, p_r=p_r, first_any=first_any, first_veh=first_veh,
                        types=e.get("collision_types", []), feats=feats))

    def labelled(ep, kind):
        t = ep["t"]
        first = ep["first_veh"] if kind == "vehicle" else ep["first_any"]
        if ep["first_any"] is not None:
            keep = t < ep["first_any"]
        else:
            keep = t <= t[-1] - H
        y = np.zeros(len(t), bool) if first is None else (t < first) & (t >= first - H)
        return keep, y

    report = {"horizon_s": H, "operating_points": {"scalar": SCALAR, "independent": INDEP},
              "model_sha256_note": "models_v1/risk_model.json (sha256 9a8b1f05...)"}
    n_ticks = sum(len(e["t"]) for e in eps)
    dt = np.median(np.concatenate([np.diff(e["t"]) for e in eps if len(e["t"]) > 1]))
    report["data"] = {
        "episodes": len(eps), "ticks": int(n_ticks), "median_dt_s": float(dt),
        "sim_hours": float(sum(e["t"][-1] - e["t"][0] for e in eps) / 3600),
        "episodes_any_contact": sum(e["first_any"] is not None for e in eps),
        "episodes_vehicle_contact": sum(e["first_veh"] is not None for e in eps),
        "first_contact_types": {},
    }
    for e in eps:
        for ty in e["types"]:
            report["data"]["first_contact_types"][ty] = report["data"]["first_contact_types"].get(ty, 0) + 1

    def fires(ep, rule):
        if rule == "scalar":
            return SCALAR["w_c"] * ep["p_c"] + SCALAR["w_r"] * ep["p_r"] > SCALAR["tau"]
        if rule == "independent":
            return (ep["p_c"] > INDEP["tau_c"]) | (ep["p_r"] > INDEP["tau_r"])
        if rule == "independent_collision_only":
            return ep["p_c"] > INDEP["tau_c"]
        if isinstance(rule, float):
            return ep["p_c"] > rule
        raise ValueError(rule)

    for kind in ("vehicle", "any"):
        sc, ys, ttc_s, spd_s, grp = [], [], [], [], []
        for gi, ep in enumerate(eps):
            keep, y = labelled(ep, kind)
            sc.append(ep["p_c"][keep]); ys.append(y[keep]); grp.append(np.full(keep.sum(), gi))
            ttc = np.where(ep["feats"]["lead_present"] > 0.5, -ep["feats"]["lead_ttc"], -1e9)
            ttc_s.append(ttc[keep]); spd_s.append(ep["feats"]["ego_speed"][keep])
        sc, ys, ttc_s, spd_s, grp = map(np.concatenate, (sc, ys, ttc_s, spd_s, grp))
        boot = []
        members = [np.flatnonzero(grp == g) for g in range(len(eps))]
        for _ in range(N_BOOT):
            pick = RNG.integers(0, len(eps), len(eps))
            idx = np.concatenate([members[g] for g in pick])
            boot.append(auroc(sc[idx], ys[idx]))
        shuffled = []
        for _ in range(20):                # negative control: shuffle scores within episodes
            s2 = sc.copy()
            for g in np.unique(grp):
                m = grp == g
                s2[m] = RNG.permutation(s2[m])
            shuffled.append(auroc(s2, ys))
        report["tick_level_" + kind] = {
            "labelled_ticks": int(len(ys)), "positive_ticks": int(ys.sum()),
            "auroc_p_collision": auroc(sc, ys),
            "auroc_95ci_episode_bootstrap": [float(np.nanpercentile(boot, 2.5)), float(np.nanpercentile(boot, 97.5))],
            "control_auroc_shuffled_within_episode_mean": float(np.mean(shuffled)),
            "baseline_auroc_neg_lead_ttc": auroc(ttc_s, ys),
            "baseline_auroc_ego_speed": auroc(spd_s, ys),
        }

    # Event level and firing cost at the frozen operating points, then at matched budgets.
    def event_stats(rule, kind="vehicle"):
        hit, lead, n_ev, fired_ticks, ticks, clean_fires, clean_min = 0, [], 0, 0, 0, 0, 0.0
        for ep in eps:
            keep, _ = labelled(ep, kind)
            f = fires(ep, rule)
            fired_ticks += int(f[keep].sum()); ticks += int(keep.sum())
            first = ep["first_veh"] if kind == "vehicle" else ep["first_any"]
            if first is not None and (ep["first_any"] == first):
                n_ev += 1
                w = (ep["t"] < first) & (ep["t"] >= first - H)
                if f[w].any():
                    hit += 1
                    lead.append(float(first - ep["t"][w][np.argmax(f[w])]))
            if ep["first_any"] is None:
                clean_fires += int(f[keep].sum())
                clean_min += float(keep.sum() * dt / 60)
        return {"events": n_ev, "events_with_fire_within_H": hit,
                "event_recall": hit / n_ev if n_ev else None,
                "median_lead_s": float(np.median(lead)) if lead else None,
                "tick_fire_rate": fired_ticks / ticks if ticks else None,
                "fire_ticks_per_min_no_contact_episodes": clean_fires / clean_min if clean_min else None}

    report["frozen_operating_points"] = {r: event_stats(r) for r in ("scalar", "independent", "independent_collision_only")}
    report["p_red_light_max"] = float(max(e["p_r"].max() for e in eps))
    report["p_red_light_contrib_to_scalar_max"] = SCALAR["w_r"] * report["p_red_light_max"]

    all_pc = np.concatenate([e["p_c"][labelled(e, "vehicle")[0]] for e in eps])
    report["matched_budget_collision_threshold"] = {}
    for b in (0.01, 0.02, 0.05, 0.10):
        thr = float(np.quantile(all_pc, 1 - b))
        st = event_stats(thr)
        st["threshold_p_c"] = thr
        report["matched_budget_collision_threshold"][str(b)] = st

    # Episodes repeat routes: bootstrap the vehicle AUROC over routes as well.
    import re
    route_of = [m.group(1) if (m := re.search(r"route-?(\d+)", e["name"])) else e["name"] for e in eps]
    sc, ys, rr = [], [], []
    for ep, r in zip(eps, route_of):
        keep, y = labelled(ep, "vehicle")
        sc.append(ep["p_c"][keep]); ys.append(y[keep]); rr += [r] * int(keep.sum())
    sc, ys, rr = np.concatenate(sc), np.concatenate(ys), np.array(rr)
    ur = np.unique(rr); mem = {r: np.flatnonzero(rr == r) for r in ur}; bs = []
    for _ in range(N_BOOT):
        idx = np.concatenate([mem[r] for r in RNG.choice(ur, len(ur))]); bs.append(auroc(sc[idx], ys[idx]))
    report["data"]["distinct_routes"] = int(len(ur))
    report["tick_level_vehicle"]["auroc_95ci_route_bootstrap"] = [float(np.nanpercentile(bs, 2.5)), float(np.nanpercentile(bs, 97.5))]

    # ---- Controls added after the first pass (13 Dec) ----
    # (1) p_red_light on labelled ticks: lights are not logged, so any mass here is extrapolation.
    pr_lab = np.concatenate([e["p_r"][labelled(e, "vehicle")[0]] for e in eps])
    report["p_red_light_labelled"] = {"max": float(pr_lab.max()), "frac_gt_0.05": float((pr_lab > 0.05).mean()),
                                      "frac_scalar_term_gt_tau": float((SCALAR["w_r"] * pr_lab > SCALAR["tau"]).mean())}
    # (2) Moving ticks only: ORION is stopped most of the time, so speed alone separates a lot.
    for vmin in (0.5, 2.0):
        sc, ys, sp = [], [], []
        for ep in eps:
            keep, y = labelled(ep, "vehicle")
            m = keep & (ep["feats"]["ego_speed"] > vmin)
            sc.append(ep["p_c"][m]); ys.append(y[m]); sp.append(ep["feats"]["ego_speed"][m])
        sc, ys, sp = map(np.concatenate, (sc, ys, sp))
        report["moving_ticks_speed_gt_%s" % vmin] = {"ticks": int(len(ys)), "positives": int(ys.sum()),
            "auroc_p_collision": auroc(sc, ys), "auroc_ego_speed": auroc(sp, ys)}
    # (3) Event-recall controls at each matched budget: a speed-only trigger at the same budget,
    #     and the model's own fire pattern circularly shifted inside each episode (keeps the
    #     amount and clustering of firing, breaks its timing relative to the contact).
    all_sp = np.concatenate([e["feats"]["ego_speed"][labelled(e, "vehicle")[0]] for e in eps])
    def recall_of(fire_fn):
        hit = n = 0
        for ep in eps:
            if ep["first_veh"] is None or ep["first_any"] != ep["first_veh"]:
                continue
            n += 1
            w = (ep["t"] < ep["first_veh"]) & (ep["t"] >= ep["first_veh"] - H)
            hit += bool(fire_fn(ep)[w].any())
        return hit / n
    ctrl = {}
    for b in (0.01, 0.02, 0.05, 0.10):
        thr = float(np.quantile(all_pc, 1 - b)); vthr = float(np.quantile(all_sp, 1 - b))
        shifted = []
        for _ in range(50):
            def shift(ep, thr=thr):
                keep, _ = labelled(ep, "vehicle"); f = ep["p_c"] > thr
                idx = np.flatnonzero(keep)
                out = np.zeros_like(f)
                if len(idx):
                    out[idx] = np.roll(f[idx], RNG.integers(0, len(idx)))
                return out
            shifted.append(recall_of(shift))
        ctrl[str(b)] = {"model_event_recall": recall_of(lambda ep, thr=thr: ep["p_c"] > thr),
                        "speed_only_event_recall": recall_of(lambda ep, v=vthr: ep["feats"]["ego_speed"] > v),
                        "speed_threshold_mps": vthr,
                        "circular_shift_event_recall_mean": float(np.mean(shifted)),
                        "circular_shift_event_recall_p95": float(np.percentile(shifted, 95))}
    report["event_recall_controls"] = ctrl

    with open(HERE / "per_episode.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["episode", "seconds", "first_contact_s", "first_vehicle_contact_s", "types", "max_p_c",
                    "scalar_fire_ticks", "indep_fire_ticks", "max_p_c_in_H_before_vehicle_contact"])
        for ep in eps:
            win = ""
            if ep["first_veh"] is not None:
                m = (ep["t"] < ep["first_veh"]) & (ep["t"] >= ep["first_veh"] - H)
                win = "%.4f" % ep["p_c"][m].max() if m.any() else ""
            w.writerow([ep["name"], "%.1f" % (ep["t"][-1] - ep["t"][0]), ep["first_any"], ep["first_veh"],
                        "|".join(ep["types"]), "%.4f" % ep["p_c"].max(), int(fires(ep, "scalar").sum()),
                        int(fires(ep, "independent").sum()), win])
    (HERE / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
