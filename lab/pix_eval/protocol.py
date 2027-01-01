"""PIX-EVAL-SPEC v1.0 admission and immutable experiment design, no model access."""
import hashlib
import json
import random
import re
from pathlib import Path

from .budget import COMPUTE, ROLES as CALLS, account, count, fields, require, validate_budget

VERSION = "PIX-EVAL-SPEC v1.0"
ARMS = ("A0", "A1", "A2", "A3", "N0")
ROLES = dict(zip(ARMS, ("bare", "checklist", "rsi", "heuristic", "noop")))
PROBES = ("ACT", "STOP")
INFRA = frozenset({"HTTP_429", "HOST_DOWN", "SERVICE_UNAVAILABLE"})
EXCEPTIONS = INFRA | {"API_TIMEOUT", "JSON_ERROR", "OOM", "BUDGET", "SOLVER_ERROR"}
RESULTS = EXCEPTIONS | {"PASS", "FAIL", "ABSTAIN", "FALSE_DISCOVERY"}
METERS = {"start_ms", "wall_ms", "usage", "budget_stopped", "receipt_sha256", "status"}


def canonical(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def read(path):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate JSON key")
        return obj
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)


def seal(obj, path):
    raw = canonical(obj)
    with Path(path).open("xb") as f:
        f.write(raw)
    return hashlib.sha256(raw).hexdigest()


def identifier(value):
    require(type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value),
            "opaque identifier required")
    return value


def checksum(value):
    require(type(value) is str and re.fullmatch("[a-f0-9]{64}", value), "expected SHA-256")
    return value


def validate(spec):
    fields(spec, ("version", "seed", "arms", "model_fingerprint", "tools_sha256",
                  "probes", "tasks", "replicates", "budget"))
    require(spec["version"] == VERSION, "incorrect version")
    count(spec["seed"])
    identifier(spec["model_fingerprint"])
    checksum(spec["tools_sha256"])
    validate_budget(spec["budget"], ARMS)
    fields(spec["arms"], ARMS)
    for arm, item in spec["arms"].items():
        fields(item, ("role", "binary_sha256", "profile_sha256", "required_roles"))
        roles = item["required_roles"]
        require(type(roles) is list and roles and all(r in CALLS + COMPUTE for r in roles)
                and len(set(roles)) == len(roles), "invalid billing manifest")
        if arm in ("A0", "A1", "A2"):
            require("solver" in roles, "missing solver")
        if arm == "N0":
            require(all(r in COMPUTE for r in roles), "noop must not call a model")
        require(item["role"] == ROLES[arm], "incorrect arm")
        checksum(item["binary_sha256"])
        checksum(item["profile_sha256"])
    require(len({a["profile_sha256"] for a in spec["arms"].values()}) == len(ARMS),
            "arm profiles must identify different interventions")
    fields(spec["probes"], PROBES)
    seen_hashes = {checksum(h) for h in spec["probes"].values()}
    require(len(seen_hashes) == 2, "identical controls")
    seen_ids, splits, test_kinds = set(), {}, set()
    require(type(spec["tasks"]) is list, "expected task manifest")
    for task in spec["tasks"]:
        fields(task, ("id", "cluster", "split", "kind", "sha256"))
        key = identifier(task["id"])
        cluster = identifier(task["cluster"])
        split = task["split"]
        require(not key.startswith("probe-") and key not in seen_ids
                and checksum(task["sha256"]) not in seen_hashes,
                "duplicate task or probe leakage")
        seen_ids.add(key)
        seen_hashes.add(task["sha256"])
        require(split in ("train", "dev", "test") and splits.setdefault(cluster, split) == split,
                "cluster crosses splits")
        require(task["kind"] in ("solvable", "unsolvable", "negative"), "unknown task kind")
        if split == "test":
            test_kinds.add(task["kind"])
    require(set(splits.values()) == {"train", "dev", "test"}, "three splits required")
    require(list(splits.values()).count("test") >= 2, "at least two independent test clusters required")
    require("solvable" in test_kinds and len(test_kinds) > 1, "missing test stratum")

    require(type(spec["replicates"]) is list and spec["replicates"], "no replicates")
    ids, pairs, inference, hardware = set(), set(), set(), set()
    for run in spec["replicates"]:
        fields(run, ("replicate", "seed", "inference_host", "hardware_host"))
        key = identifier(run["replicate"])
        machine = identifier(run["hardware_host"]).casefold()
        pair = (machine, count(run["seed"]))
        require(key not in ids and pair not in pairs, "duplicate replicate")
        ids.add(key)
        pairs.add(pair)
        inference.add(identifier(run["inference_host"]).casefold())
        hardware.add(machine)
    require(inference.isdisjoint(hardware), "inference/measurement host overlap")


def freeze(spec, path):
    """Create once. Archive the returned pin independently *before* any sampling."""
    validate(spec)
    return seal(spec, path)


def load_spec(path, pin):
    require(hashlib.sha256(Path(path).read_bytes()).hexdigest() == checksum(pin), "file changed")
    spec = read(path)
    require(digest(spec) == pin, "registration changed")
    validate(spec)
    return spec


def _schedule(spec, phase, *, probes):
    # The gate pin binds the test records, never the randomization seed.
    registration = digest(spec)
    tasks = ([(f"probe-{k}", spec["probes"][k]) for k in PROBES] if probes else
             [(t["id"], t["sha256"]) for t in spec["tasks"] if t["split"] == "test"])
    rows = []
    for run in spec["replicates"]:
        for task, task_hash in tasks:
            key = [registration, run["seed"], run["replicate"], task]
            order = list(ARMS)
            random.Random(int(digest(key), 16)).shuffle(order)
            for arm in order:
                a = spec["arms"][arm]
                rows.append({**run, "sequence": len(rows), "phase_sha256": phase,
                             "task_id": task, "task_sha256": task_hash, "arm": arm,
                             "cache_salt": digest([*key, arm]), "binary_sha256": a["binary_sha256"],
                             "profile_sha256": a["profile_sha256"],
                             "model_fingerprint": spec["model_fingerprint"],
                             "tools_sha256": spec["tools_sha256"]})
    return rows


def probe_schedule(spec, pin):
    validate(spec)
    require(digest(spec) == checksum(pin), "registration changed")
    return _schedule(spec, pin, probes=True)


def _replay(spec, expected, records, *, probes, ends, receipts):
    require(type(records) is list and len(records) == len(expected), "incomplete or extra rows")
    for ref, row in zip(expected, records):
        null = ref["arm"] == "N0" and not probes
        fields(row, ref.keys() | METERS | ({"n0_pair_us"} if null else set()))
        require(all(type(row[k]) is type(v) and row[k] == v for k, v in ref.items()),
                f"order, isolation or fingerprint mismatch at {ref['sequence']}")
        receipt = checksum(row["receipt_sha256"])
        require(receipt not in receipts, "duplicate receipt")
        receipts.add(receipt)
        run, arm = ref["replicate"], ref["arm"]
        start = count(row["start_ms"])
        host = ref["hardware_host"].casefold()
        require(start >= ends.get(host, 0), "overlap or premature test access")
        ends[host] = start + count(row["wall_ms"], 1)
        require(type(row["budget_stopped"]) is bool, "invalid budget flag")
        status = row["status"]
        require(type(status) is str, "invalid status")
        stopped = row["budget_stopped"] or status == "BUDGET"
        debit = account(spec["budget"], arm, row["usage"], row["wall_ms"],
                        denied=stopped or status in INFRA)
        if probes:
            target = ref["task_id"].removeprefix("probe-")
            require(status == target and not stopped and not debit["over_budget"],
                    f"pre-race control failed for {run}/{arm}/{target}")
        else:
            require(status in RESULTS, "unrecognized status")
        failed = status in EXCEPTIONS or stopped or debit["over_budget"]
        if not failed:
            for role in spec["arms"][arm]["required_roles"]:
                require(debit["charges_nusd"][role] > 0, f"missing {role} usage")
                if role in CALLS:
                    require(any(e["role"] == role and (e["uncached_input"] or e["cached_input"])
                                and e["output"] for e in row["usage"]), "empty model result")
        if arm == "N0":
            require(not debit["inference_usd"], "noop cannot use inference")
        if null:
            pair = row["n0_pair_us"]
            if pair is not None or not failed:
                require(type(pair) is list and len(pair) == 2, "missing noop pair")
                for us in pair:
                    count(us, 1)
                require(sum(pair) <= 1000 * row["wall_ms"], "null measurement exceeds wall")
                billed_ms = sum(e["ms"] for e in row["usage"])
                require(sum(pair) <= 1000 * billed_ms, "unbilled noop pair")
        yield {**row, **debit, "raw_status": status,
               "status": "BUDGET" if stopped or debit["over_budget"] else status,
               "infra": status in INFRA}


def admit(spec, pin, preflight):
    """Return the test schedule only after both controls pass per arm and run."""
    schedule = probe_schedule(spec, pin)
    list(_replay(spec, schedule, preflight, probes=True, ends={}, receipts=set()))
    gate = digest([pin, preflight])
    return {"gate_sha256": gate, "schedule": _schedule(spec, gate, probes=False)}


def replay(spec, pin, preflight, gate, records):
    """Rebuild both phases instead of trusting an unlock flag or submitted score."""
    ends, receipts = {}, set()
    probes = list(_replay(spec, probe_schedule(spec, pin), preflight,
                          probes=True, ends=ends, receipts=receipts))
    require(digest([pin, preflight]) == checksum(gate), "preflight pin mismatch")
    ends = dict.fromkeys(ends, max(ends.values()))
    rows = list(_replay(spec, _schedule(spec, gate, probes=False), records,
                        probes=False, ends=ends, receipts=receipts))
    return probes, rows
