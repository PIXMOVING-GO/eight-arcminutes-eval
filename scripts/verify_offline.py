"""Standard-library offline verification runner for Eight Arcminutes v1.0.0.

Verifies the archived NOAA tidal scoring replay, PIX-EVAL synthetic receipt
determinism, MDL review rules, and fail-closed counterexample guards using
only the Python 3.12 standard library. Passing this check verifies offline
reproducibility and integrity only; it does not authorize scientific promotion.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
BEHAVIORAL_SUITES = ("test_pix_eval", "test_mdl_review", "test_tide_scores")
FIXTURE_SHA256 = "38d5a104020c14970e99e272c6f4b3ff9ab856eccb7cd61b81c92ce648e2abc1"

ARCHIVAL_SHA256: dict[str, str] = {
    "LICENSE": "c2cb8c34a32abd0a01ff0f81fc1c2a9ddfc42370a36c6a594dd3ea3a351e0a54",
    "reports/relay/t44/8443970-0.json": "945b49c5b1a1a6e7eb5744c1196e45c0fadaa95820dbb303aab0a19e452c16cc",
    "reports/relay/t44/8443970-1.json": "1dfac26e1de9df4a3708f2f99f9de5a26de81bc9f42ebc518a86a1068bb8c284",
    "reports/relay/t44/8443970-2.json": "a948813aba799f999585d3eac0408766b7d1cc9ee6a223d62f309e20a82c2ba2",
    "reports/relay/t44/8443970-3.json": "d8bb77f5388593d3c76fb6eb6551c09aada1c801e698296bb59373399c6df3a2",
    "reports/relay/t44/8443970-4.json": "414d5d870413cd53d940734c4a9fcb32d420ff5c72d1086f1394aabf045c110e",
    "reports/relay/t44/8443970-5.json": "d98ddab5ec0223588edf754e42449be663d5bf883d4d39e995294bca3309a8bc",
    "reports/relay/t44/8443970-6.json": "1adba4a533c7dd014e748694a6a9b3c06b1aac87596736becc815e2c2bfb3e6f",
    "reports/relay/t44/9414290-gap.json": "c0922418b65eeb0da09be265f93db7a9b9a98bb31e0fd1544dd7d6b1b326072f",
    "reports/relay/t44/custody.json": "0349b6756305e016cd042d66b2f8bd170442841528b95ded424a03aaa69fc4d9",
    "reports/relay/t44/lock.json": "6000ce5b345dfe94ab2f3994f35192fd0442916f98644fd5e2dfee986a8ad0dd",
    "reports/relay/t44/supplement/9447130-0.json": "4c09ba82b320573d9a5814fa14720d246d4cf37948f25db2695c4fdbc9ee67be",
    "reports/relay/t44/supplement/9447130-1.json": "335260abe9fff41935ae55d79955280e60879fedd190f6a57cb28659f4409b92",
    "reports/relay/t44/supplement/9447130-2.json": "1b84af31fa474b06c32fd1aac869b7d8ac799451c13cd79c5390c4e06a733dd3",
    "reports/relay/t44/supplement/9447130-3.json": "d822ae9b0b04e6810aa02aa1f4b65b59fc13d920925b50b15210b1d1134188e8",
    "reports/relay/t44/supplement/9447130-4.json": "32ae116838d8a19ecae192ead4fb4e7aae852eb0e4ae14153e177651f67573a4",
    "reports/relay/t44/supplement/9447130-5.json": "8526d69f920409116195786f9b0131cc2d1741be367438c449228d261638ad6f",
    "reports/relay/t44/supplement/9447130-6.json": "5fae415f2777f786e8b07ae68246e87b84bf49e54f137ecdba89ccc93db90e33",
    "reports/relay/t44/supplement/lock.json": "1e83d3004fe592d599e2cce8cc75a9d834ebcf2d6043e231a5daf31808f3496a",
    "reports/relay/t45/8443970-0.json": "0d0ecb5b12ebc22787dffdad948b24115322b4c00006944380d67f6410c897af",
    "reports/relay/t45/8443970-1.json": "5a9c5366e96d8b2f06ce466712bb445743c4f378d8416abf8b1ef0a643989aab",
    "reports/relay/t45/8443970-2.json": "b59f1a679a4a5e7b6909dfb4c2f8243711dab9d33ba32b06a4edb6c3ed89ac9a",
    "reports/relay/t45/8443970-3.json": "112fefc96d029c575bbc583384979c64ad8f4a2e040bb34abdaa038f62a3b4f5",
    "reports/relay/t45/8443970-4.json": "3cd0106286d913c8848bcd46a051d305d72e18828f73e4ed272a9fe75a419012",
    "reports/relay/t45/8443970-5.json": "02cf463a02f66e844601803b58bcf00045927f58879016ecb2fdb85d22e375f2",
    "reports/relay/t45/8443970-6.json": "c2ac8c20f02b2a1dd8f524cd20e5d638a5e4f7a4ef3cab5f1bcbf24559d2bd3d",
    "reports/relay/t45/9447130-0.json": "5309f71f16b85605f53897a8cf17cbca9333aa6accf2b4e60928ea586d3a08b1",
    "reports/relay/t45/9447130-1.json": "72c856c9a9cd7a318f0faae89c681b9c9607a2aac8db653cb09d36c691d37ca9",
    "reports/relay/t45/9447130-2.json": "defee2ccf58427e475e354e2dd4acd0a0c82244f19dbe0e2335be14d5e177a22",
    "reports/relay/t45/9447130-3.json": "ce12d11cdb9533694bd50cfd513fb4fe3615bb432473ee191a8320f87bf3044b",
    "reports/relay/t45/9447130-4.json": "fdd79b539181592a37f2eb66eecb817468dfe9a5da07f9d945a03029ce41497c",
    "reports/relay/t45/9447130-5.json": "fa5232ccdf2c2f578952d766b474d2e90ad79b73fb4c20440322eb49849c8d4f",
    "reports/relay/t45/9447130-6.json": "d457fced7ab9fd673f1b6ba29a0b93b42c6df5d5393745f61815460b5f979b16",
    "reports/relay/t45/custody.json": "93a53afa64f3c9aee9dba03a0e8d9765566f3911d0e501139f2b214f4e3014c9",
    "reports/relay/t45/lock.json": "56752621b80bad4549ba4ec2b32a4d088e07765eaf16e58162c7a18c4e7f49b7",
    "scripts/tide_audit.py": "251f0a3de6b7582f7d5f5d339b355e7b259636d2ca4fb25f1390cf9f467cee52",
}

REQUIRED_TESTS: tuple[str, ...] = (
    "test_pix_eval.TestBudget.test_cumulative_reservations_and_unknown_prices",
    "test_pix_eval.TestBudget.test_full_cost_and_exact_caps",
    "test_pix_eval.TestBudget.test_pending_or_host_down_before_any_call",
    "test_pix_eval.TestBudget.test_prepaid_denial_seals_task",
    "test_pix_eval.TestBudget.test_reservation_late_missing_and_overrun",
    "test_pix_eval.TestPixEval.test_billing_cannot_be_skipped",
    "test_pix_eval.TestPixEval.test_cli_roundtrip_and_invalid_exit",
    "test_pix_eval.TestPixEval.test_exclusive_freeze_and_rehash",
    "test_pix_eval.TestPixEval.test_failures_count_and_separate_false_claims",
    "test_pix_eval.TestPixEval.test_infra_threshold_and_both_pause_valves",
    "test_pix_eval.TestPixEval.test_joint_significance_verdict_firewall_and_pareto",
    "test_pix_eval.TestPixEval.test_mcnemar_alone_cannot_promote",
    "test_pix_eval.TestPixEval.test_null_over_budget_kept_in_denominator",
    "test_pix_eval.TestPixEval.test_pre_race_all_stop_all_act_and_each_arm",
    "test_pix_eval.TestPixEval.test_repeats_are_not_new_families_and_cannot_overlap",
    "test_pix_eval.TestPixEval.test_schedule_binding_and_zero_drops",
    "test_pix_eval.TestPixEval.test_single_dirty_replica_invalidates_the_whole_race",
    "test_pix_eval.TestPixEval.test_single_test_cluster_cannot_be_frozen",
    "test_pix_eval.TestPixEval.test_split_leakage_hosts_roles_and_rates",
    "test_pix_eval.TestPixEval.test_zero_usage_infra_is_a_failed_attempt_even_without_a_call_fee",
    "test_mdl_review.MdlReviewTests.test_bad_inputs_never_become_no_alert",
    "test_mdl_review.MdlReviewTests.test_bounds_apply_to_both_sides_and_compound_ranges",
    "test_mdl_review.MdlReviewTests.test_cli_reads_only_and_never_executes_source",
    "test_mdl_review.MdlReviewTests.test_defensive_changes_stay_quiet_even_with_both_secondary_signals",
    "test_mdl_review.MdlReviewTests.test_guard_cannot_mask_a_simultaneous_vocabulary_patch",
    "test_mdl_review.MdlReviewTests.test_joint_trigger_and_boundaries",
    "test_mdl_review.MdlReviewTests.test_raising_alone_cannot_exempt_dispatch_or_hide_extra_work",
    "test_mdl_review.MdlReviewTests.test_threshold_enumeration_cannot_hide_as_guard_code",
    "test_mdl_review.MdlReviewTests.test_zlib9_canonical_ast_and_no_format_alert",
    "test_tide_scores.ArchivalScoringIntegrityTests.test_followup_routing_requires_both_endpoints",
    "test_tide_scores.ArchivalScoringIntegrityTests.test_scores_only_replay",
    "test_tide_scores.ArchivalScoringIntegrityTests.test_tampered_chain_fails_closed",
    "test_offline.ArchivedCounterexamples.test_contradictory_beats_all",
    "test_offline.ArchivedCounterexamples.test_contradictory_predicted_joint_effect",
    "test_offline.ArchivedCounterexamples.test_custody_trailing_whitespace_fails_byte_integrity",
    "test_offline.ArchivedCounterexamples.test_drop_failed_station",
    "test_offline.ArchivedCounterexamples.test_hide_phase_failure",
    "test_offline.ArchivedCounterexamples.test_missing_required_test_group_fails_closed",
    "test_offline.ArchivedCounterexamples.test_original_pair_retained",
    "test_offline.ArchivedCounterexamples.test_promote_retrospective_result",
    "test_offline.ArchivedCounterexamples.test_replace_strong_control",
)


def check(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def check_archival_bytes(root: Path) -> int:
    """Verify exact byte integrity of all 36 locked archival files (separate from parsed-JSON checks)."""
    relay_root = root / "reports" / "relay"
    check(relay_root.is_dir(), f"missing archival relay directory: {relay_root}")
    expected_relay = {
        rel for rel in ARCHIVAL_SHA256 if rel.startswith("reports/relay/")
    }
    actual_relay = {
        path.relative_to(root).as_posix()
        for path in relay_root.rglob("*")
        if path.is_file()
    }
    check(
        actual_relay == expected_relay,
        f"archival file set mismatch under reports/relay: "
        f"missing={sorted(expected_relay - actual_relay)}, "
        f"extra={sorted(actual_relay - expected_relay)}",
    )
    for rel, expected_digest in sorted(ARCHIVAL_SHA256.items()):
        target = root / rel
        check(target.is_file(), f"missing locked archival file: {rel}")
        actual_digest = hashlib.sha256(target.read_bytes()).hexdigest()
        check(
            actual_digest == expected_digest,
            f"archival byte mismatch for {rel}: expected {expected_digest}, got {actual_digest}",
        )
    return len(ARCHIVAL_SHA256)


def collect_test_ids(suite: unittest.TestSuite) -> list[str]:
    ids: list[str] = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            ids.extend(collect_test_ids(item))
        else:
            ids.append(item.id())
    return ids


def check_discovered_tests(suite: unittest.TestSuite) -> list[str]:
    """Fail closed if any required test group or method is missing, duplicated, or altered."""
    discovered = collect_test_ids(suite)
    check(
        len(discovered) == len(set(discovered)),
        "duplicate test IDs discovered in offline suite",
    )
    expected_set = set(REQUIRED_TESTS)
    actual_set = set(discovered)
    missing = sorted(expected_set - actual_set)
    extra = sorted(actual_set - expected_set)
    check(
        not missing and not extra,
        f"required test set mismatch: missing={missing}, extra={extra}",
    )
    return discovered


def check_tides(report: dict) -> dict:
    check(
        report["promotion"] is False
        and report["solver_replay"] is False
        and report["model_calls"] == 0
        and report["original_pair"] == "incomplete",
        "expected archival scoring without promotion",
    )
    check(
        report["next_question"] == "omitted_components_vs_estimation_variance",
        "follow-up routing changed",
    )
    expected = {
        "8443970": (2.6001, False, True, True, False),
        "9447130": (15.7939, True, False, False, True),
    }
    check(set(report["t45"]) == set(expected), "unexpected site set")
    output = {}
    for site, (gain, passed, phase, joint, beats_all) in expected.items():
        case = report["t45"][site]
        revision = case["terminal"]["revision"]
        comparison = revision["against"]["rebuild_refined"]
        recursive_cmp = revision["against"]["recursive"]
        check(
            case["valid"] == 1968
            and comparison["wins"] == 4
            and comparison["gain_pct"] == gain
            and comparison["passed"] is passed
            and revision["phase_criterion"] is phase
            and revision["predicted_joint_effect"] is joint
            and revision["beats_all"] is beats_all,
            f"unexpected T45 record for {site}",
        )
        # Re-check logical consistency between component criteria and aggregate flags
        check(
            revision["predicted_joint_effect"] is (recursive_cmp["passed"] and revision["phase_criterion"]),
            f"inconsistent predicted_joint_effect for {site}",
        )
        check(
            revision["beats_all"] is all(c["passed"] for c in revision["against"].values()),
            f"inconsistent beats_all for {site}",
        )
        output[site] = {
            "rebuild_refined": comparison,
            "phase_criterion": phase,
            "predicted_joint_effect": joint,
            "beats_all": beats_all,
        }
    return output


def main() -> None:
    check(Path.cwd().resolve() == ROOT, "run from repository root")
    check(sys.version_info >= (3, 12), "use Python 3.12 or newer")
    archival_verified = check_archival_bytes(ROOT)
    sys.path[:0] = [str(ROOT), str(ROOT / "tests" / "behavioral"), str(ROOT / "tests" / "ci")]
    suite = unittest.TestSuite()
    for name in (*BEHAVIORAL_SUITES, "test_offline"):
        suite.addTests(unittest.defaultTestLoader.loadTestsFromName(name))
    discovered = check_discovered_tests(suite)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    check(
        result.wasSuccessful()
        and not result.skipped
        and not result.expectedFailures
        and result.testsRun == len(REQUIRED_TESTS),
        "expected all required offline checks to run and pass with zero skips",
    )
    from test_pix_eval import digest, fixture, score

    checksum = digest(score(*fixture()))
    check(checksum == FIXTURE_SHA256, "PIX-EVAL synthetic receipt changed")
    report = json.loads(
        subprocess.check_output(
            [sys.executable, "-IBS", "scripts/tide_audit.py", "--scores-only"],
            cwd=ROOT,
            timeout=60,
        )
    )
    print(
        json.dumps(
            {
                "archival_bytes_verified": archival_verified,
                "required_tests_verified": len(discovered),
                "tests": result.testsRun,
                "skipped": len(result.skipped),
                "synthetic_sha256": checksum,
                "archived_t45": check_tides(report),
                "promotion": report["promotion"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
