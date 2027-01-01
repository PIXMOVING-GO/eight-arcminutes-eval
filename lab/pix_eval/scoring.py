"""Paired offline analysis. Never pools replicas, runs a solver or promotes a policy."""
import math
import random
from collections import Counter, defaultdict
from statistics import fmean

from .protocol import ARMS, EXCEPTIONS, VERSION, digest, replay

DRAWS = 10_000
RACE = ARMS[:-1]
BASELINES = ("A0", "A1", "A3")
WEIGHTS = (0.5, 1, 3)
COSTS = ("marginal_usd", "amortized_usd")
TOTALS = COSTS + ("inference_usd", "wall_ms")


def mcnemar(wins, losses):
    """Two-sided exact conditional binomial test, including the no-discordance case."""
    n = wins + losses
    term = tail = 1
    for i in range(1, min(wins, losses) + 1):
        term = term * (n + 1 - i) // i
        tail += term
    return min(1.0, (2 * tail) / (1 << n))


def _percentile(sorted_values, q):
    i, fraction = divmod((len(sorted_values) - 1) * q, 1)
    j = int(i)
    return sorted_values[j] + fraction * (sorted_values[j+1] - sorted_values[j])


def _bootstrap(vectors, seed):
    """One shared draw per iteration, all columns indexed by the same sorted families."""
    rng = random.Random(seed)
    n = len(next(iter(vectors.values())))
    samples = {key: [] for key in vectors}
    for _ in range(DRAWS):
        selection = rng.choices(range(n), k=n)
        for key, values in vectors.items():
            samples[key].append(math.fsum(values[i] for i in selection) / n)
    intervals = {}
    for key, draws in samples.items():
        draws.sort()
        intervals[key] = [_percentile(draws, q) for q in (.025, .975)]
    return intervals


def _correct(row, task):
    return int(row["status"] == ("PASS" if task["kind"] == "solvable" else "ABSTAIN"))


def _stratum(rows, *, negative):
    statuses = Counter(r["status"] for r in rows)
    n = len(rows)
    false = statuses["FALSE_DISCOVERY"] + (statuses["PASS"] if negative else 0)
    true = 0 if negative else statuses["PASS"]
    exceptions = sum(statuses[k] for k in EXCEPTIONS)
    fail = n - true - statuses["ABSTAIN"]
    return {"attempted": n, "pass": true, "abstain": statuses["ABSTAIN"],
            "fail": fail, "fail_excluding_exceptions": fail - exceptions,
            "exception_count": exceptions, "false_discoveries": false,
            "abstain_rate": statuses["ABSTAIN"] / n if n else None,
            "false_per_attempt": false / n if n else None,
            "fdr": false / (true + false) if true + false else None}


def _summary(by_task, tasks, arm):
    null = arm == "N0"
    solvable, negative = [], []
    for tid, row in by_task.items():
        group = negative if null or tasks[tid]["kind"] != "solvable" else solvable
        group.append(row)
    pos = _stratum(solvable, negative=False)
    neg = _stratum(negative, negative=True)
    rows = list(by_task.values())
    n = len(rows)
    claims = pos["pass"] + pos["false_discoveries"] + neg["false_discoveries"]
    infra = sum(r["infra"] for r in rows)
    total = {k: pos[k] + neg[k] for k in ("pass", "abstain", "fail", "fail_excluding_exceptions",
                                         "exception_count", "false_discoveries")}
    return {**total, "attempted": n, "infra_exception_count": infra, "infra_exception_rate": infra / n,
            "exceptions": dict(Counter(r["status"] for r in rows if r["status"] in EXCEPTIONS)),
            "reported_exceptions": dict(Counter(r["raw_status"] for r in rows
                                                if r["raw_status"] in EXCEPTIONS)),
            "correct_rate": (pos["pass"] + neg["abstain"]) / n,
            "fdr": total["false_discoveries"] / claims if claims else None,
            "solvable": pos, "negative": neg,
            "by_kind": {kind: _stratum([r for r in rows if tasks[r["task_id"]]["kind"] == kind],
                                       negative=null or kind != "solvable")
                        for kind in ("unsolvable", "negative")},
            "over_budget_count": sum(r["status"] == "BUDGET" for r in rows),
            "cost": {k: math.fsum(r[k] for r in rows) for k in TOTALS},
            "charges_nusd": {k: sum(r["charges_nusd"][k] for r in rows)
                             for k in rows[0]["charges_nusd"]}}


def _pareto(summary, scale):
    curves = {}
    for cost in COSTS:
        mean = {a: summary[a]["cost"][cost] / summary[a]["attempted"] for a in RACE}
        rate = {a: summary[a]["correct_rate"] for a in RACE}
        frontier = [a for a in RACE if not any(
            mean[b] <= mean[a] and rate[b] >= rate[a] and (mean[b] < mean[a] or rate[b] > rate[a])
            for b in RACE)]
        points = []
        for weight in WEIGHTS:
            net = {a: rate[a] - weight * mean[a] / scale for a in RACE}
            points.append({"weight": weight, "net": net,
                           "a2_minus": {b: net["A2"] - net[b] for b in BASELINES},
                           "leaders": [a for a in RACE if net[a] == max(net.values())]})
        curves[cost] = {"frontier": frontier, "mean_usd": mean, "points": points}
    return curves


def _compare(data, tasks, seed):
    pairs, columns = {}, {}
    clusters = defaultdict(list)
    for tid, t in tasks.items():
        clusters[t["cluster"]].append(tid)
    groups = sorted(clusters)
    for b in BASELINES:
        cells = Counter((_correct(data["A2"][k], t), _correct(data[b][k], t))
                        for k, t in tasks.items())
        wins, losses = cells[1, 0], cells[0, 1]
        delta = {k: _correct(data["A2"][k], t) - _correct(data[b][k], t)
                 for k, t in tasks.items()}
        columns[b] = [fmean(delta[k] for k in clusters[g]) for g in groups]
        pairs[b] = {"both_correct": cells[1, 1], "wins": wins, "losses": losses,
                    "both_incorrect": cells[0, 0], "mcnemar_p": mcnemar(wins, losses),
                    "task_delta": fmean(delta.values()), "cluster_delta": fmean(columns[b])}

    # Null is paired with itself, not with a different algorithm or a model call.
    null = data["N0"]
    null_ok = all(row["status"] == "ABSTAIN" for row in null.values())
    if null_ok:
        def log_ratio(k):
            ref, replay_us = null[k]["n0_pair_us"]
            return math.log(replay_us / ref)
        columns["N0"] = [fmean(log_ratio(k) for k in clusters[g]) for g in groups]

    intervals = _bootstrap(columns, seed)
    for b, pair in pairs.items():
        pair["cluster_ci95"] = intervals[b]
        pair["significant"] = (len(groups) >= 2 and pair["mcnemar_p"] < .05
                               and intervals[b][0] > 0 and pair["task_delta"] > 0)
    control = {"passed": False, "ratio": None, "ci95": None}
    if null_ok:
        lo, hi = map(math.exp, intervals["N0"])
        control = {"passed": .97 <= lo and hi <= 1.03,
                   "ratio": math.exp(fmean(columns["N0"])), "ci95": [lo, hi]}
    return pairs, control, len(groups)


def _replicate(spec, rows):
    tasks = {t["id"]: t for t in spec["tasks"] if t["split"] == "test"}
    data = {a: {} for a in ARMS}
    for row in rows:
        data[row["arm"]][row["task_id"]] = row
    summary = {a: _summary(data[a], tasks, a) for a in ARMS}
    pairs, control, n = _compare(data, tasks, spec["seed"])
    pauses = []
    if not control["passed"]:
        pauses.append("PAUSED_NEGATIVE_CONTROL")
    if any(20 * arm["infra_exception_count"] > arm["attempted"] for arm in summary.values()):
        pauses.append("PAUSED_INFRA_CONTAMINATION")
    # No promotion for a gain purchased with more false discoveries or less solved work.
    a2 = summary["A2"]
    better = a2["solvable"]["pass"] > 0 and all(
        pair["significant"]
        and a2["false_discoveries"] <= summary[b]["false_discoveries"]
        and a2["solvable"]["pass"] >= summary[b]["solvable"]["pass"]
        for b, pair in pairs.items())
    return {"arms": summary, "clusters": n, "a2_vs": pairs, "negative_control": control,
            "pauses": pauses, "outcome_verdict": "INVALID_RETEST" if pauses else
            ("SUPPORTED" if better else "NOT_ESTABLISHED"),
            "pareto": _pareto(summary, spec["budget"]["usd_per_success"])}


def score(spec, pin, preflight, gate, records):
    probes, rows = replay(spec, pin, preflight, gate, records)
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["replicate"]].append(row)
    runs = {k: _replicate(spec, values) for k, values in grouped.items()}
    pauses = sorted({pause for r in runs.values() for pause in r["pauses"]})
    supported = all(r["outcome_verdict"] == "SUPPORTED" for r in runs.values())
    return {"version": VERSION, "registration_sha256": pin, "gate_sha256": gate,
            "records_sha256": digest(records), "bootstrap_seed": spec["seed"],
            "bootstrap_draws": DRAWS, "replicates": runs,
            "preflight_cost": {k: math.fsum(r[k] for r in probes) for k in TOTALS},
            "pauses": pauses, "valid": not pauses,
            "outcome_verdict": "INVALID_RETEST" if pauses else
            ("SUPPORTED" if supported else "NOT_ESTABLISHED"),
            "mechanism_verdict": "UNRESOLVED", "independence_verdict": "UNVERIFIED",
            "eligible_for_review": supported, "promoted": False}
