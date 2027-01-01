"""Synthetic receipts for PIX-EVAL v1. No network, solvers, GPUs or real costs."""
import contextlib
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from lab.pix_eval import (ARMS, VERSION, BudgetExceeded, BudgetProxy, admit, digest,
                          freeze, load_spec, probe_schedule, score)
from lab.pix_eval.__main__ import main
from lab.pix_eval.budget import ROLES, TOKENS, account
from lab.pix_eval.protocol import ROLES as DESIGNS
from lab.pix_eval.scoring import mcnemar


def manifest(repeats=1):
    rates = {r: dict.fromkeys(TOKENS, 1_000_000) | {"call": 1_000_000} for r in ROLES}
    rates.update(hardware=10_000, sandbox=20_000)
    billing = [["solver"], ["solver"], ["solver", "judge", "selector", "retrieval", "sandbox"],
               ["hardware"], ["hardware"]]
    tasks = [{"id": f"t{i}", "sha256": digest(["fixture", i]),
              "split": "test" if i < 20 else ("train" if i == 20 else "dev"),
              "kind": "solvable" if i < 16 or i >= 20 else ("unsolvable" if i < 18 else "negative"),
              "cluster": f"family{i % 4 if i < 20 else i}"} for i in range(22)]
    return {
        "version": VERSION, "seed": 79, "model_fingerprint": "fixed-v1", "tools_sha256": digest("tools"),
        "arms": {a: dict(role=DESIGNS[a], profile_sha256=digest(a), binary_sha256=digest(["bin", a]),
                         required_roles=roles) for a, roles in zip(ARMS, billing)},
        "tasks": tasks, "probes": {"ACT": digest("go"), "STOP": digest("stop")},
        "replicates": [dict(replicate=f"run{i}", seed=1+i, inference_host="model",
                            hardware_host="meter") for i in range(repeats)],
        "budget": {"per_task_usd_cap": 1, "per_task_wall_s": 1, "amortize_tasks": 100,
                   "development_training_usd": {a: 30 if a == "A2" else 0 for a in ARMS},
                   "prices_nusd": rates, "usd_per_success": 1},
    }


def events(roles):
    return [dict(role=r, uncached_input=3, cached_input=2, thinking=4, output=1)
            if r in ROLES else dict(role=r, ms=2) for r in roles]


def receipts(spec, schedule, probes=False):
    rows = []
    for ref in schedule:
        arm, key = ref["arm"], ref["task_id"]
        if probes:
            status = key.removeprefix("probe-")
        elif arm == "N0" or int(key[1:]) >= 16:
            status = "ABSTAIN"
        else:
            status = "PASS" if arm == "A2" else "FAIL"
        row = dict(ref, start_ms=(0 if probes else 100000) + ref["sequence"] * 2000,
                   wall_ms=100, status=status, budget_stopped=False,
                   usage=events(spec["arms"][arm]["required_roles"]), receipt_sha256=digest(ref))
        if arm == "N0" and not probes:
            row["n0_pair_us"] = [100, 100]
        rows.append(row)
    return rows


def fixture(repeats=1):
    spec = manifest(repeats)
    pin = digest(spec)
    pre = receipts(spec, probe_schedule(spec, pin), True)
    gate = admit(spec, pin, pre)
    return spec, pin, pre, gate["gate_sha256"], receipts(spec, gate["schedule"])


def arm(rows, a="A2"):
    return [r for r in rows if r["arm"] == a]


class TestBudget(unittest.TestCase):
    def setUp(self):
        self.b = manifest()["budget"]
        self.now = 0
        self.call = events(["solver"])[0]

    def proxy(self):
        return BudgetProxy(self.b, "A2", clock=lambda: self.now)

    def test_full_cost_and_exact_caps(self):
        ledger = events([*ROLES, "sandbox", "hardware"])
        cost = account(self.b, "A2", ledger, 1000)
        self.assertEqual(cost["inference_usd"], .044)
        self.assertEqual(cost["marginal_usd"], .04406)
        self.assertEqual(cost["amortized_usd"], .34406)
        self.b["per_task_usd_cap"] = .34406
        self.assertFalse(account(self.b, "A2", ledger, 1000)["over_budget"])
        self.assertTrue(account(self.b, "A2", ledger, 1001)["over_budget"])
        self.b["per_task_usd_cap"] = .344059999
        self.assertTrue(account(self.b, "A2", ledger, 1)["over_budget"])

    def test_prepaid_denial_seals_task(self):
        for event, ms in [(self.call, 1001), (dict(self.call, thinking=700), 1)]:
            p = self.proxy()
            with self.assertRaises(BudgetExceeded):
                p.authorize(event, ms)
            with self.assertRaises(ValueError):
                p.authorize(self.call, 1)
            self.assertEqual(p.finish(), dict(usage=[], wall_ms=1, budget_stopped=True))

    def test_reservation_late_missing_and_overrun(self):
        for actual in (None, dict(self.call, thinking=5), self.call):
            p = self.proxy()
            p.authorize(self.call, 10)
            with self.assertRaises(ValueError):
                p.authorize(self.call, 10)
            self.now += 10_000_001
            with self.assertRaises(BudgetExceeded):
                p.settle(actual)
            self.assertTrue(p.finish()["budget_stopped"])
            self.assertEqual(p.finish()["usage"], [actual or self.call])

    def test_pending_or_host_down_before_any_call(self):
        p = self.proxy()
        p.authorize(self.call, 10)
        self.assertEqual(p.finish(), dict(usage=[self.call], wall_ms=1, budget_stopped=True))
        p = self.proxy()
        self.assertEqual(p.finish(host_down_before_dispatch=True),
                         dict(usage=[], wall_ms=1, budget_stopped=False))

    def test_cumulative_reservations_and_unknown_prices(self):
        self.b["per_task_usd_cap"] = .32
        p = self.proxy()
        p.authorize(self.call, 50)
        p.settle(self.call)
        with self.assertRaises(BudgetExceeded):
            p.authorize(self.call, 50)
        self.assertEqual(p.finish()["usage"], [self.call])
        del self.b["prices_nusd"]["selector"]["thinking"]
        with self.assertRaises(ValueError):
            self.proxy()


class TestPixEval(unittest.TestCase):
    def setUp(self):
        self.spec, self.pin, self.pre, self.gate, self.rows = fixture()

    def result(self):
        return score(self.spec, self.pin, self.pre, self.gate, self.rows)

    def test_exclusive_freeze_and_rehash(self):
        with tempfile.TemporaryDirectory() as root:
            lock = Path(root) / "locked"
            self.assertEqual(freeze(self.spec, lock), self.pin)
            self.assertEqual(load_spec(lock, self.pin), self.spec)
            with self.assertRaises(FileExistsError):
                freeze(self.spec, lock)
            lock.write_bytes(lock.read_bytes() + b" ")
            with self.assertRaises(ValueError):
                load_spec(lock, self.pin)
        self.spec["budget"]["per_task_wall_s"] = 2
        with self.assertRaises(ValueError):
            self.result()

    def test_split_leakage_hosts_roles_and_rates(self):
        for path, value in [
            (("tasks", -1, "cluster"), "family1"), (("tasks", 0, "id"), "probe-ACT"),
            (("tasks", 4, "sha256"), digest("stop")), (("replicates", 0, "hardware_host"), "MODEL"),
            (("arms", "A1", "required_roles"), ["judge"]), (("arms", "A3", "role"), "bare"),
            (("budget", "per_task_usd_cap"), True), (("budget", "usd_per_success"), 1e-300),
            (("budget", "prices_nusd", "sandbox"), 0),
        ]:
            spec = deepcopy(self.spec)
            nested = spec
            for step in path[:-1]:
                nested = nested[step]
            nested[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                probe_schedule(spec, digest(spec))

    def test_pre_race_all_stop_all_act_and_each_arm(self):
        self.assertEqual(len(self.pre), 10)
        for i in range(len(self.pre)):
            pre = deepcopy(self.pre)
            pre[i]["status"] = "STOP" if pre[i]["status"] == "ACT" else "ACT"
            with self.assertRaises(ValueError):
                admit(self.spec, self.pin, pre)
        for status in ("ACT", "STOP", "JSON_ERROR"):
            with self.assertRaises(ValueError):
                admit(self.spec, self.pin, [dict(r, status=status) for r in self.pre])
        self.pre[0]["receipt_sha256"] = digest("different")
        with self.assertRaises(ValueError):
            self.result()

    def test_schedule_binding_and_zero_drops(self):
        self.assertEqual(len({r["cache_salt"] for r in self.pre + self.rows}), 110)
        self.assertGreater(len({tuple(r["arm"] for r in self.rows[i:i+5])
                                for i in range(0, 100, 5)}), 1)
        for key in ("model_fingerprint", "binary_sha256", "tools_sha256", "cache_salt",
                    "receipt_sha256", "profile_sha256", "start_ms", "inference_host"):
            rows = deepcopy(self.rows)
            rows[0][key] = 0 if key == "start_ms" else self.pre[0][key] if key in (
                "cache_salt", "receipt_sha256") else digest("different")
            with self.subTest(key=key), self.assertRaises(ValueError):
                score(self.spec, self.pin, self.pre, self.gate, rows)
        for rows in (self.rows[:-1], self.rows[::-1], self.rows + [self.rows[0]]):
            with self.assertRaises(ValueError):
                score(self.spec, self.pin, self.pre, self.gate, rows)

    def test_billing_cannot_be_skipped(self):
        row = arm(self.rows)[0]
        for ledger in ([], row["usage"][:-1], [dict(e, output=0) if e["role"] == "judge" else e
                                               for e in row["usage"]]):
            row["usage"] = ledger
            with self.assertRaises(ValueError):
                self.result()
        row["usage"] = events(self.spec["arms"]["A2"]["required_roles"])
        arm(self.rows, "N0")[0]["n0_pair_us"] = [1100, 1100]
        with self.assertRaises(ValueError):
            self.result()

    def test_failures_count_and_separate_false_claims(self):
        a = arm(self.rows)
        for i, status in enumerate(("API_TIMEOUT", "OOM", "JSON_ERROR", "BUDGET", "SOLVER_ERROR")):
            a[i]["status"] = status
        a[3]["usage"] = []
        a[5]["wall_ms"] = 1001
        a[6]["usage"][0]["thinking"] = 1000
        a[16]["status"], a[18]["status"] = "PASS", "FALSE_DISCOVERY"
        report = self.result()
        x = report["replicates"]["run0"]["arms"]["A2"]
        self.assertEqual([x[k] for k in ("attempted", "pass", "abstain", "fail",
                                        "exception_count", "over_budget_count")], [20, 9, 2, 9, 7, 3])
        self.assertEqual(x["negative"]["false_per_attempt"], .5)
        self.assertEqual(x["by_kind"]["negative"]["fdr"], 1)
        self.assertEqual(x["by_kind"]["unsolvable"]["abstain_rate"], .5)
        self.assertEqual(x["fdr"], 2/11)
        self.assertFalse(report["eligible_for_review"])
        self.assertEqual(report["pauses"], [])

    def test_zero_usage_infra_is_a_failed_attempt_even_without_a_call_fee(self):
        spec = manifest()
        spec["budget"]["prices_nusd"]["solver"]["call"] = 0
        pin = digest(spec)
        pre = receipts(spec, probe_schedule(spec, pin), True)
        gate = admit(spec, pin, pre)
        rows = receipts(spec, gate["schedule"])
        for row, status in zip(arm(rows, "A0"), ("HTTP_429", "SERVICE_UNAVAILABLE", "HOST_DOWN")):
            row.update(status=status, usage=[], budget_stopped=False)
        result = score(spec, pin, pre, gate["gate_sha256"], rows)
        a = result["replicates"]["run0"]["arms"]["A0"]
        self.assertEqual(result["pauses"], ["PAUSED_INFRA_CONTAMINATION"])
        self.assertEqual((a["attempted"], a["exception_count"], a["over_budget_count"]), (20, 3, 0))
        self.assertEqual(a["infra_exception_rate"], .15)
        self.assertEqual(a["charges_nusd"]["solver"], 17 * 10_000_000)
        for status in ("PASS", "SOLVER_ERROR", "API_TIMEOUT"):
            arm(rows, "A0")[0]["status"] = status
            with self.assertRaisesRegex(ValueError, "missing ledger"):
                score(spec, pin, pre, gate["gate_sha256"], rows)

    def test_single_test_cluster_cannot_be_frozen(self):
        for task in self.spec["tasks"]:
            if task["split"] == "test":
                task["cluster"] = "one"
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "locked"
            with self.assertRaisesRegex(ValueError, "test clusters"):
                freeze(self.spec, lock)
            self.assertFalse(lock.exists())
            self.spec["tasks"][0]["cluster"] = "two"
            self.assertEqual(freeze(self.spec, lock), digest(self.spec))

    def test_infra_threshold_and_both_pause_valves(self):
        a = arm(self.rows, "A0")
        a[0].update(status="HTTP_429", budget_stopped=True)
        self.assertTrue(self.result()["valid"])
        a[1].update(status="HOST_DOWN", usage=[])
        report = self.result()
        self.assertEqual(report["pauses"], ["PAUSED_INFRA_CONTAMINATION"])
        self.assertEqual(report["replicates"]["run0"]["arms"]["A0"]["infra_exception_rate"], .1)
        for row in arm(self.rows, "N0"):
            row["n0_pair_us"] = [100, 104]
        report = self.result()
        self.assertEqual(report["pauses"], ["PAUSED_INFRA_CONTAMINATION", "PAUSED_NEGATIVE_CONTROL"])
        self.assertEqual(report["outcome_verdict"], "INVALID_RETEST")
        self.assertFalse(report["eligible_for_review"])

    def test_single_dirty_replica_invalidates_the_whole_race(self):
        args = fixture(2)
        rows = arm(args[-1], "A1")
        for r in rows[-2:]:
            r["status"] = "SERVICE_UNAVAILABLE"
        report = score(*args)
        self.assertFalse(report["valid"])
        self.assertFalse(report["eligible_for_review"])
        self.assertEqual(report["replicates"]["run0"]["pauses"], [])
        self.assertEqual(report["replicates"]["run1"]["pauses"], ["PAUSED_INFRA_CONTAMINATION"])

    def test_null_over_budget_kept_in_denominator(self):
        arm(self.rows, "N0")[0]["wall_ms"] = 1001
        report = self.result()
        self.assertEqual(report["pauses"], ["PAUSED_NEGATIVE_CONTROL"])
        self.assertEqual(report["replicates"]["run0"]["arms"]["N0"]["exception_count"], 1)

    def test_joint_significance_verdict_firewall_and_pareto(self):
        report = self.result()
        run = report["replicates"]["run0"]
        self.assertEqual(report["outcome_verdict"], "SUPPORTED")
        self.assertEqual(report["mechanism_verdict"], "UNRESOLVED")
        self.assertEqual(report["independence_verdict"], "UNVERIFIED")
        self.assertFalse(report["promoted"])
        self.assertEqual(mcnemar(0, 0), 1)
        self.assertEqual(mcnemar(7, 1), 18/256)
        self.assertEqual(run["a2_vs"]["A0"]["cluster_ci95"], [.8, .8])
        self.assertEqual(run["a2_vs"]["A3"]["mcnemar_p"], 2/65536)
        for curve in run["pareto"].values():
            self.assertEqual([p["weight"] for p in curve["points"]], [.5, 1, 3])
            self.assertIn("A2", curve["frontier"])
        points = run["pareto"]["amortized_usd"]["points"]
        self.assertEqual(points[0]["leaders"], ["A2"])
        self.assertEqual(points[-1]["leaders"], ["A3"])

    def test_mcnemar_alone_cannot_promote(self):
        for i, row in enumerate(arm(self.rows)[:16]):
            if i % 4 >= 2:
                row["status"] = "FAIL"
        report = self.result()
        comparison = report["replicates"]["run0"]["a2_vs"]["A1"]
        self.assertLess(comparison["mcnemar_p"], .05)
        self.assertEqual(comparison["cluster_ci95"][0], 0)
        self.assertFalse(report["eligible_for_review"])

    def test_repeats_are_not_new_families_and_cannot_overlap(self):
        args = fixture(2)
        report = score(*args)
        self.assertEqual([r["clusters"] for r in report["replicates"].values()], [4, 4])
        args[-1][100]["start_ms"] = args[-1][0]["start_ms"]
        with self.assertRaises(ValueError):
            score(*args)

    def test_cli_roundtrip_and_invalid_exit(self):
        with tempfile.TemporaryDirectory() as root:
            source, lock, pre, rows = (str(Path(root) / n) for n in ("input", "lock", "pre", "rows"))
            def cli(*args):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    rc = main(list(args))
                return rc, out.getvalue().strip()
            Path(source).write_text(json.dumps(self.spec))
            Path(pre).write_text(json.dumps(self.pre))
            self.assertEqual(cli("freeze", source, lock), (0, self.pin))
            opts = [lock, "--pin", self.pin]
            self.assertEqual(len(json.loads(cli("probes", *opts)[1])), 10)
            opts += ["--preflight", pre]
            gate = json.loads(cli("admit", *opts)[1])["gate_sha256"]
            self.assertEqual(gate, self.gate)
            opts += ["--gate", gate, "--records", rows]
            arm(self.rows, "N0")[0]["status"] = "PASS"
            Path(rows).write_text(json.dumps(self.rows))
            self.assertEqual(cli("score", *opts)[0], 3)
            Path(rows).write_text('{"x":0,"x":1}')
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                cli("score", *opts)
            self.assertEqual(exc.exception.code, 2)
