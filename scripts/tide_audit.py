"""Offline evidence-to-next-question replay. No access to a solver, network, or fleet is needed for scoring."""
from __future__ import annotations
import argparse
import cmath
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SITES = ("8443970", "9447130")
PINS = {
    "t44/9414290-gap.json": "c0922418b65eeb0da09be265f93db7a9b9a98bb31e0fd1544dd7d6b1b326072f",
    "t44/lock.json": "6000ce5b345dfe94ab2f3994f35192fd0442916f98644fd5e2dfee986a8ad0dd",
    "t44/supplement/lock.json": "1e83d3004fe592d599e2cce8cc75a9d834ebcf2d6043e231a5daf31808f3496a",
    "t45/lock.json": "56752621b80bad4549ba4ec2b32a4d088e07765eaf16e58162c7a18c4e7f49b7",
}
TIPS = {
    "t44": ("1adba4a533c7dd014e748694a6a9b3c06b1aac87596736becc815e2c2bfb3e6f",
            "5fae415f2777f786e8b07ae68246e87b84bf49e54f137ecdba89ccc93db90e33"),
    "t45": ("c2ac8c20f02b2a1dd8f524cd20e5d638a5e4f7a4ef3cab5f1bcbf24559d2bd3d",
            "d457fced7ab9fd673f1b6ba29a0b93b42c6df5d5393745f61815460b5f979b16"),
}


def ensure(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def angle(a, b, k):
    """Separate complex arithmetic check for the already archived all-valid weeks."""
    def proj(x):
        mean = statistics.fmean(x)
        return 2*sum((v-mean)*cmath.exp(-2j*math.pi*i*k/65536)
                     for i, v in enumerate(x))/len(x)
    p, q = proj(a), proj(b)
    ensure(min(abs(p), abs(q)) >= 50, "weak weekly projection")
    return round(math.degrees(abs(cmath.phase(p/q))), 5)


def check_case(folder, tid, site, tip):
    d = folder/"supplement" if tid == "t44" and site == SITES[1] else folder
    prev = sha((d/"lock.json").read_bytes())
    seen, records, choices = set(), [], []
    for i in range(7):
        raw = (d/f"{site}-{i}.json").read_bytes()
        doc = json.loads(raw)
        req = doc["seal"]["request"]
        ensure(req["parent"] == prev and req["station"] == site and req["step"] == i, "wrong link")
        prev = sha(raw)
        records.append(doc)
        if i < 6:
            p = req["plan"]
            values = doc["observation"]["values"]
            ensure(len(values) == p["count"] and all(type(x) is int for x in values), "historical QC")
            ensure(not seen or max(seen) < p["start"], "overlap")
            seen.update(range(p["start"], p["start"]+len(values)))
            if i in range(1, 5):
                scores = p["disagreement_mm2"]
                ensure(p["window"] == scores.index(max(scores)), "window")
                choices.append(p["window"]+1)
    custody = json.loads((folder/"custody.json").read_bytes())[site]
    ensure(prev == tip and len(seen) == 1968 and custody == dict(
        raw_blocks=6, seals=7, tip=tip, valid=1968), "custody or budget")
    result = records[6]["seal"]["request"]["plan"]["result"]
    y = records[5]["observation"]["values"]
    plan = records[5]["seal"]["request"]["plan"]
    forecasts = plan["forecasts"]
    ensure(len(y) == 672 and result["training_points"] == 1296, "holdout")
    scores, weeks = {}, {}
    for name, fc in forecasts.items():
        ensure(len(fc) == len(y), "incomplete forecast")
        squared = [(x-v)**2 for x, v in zip(y, fc)]
        scores[name] = round(math.sqrt(statistics.fmean(squared)), 3)
        weeks[name] = [round(math.sqrt(statistics.fmean(squared[i:i+168])), 3)
                       for i in range(0, 672, 168)]
    ensure(result["rmse_mm"] == scores, "RMSE disagreement")
    if tid == "t45":
        k = plan["models"]["recursive"][0]
        for name in ("recursive", "revised"):
            measured = [angle(forecasts[name][i:i+168], y[i:i+168], k) for i in range(0, 672, 168)]
            ensure(measured == result["revision"]["phase_degrees"][name], "phase disagreement")
    return dict(terminal=result, weekly_mm=weeks, windows=choices, valid=len(seen), tip=tip)


def followup(cases):
    """T45 registered branching, with incomplete evidence explicitly blocking a decision."""
    if set(cases) != set(SITES):
        return "missing_evidence"
    outcomes = [cases[s]["terminal"]["revision"] for s in SITES]
    if any(r["predicted_joint_effect"] is None for r in outcomes):
        return "unresolved_phase"
    if not all(r["predicted_joint_effect"] for r in outcomes):
        return "omitted_components_vs_estimation_variance"
    if not all(r["beats_all"] for r in outcomes):
        return "ordinary_frequency_correction"
    return "adaptive_window_selection"


def audit(root, full):
    for path, digest in PINS.items():
        ensure(sha((root/path).read_bytes()) == digest, "lock or missing archive record")
    result = {"original_pair": "incomplete", "promotion": False, "model_calls": 0,
              "source": "archived NOAA observations", "solver_replay": full}
    for tid, tips in TIPS.items():
        folder = root/tid
        result[tid] = {s: check_case(folder, tid, s, h) for s, h in zip(SITES, tips)}
        if full:
            def run(module, *args):
                return json.loads(subprocess.check_output(
                    [sys.executable, "-BEs", "-m", "scripts."+module, "audit", str(folder), *args],
                    cwd=ROOT))
            replayed = ({s: run("t44_supplement", s) for s in SITES} if tid == "t44" else
                        run("t45_phase", PINS["t45/lock.json"])["stations"])
            for site in SITES:
                rec = replayed[site]
                ensure(rec["tip"] == result[tid][site]["tip"] and
                       rec["actions"][-1]["result"] == result[tid][site]["terminal"], "replay mismatch")
                result[tid][site]["challenges"] = [a["result"] for a in rec["actions"][1:5]]
    result["next_question"] = followup(result["t45"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scores-only", action="store_true", help="no NumPy needed")
    options = parser.parse_args()
    print(json.dumps(audit(ROOT/"reports/relay", not options.scores_only), sort_keys=True, indent=2))
