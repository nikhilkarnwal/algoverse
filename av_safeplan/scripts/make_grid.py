#!/usr/bin/env python3
"""Write the validation sweep grid for evaluate_supervisors.py.

Groups (the unit select_operating_points.py picks one config from):
  none, none-repeat      no supervisor (progress reference; A/A noise control)
  scalar-<risk>          w_c*p_c + (1-w_c)*p_r > tau over w_c x tau
  independent-<risk>     p_c > tau_c OR p_r > tau_r over tau_c x tau_r
  random                 random risk at a few thresholds (negative control)
<risk> = model (calibrated learned predictors) and oracle (kinematic reference).
"""

import argparse
import json
from pathlib import Path

TAUS = (0.1, 0.2, 0.3, 0.5, 0.7)
WEIGHTS = (0.25, 0.5, 0.75)
ORACLE_TAUS = (0.2, 0.5, 0.8)


def fmt(x):
    return ("%.2f" % x).rstrip("0").rstrip(".")


def grid(risk_model):
    # none-repeat is an A/A control: CARLA physics is not bit-deterministic across runs
    # (about 1 in 30 outcomes flipped between identical back-to-back runs), so the
    # none vs none-repeat difference is the noise floor for every paired comparison.
    out = [{"name": "none", "group": "none", "supervisor": "none"},
           {"name": "none-repeat", "group": "none-repeat", "supervisor": "none"}]
    for risk, taus in (("model", TAUS), ("oracle", ORACLE_TAUS)):
        extra = {"risk_model": risk_model} if risk == "model" else {}
        for w in WEIGHTS:
            for t in taus:
                out.append(dict(name="scalar-%s-w%s-t%s" % (risk, fmt(w), fmt(t)), group="scalar-" + risk,
                                supervisor="scalar", risk=risk, w_c=w, w_r=1 - w, tau=t, **extra))
        for tc in taus:
            for tr in taus:
                out.append(dict(name="independent-%s-c%s-r%s" % (risk, fmt(tc), fmt(tr)),
                                group="independent-" + risk, supervisor="independent", risk=risk,
                                tau_c=tc, tau_r=tr, **extra))
    for t in (0.9, 0.97, 0.99):
        out.append({"name": "random-t%s" % fmt(t), "group": "random", "supervisor": "independent",
                    "risk": "random", "tau_c": t, "tau_r": t})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--risk-model", required=True, help="path to risk_model.json on the eval machine")
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    g = grid(args.risk_model)
    args.output.write_text(json.dumps(g, indent=1))
    print("%d conditions -> %s" % (len(g), args.output))


if __name__ == "__main__":
    main()
