#!/usr/bin/env python3
"""Granular analysis of the ORION supervisor pilot (12 runs, 4 Town12 routes x none/scalar/independent).

Usage: PYTHONPATH=<av_safeplan/src> analyze_pilot.py PILOT_RUNS BA_TICKS_DIR RISK_MODEL OUT_DIR
  PILOT_RUNS   orion_pilot_v1/runs (route<ID>-<variant>-seed1/supervisor_ticks.jsonl, simulation_results.json)
  BA_TICKS_DIR test_v1/seed11/<Town>/none/ticks/*.jsonl.gz (Behavior Agent, no supervisor, test seed 11)
  RISK_MODEL   models_v1/risk_model.json (the frozen model both studies use)

Sections (all numbers go to OUT_DIR/report.json):
  integrity    logged risks == risks recomputed from logged features (one scoring path)
  determinism  where paired variants' trajectories first diverge vs first intervention
  efficacy     does an intervention actually slow the car (speed 0.5 s after onset)
  replay       open-loop firing rate of both frozen triggers on every tick, ORION vs Behavior Agent
  shift        feature / risk distributions ORION vs Behavior Agent
  events       timelines around each official infraction and the first guardrail contact
  junction     how much of p_collision comes from the junction 'lead' rule (oncoming traffic)
"""
import glob
import gzip
import json
import re
import sys
from pathlib import Path

import numpy as np

from av_safeplan.experiments.features import FEATURE_NAMES
from av_safeplan.experiments.risk_model import score_hazard

SCALAR = dict(w_c=0.25, w_r=0.75, tau=0.03)
INDEP = dict(tau_c=0.05, tau_r=0.05)
DT = 0.05


def fires_scalar(pc, pr, w_c=SCALAR["w_c"], w_r=SCALAR["w_r"], tau=SCALAR["tau"]):
    return w_c * pc + w_r * pr > tau


def fires_indep(pc, pr, tau_c=INDEP["tau_c"], tau_r=INDEP["tau_r"]):
    return (pc > tau_c) | (pr > tau_r)


def load_orion(runs):
    out = {}
    for d in sorted(Path(runs).glob("route*-*-seed1")):
        m = re.match(r"route(\d+)-(none|scalar|independent)-seed1$", d.name)
        if not m:
            continue
        ticks, coll = [], []
        for line in (d / "supervisor_ticks.jsonl").read_text().splitlines():
            e = json.loads(line)
            if e["event"] == "tick":
                ticks.append(e)
            elif e["event"] == "collision":
                coll.append(e)
        X = np.array([[t["features"][k] for k in FEATURE_NAMES] for t in ticks])
        res = json.loads((d / "simulation_results.json").read_text())["_checkpoint"]["records"][0]
        out[(m.group(1), m.group(2))] = dict(
            X=X, pc=np.array([t["risks"]["p_collision"] for t in ticks]),
            pr=np.array([t["risks"]["p_red_light"] for t in ticks]),
            t=np.array([t["game_time"] for t in ticks]), frame=np.array([t["frame"] for t in ticks]),
            xy=np.array([[t["x"], t["y"]] for t in ticks]),
            interv=np.array([t["intervened"] for t in ticks]), reason=[t["reason"] for t in ticks],
            base_thr=np.array([t["base"]["throttle"] for t in ticks]),
            base_brk=np.array([t["base"]["brake"] for t in ticks]),
            fin_brk=np.array([t["final"]["brake"] for t in ticks]),
            fin_thr=np.array([t["final"]["throttle"] for t in ticks]),
            light=[(t["light_id"], t["light_state"]) for t in ticks], coll=coll, result=res)
    return out


def load_ba(ba_dir):
    rows, eps = [], []
    for f in sorted(glob.glob(str(Path(ba_dir) / "*" / "none" / "ticks" / "*.jsonl.gz"))):
        ep = [json.loads(l) for l in gzip.open(f, "rt")]
        eps.append((Path(f).name, len(ep), [ev for t in ep for ev in t.get("events", [])]))
        rows.extend([t["features"][k] for k in FEATURE_NAMES] for t in ep)
    return np.array(rows), eps


def score(model, X):
    hz = model["hazards"]
    return score_hazard(hz["p_collision"], X), score_hazard(hz["p_red_light"], X)


def col(X, name):
    return X[:, FEATURE_NAMES.index(name)]


def q(a, qs=(0.5, 0.9, 0.99, 0.999, 1.0)):
    return {str(k): float(np.quantile(a, k)) for k in qs}


def section_integrity(orion, model):
    out = {}
    for k, r in orion.items():
        pc, pr = score(model, r["X"])
        out["%s-%s" % k] = {"max_abs_dpc": float(np.abs(pc - r["pc"]).max()),
                            "max_abs_dpr": float(np.abs(pr - r["pr"]).max()),
                            "final_matches_rule": bool(np.all(
                                (r["fin_brk"][r["interv"]] >= 1.0 - 1e-9) & (r["fin_thr"][r["interv"]] == 0.0)))}
        if k[1] != "none":
            rule = fires_scalar(r["pc"], r["pr"]) if k[1] == "scalar" else fires_indep(r["pc"], r["pr"])
            out["%s-%s" % k]["interventions_equal_rule"] = bool(np.array_equal(rule, r["interv"]))
    return out


def section_determinism(orion):
    out = {}
    for route in sorted({k[0] for k in orion}):
        for a, b in (("none", "scalar"), ("none", "independent"), ("scalar", "independent")):
            A, B = orion[(route, a)], orion[(route, b)]
            n = min(len(A["t"]), len(B["t"]))
            d = np.linalg.norm(A["xy"][:n] - B["xy"][:n], axis=1)
            div = np.flatnonzero(d > 0.05)
            first_iv = [np.flatnonzero(X["interv"][:n]) for X in (A, B)]
            first_iv = min([int(f[0]) for f in first_iv if len(f)] or [None]) if any(len(f) for f in first_iv) else None
            out["%s %s-vs-%s" % (route, a, b)] = {
                "ticks_compared": n, "first_divergence_tick": int(div[0]) if len(div) else None,
                "first_divergence_s": float(A["t"][div[0]]) if len(div) else None,
                "first_intervention_tick": first_iv,
                "diverged_before_any_intervention": bool(len(div) and (first_iv is None or div[0] < first_iv)),
                "max_pos_diff_m": float(d.max()), "final_pos_diff_m": float(d[-1]),
                "identical_features_until": int(np.flatnonzero(np.any(np.abs(A["X"][:n] - B["X"][:n]) > 1e-6, axis=1))[0])
                if np.any(np.abs(A["X"][:n] - B["X"][:n]) > 1e-6) else n}
    return out


def section_efficacy(orion):
    out = {}
    for k, r in orion.items():
        on = np.flatnonzero(r["interv"] & ~np.r_[False, r["interv"][:-1]])
        speed = col(r["X"], "ego_speed")
        ev = []
        for i in on:
            j = min(i + 10, len(speed) - 1)
            ev.append({"t": float(r["t"][i]), "v0": float(speed[i]), "v_plus_0.5s": float(speed[j]),
                       "run_len_ticks": int(np.argmin(r["interv"][i:]) if not r["interv"][i:].all() else len(r["interv"]) - i),
                       "base_throttle": float(r["base_thr"][i]), "base_brake": float(r["base_brk"][i]),
                       "reason": r["reason"][i], "pc": float(r["pc"][i]), "pr": float(r["pr"][i])})
        if ev:
            out["%s-%s" % k] = {"onsets": len(ev), "ticks": int(r["interv"].sum()),
                                "base_already_braking_frac": float(np.mean([e["base_brake"] > 0.5 for e in ev])),
                                "moving_onsets": [e for e in ev if e["v0"] > 0.5][:20],
                                "all_onsets_first20": ev[:20]}
    return out


def section_replay(orion, model, Xba):
    out = {}
    pcb, prb = score(model, Xba)
    out["behavior_agent_none_test_s11"] = {
        "ticks": len(Xba), "scalar_fire": float(fires_scalar(pcb, prb).mean()),
        "indep_fire": float(fires_indep(pcb, prb).mean()),
        "indep_fire_collision": float((pcb > INDEP["tau_c"]).mean()), "indep_fire_red": float((prb > INDEP["tau_r"]).mean())}
    for k, r in orion.items():
        if k[1] != "none":
            continue
        out["orion_%s_none" % k[0]] = {
            "ticks": len(r["t"]), "scalar_fire": float(fires_scalar(r["pc"], r["pr"]).mean()),
            "indep_fire": float(fires_indep(r["pc"], r["pr"]).mean()),
            "indep_fire_collision": float((r["pc"] > INDEP["tau_c"]).mean()),
            "indep_fire_red": float((r["pr"] > INDEP["tau_r"]).mean())}
    allpc = np.concatenate([r["pc"] for k, r in orion.items() if k[1] == "none"])
    allpr = np.concatenate([r["pr"] for k, r in orion.items() if k[1] == "none"])
    out["orion_all_none"] = {"ticks": len(allpc), "scalar_fire": float(fires_scalar(allpc, allpr).mean()),
                             "indep_fire": float(fires_indep(allpc, allpr).mean())}
    # Threshold sweep: how sensitive is each trigger's firing rate on ORION vs BA
    sweep = {}
    for tau in (0.01, 0.02, 0.03, 0.05, 0.08, 0.12):
        sweep["scalar_tau%.2f" % tau] = {"ba": float(fires_scalar(pcb, prb, tau=tau).mean()),
                                         "orion": float(fires_scalar(allpc, allpr, tau=tau).mean())}
    for tau in (0.02, 0.05, 0.1, 0.2):
        sweep["indep_tau%.2f" % tau] = {"ba": float(fires_indep(pcb, prb, tau, tau).mean()),
                                        "orion": float(fires_indep(allpc, allpr, tau, tau).mean())}
    out["sweep"] = sweep
    return out, (pcb, prb, allpc, allpr)


def feat_summary(X):
    sp, lp, ls = col(X, "ego_speed"), col(X, "lead_present") > 0, col(X, "lead_speed")
    lit, red = col(X, "light_present") > 0, col(X, "light_red") > 0
    moving = sp > 0.5
    return {"ticks": len(X), "speed": q(sp, (0.5, 0.9, 0.99)), "frac_moving": float(moving.mean()),
            "mean_speed_moving": float(sp[moving].mean()) if moving.any() else None,
            "frac_lead": float(lp.mean()), "frac_lead_oncoming": float((lp & (ls < -0.5)).mean()),
            "frac_light": float(lit.mean()), "frac_red": float(red.mean()),
            "frac_red_and_moving_within_20m": float((red & moving & (col(X, "stop_dist") < 20)).mean()),
            "frac_lead_ttc_lt_3": float((lp & (col(X, "lead_ttc") < 3)).mean())}


def section_shift(orion, Xba, scores):
    pcb, prb, allpc, allpr = scores
    Xo = np.concatenate([r["X"] for k, r in orion.items() if k[1] == "none"])
    out = {"behavior_agent": feat_summary(Xba), "orion": feat_summary(Xo),
           "orion_by_route": {k[0]: feat_summary(r["X"]) for k, r in orion.items() if k[1] == "none"},
           "risk_quantiles": {"ba_pc": q(pcb), "ba_pr": q(prb), "orion_pc": q(allpc), "orion_pr": q(allpr)}}
    return out


def section_events(orion):
    out = {}
    for k, r in orion.items():
        inf = r["result"]["infractions"]
        rec = {"status": r["result"]["status"], "score": r["result"]["scores"]["score_composed"],
               "rc": r["result"]["scores"]["score_route"],
               "infractions": {a: b for a, b in inf.items() if b and a != "min_speed_infractions"}}
        if r["coll"]:
            fr0 = r["coll"][0]["frame"]
            i = int(np.searchsorted(r["frame"], fr0))
            i = min(i, len(r["t"]) - 1)
            types = sorted({c["other_type"] for c in r["coll"]})
            w = slice(max(i - 60, 0), i + 1)
            rec["first_contact"] = {"t": float(r["t"][i]), "types": types, "n_events": len(r["coll"]),
                                    "speed_at": float(col(r["X"], "ego_speed")[i]),
                                    "max_pc_prev_3s": float(r["pc"][w].max()), "max_pr_prev_3s": float(r["pr"][w].max()),
                                    "lead_present_prev_3s": float(col(r["X"], "lead_present")[w].mean()),
                                    "stuck_after_s": float(r["t"][-1] - r["t"][i]),
                                    "final_speed_mean_last_60s": float(col(r["X"], "ego_speed")[-1200:].mean())}
        # red-light crossing: light state changes to None right after a Red tick within 1 m
        cross = []
        for i in range(1, len(r["light"])):
            lid_prev, st_prev = r["light"][i - 1]
            if st_prev == "Red" and r["light"][i][0] != lid_prev and col(r["X"], "stop_dist")[i - 1] < 1.5:
                j0 = max(i - 60, 0)
                red_on = [j for j in range(j0, i) if r["light"][j] == (lid_prev, "Red")]
                cross.append({"t": float(r["t"][i]), "light": lid_prev,
                              "red_onset_before_cross_s": float(r["t"][i] - r["t"][red_on[0]]) if red_on else None,
                              "dist_at_red_onset_m": float(col(r["X"], "stop_dist")[red_on[0]]) if red_on else None,
                              "speed_at_red_onset": float(col(r["X"], "ego_speed")[red_on[0]]) if red_on else None,
                              "max_pr_last_3s": float(r["pr"][j0:i].max()),
                              "first_fire_indep_before_cross_s": next((float(r["t"][i] - r["t"][j]) for j in range(j0, i)
                                                                       if fires_indep(r["pc"][j], r["pr"][j])), None),
                              "first_fire_scalar_before_cross_s": next((float(r["t"][i] - r["t"][j]) for j in range(j0, i)
                                                                        if fires_scalar(r["pc"][j], r["pr"][j])), None)})
        if cross:
            rec["red_crossings"] = cross
        out["%s-%s" % k] = rec
    return out


def section_junction(orion, Xba, model):
    out = {}

    def split(X, pc):
        lp, ls = col(X, "lead_present") > 0, col(X, "lead_speed")
        onc = lp & (ls < -0.5)
        fire = pc > INDEP["tau_c"]
        return {"ticks": len(X), "pc_fire": int(fire.sum()), "pc_fire_oncoming_lead": int((fire & onc).sum()),
                "pc_fire_same_dir_lead": int((fire & lp & ~onc).sum()), "pc_fire_no_lead": int((fire & ~lp).sum())}
    out["behavior_agent"] = split(Xba, score(model, Xba)[0])
    for k, r in orion.items():
        out["%s-%s" % k] = split(r["X"], r["pc"])
    return out


def plots(orion, scores, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    colors = {"none": "#555555", "scalar": "#257de0", "independent": "#f47230"}
    routes = sorted({k[0] for k in orion}, key=int)
    fig, axes = plt.subplots(len(routes), 3, figsize=(11, 2.4 * len(routes)), squeeze=False)
    for i, route in enumerate(routes):
        for v in ("none", "scalar", "independent"):
            r = orion[(route, v)]
            axes[i][0].plot(r["t"], col(r["X"], "ego_speed"), color=colors[v], lw=0.8, label=v)
            axes[i][1].plot(r["t"], r["pc"], color=colors[v], lw=0.8)
            axes[i][2].plot(r["t"], r["pr"], color=colors[v], lw=0.8)
            iv = r["interv"]
            if iv.any():
                axes[i][0].scatter(r["t"][iv], np.full(iv.sum(), -0.3), color=colors[v], s=4, marker="|")
        axes[i][1].axhline(INDEP["tau_c"], color="#f47230", ls=":", lw=0.8)
        axes[i][1].axhline(SCALAR["tau"] / SCALAR["w_c"], color="#257de0", ls=":", lw=0.8)
        axes[i][2].axhline(INDEP["tau_r"], color="#f47230", ls=":", lw=0.8)
        axes[i][2].axhline(SCALAR["tau"] / SCALAR["w_r"], color="#257de0", ls=":", lw=0.8)
        axes[i][0].set_ylabel("route %s\nspeed (m/s)" % route, fontsize=8)
        axes[i][1].set_ylabel("p_collision", fontsize=8); axes[i][2].set_ylabel("p_red_light", fontsize=8)
        for a in axes[i]:
            a.tick_params(labelsize=7); a.spines[["top", "right"]].set_visible(False)
    axes[0][0].legend(fontsize=7, frameon=False)
    for a in axes[-1]:
        a.set_xlabel("game time (s)", fontsize=8)
    fig.tight_layout(); fig.savefig(out / "timelines.png", dpi=150)
    pcb, prb, allpc, allpr = scores
    fig, axes = plt.subplots(1, 2, figsize=(8, 3))
    for a, (b, o, name, thr) in zip(axes, ((pcb, allpc, "p_collision", INDEP["tau_c"]), (prb, allpr, "p_red_light", INDEP["tau_r"]))):
        for data, lab, c in ((b, "Behavior Agent (test s11, none)", "#555555"), (o, "ORION pilot (none)", "#7a3cc8")):
            xs = np.sort(data); a.plot(xs, 1 - np.arange(len(xs)) / len(xs), color=c, label=lab)
        a.axvline(thr, color="#f47230", ls=":", lw=0.8)
        a.set_xscale("log"); a.set_yscale("log"); a.set_xlim(1e-5, 1); a.set_xlabel(name); a.set_ylabel("fraction of ticks above")
        a.spines[["top", "right"]].set_visible(False)
    axes[0].legend(fontsize=7, frameon=False); fig.tight_layout(); fig.savefig(out / "risk_ccdf.png", dpi=150)
    fig, ax = plt.subplots(figsize=(5, 4))
    for v in ("none", "scalar", "independent"):
        r = orion[("4683", v)]
        ax.plot(r["xy"][:, 0], r["xy"][:, 1], color=colors[v], lw=1, label=v)
        ax.scatter(*r["xy"][-1], color=colors[v], s=20)
        iv = r["interv"]
        ax.scatter(r["xy"][iv, 0], r["xy"][iv, 1], color=colors[v], s=6, marker="x")
    ax.set_title("route 4683 ego path (x = supervisor brake, dot = end at 200 s)", fontsize=8)
    ax.legend(fontsize=7, frameon=False); ax.set_aspect("equal", "datalim"); fig.tight_layout(); fig.savefig(out / "route4683_paths.png", dpi=150)


def main():
    runs, ba_dir, model_path, out = sys.argv[1:5]
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    model = json.loads(Path(model_path).read_text())
    orion = load_orion(runs)
    Xba, ba_eps = load_ba(ba_dir)
    report = {"runs": sorted("%s-%s" % k for k in orion), "ba_episodes": len(ba_eps)}
    report["integrity"] = section_integrity(orion, model)
    report["determinism"] = section_determinism(orion)
    report["efficacy"] = section_efficacy(orion)
    report["replay"], scores = section_replay(orion, model, Xba)
    report["shift"] = section_shift(orion, Xba, scores)
    report["events"] = section_events(orion)
    report["junction"] = section_junction(orion, Xba, model)
    (out / "report.json").write_text(json.dumps(report, indent=1, default=float))
    plots(orion, scores, out)
    print("wrote", out)


if __name__ == "__main__":
    main()
