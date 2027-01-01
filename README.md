# Eight Arcminutes (`8′`) — Verified Discovery Engine (`v1.0.0`)

[English](README.md) | [简体中文](README.zh-CN.md) | [Release Notes](RELEASE_NOTES_v1.0.0.md)

**Eight Arcminutes (`8′`)** is an offline-verifiable scientific evaluation and archival replay engine designed to stop silent metric inflation, post-hoc cherry-picking, and false-positive promotions in iterative discovery workflows.

This `v1.0.0` cleanroom release ships the **zero-dependency Python 3.12 standard-library core**:

1. **Cryptographically Hash-Chained Archival Tidal Replay (`scripts/tide_audit.py` + `reports/relay/t44/` & `t45/`)** — reproduces every weekly RMSE, harmonic phase angle, custody link, and strong-control comparison across two real NOAA CO-OPS tidal stations (`8443970` Boston and `9447130` Seattle), including the preserved negative counterexamples that block promotion (`promotion: false`).
2. **PIX-EVAL v1.0 Evaluation Primitives (`lab/pix_eval/`)** — deterministic protocol locking, budget accounting, and anti-cheat scoring primitives with bit-exact synthetic receipt verification (`SHA-256: 38d5a104020c14970e99e272c6f4b3ff9ab856eccb7cd61b81c92ce648e2abc1`).
3. **MDL Review Guard (`lab/mdl_review.py`)** — minimum-description-length complexity and overfitting review rules.
4. **Fail-Closed Verification & Negative Regression Suite (`scripts/verify_offline.py` + `tests/`)** — proves that dropping a failing station, weakening the strong control, hiding a phase failure, forging `predicted_joint_effect` / `beats_all`, tampering with any archived JSON byte, or promoting a retrospective result all fail closed.

> **Honest Scope Boundary**: Passing all offline checks verifies **archival scoring integrity and evaluation-rule determinism only**. This release makes **zero live model calls**, requires **no network access or third-party packages**, does not bundle the full numerical solver, and **does not claim scientific promotion or physical mechanism confirmation** (`promotion: false`).

---

## 30-Second Quickstart

Requirements: **Python 3.12+** (standard library only; no `pip install`, no NumPy, no network required).

```sh
# 1. Replay and verify the archived dual-station NOAA tidal scoring chain
python3 -IBS scripts/tide_audit.py --scores-only

# 2. Run the full offline verification suite (PIX-EVAL, MDL review, archival integrity, and fail-closed counterexample guards)
python3 -IBS scripts/verify_offline.py
```

Expected key fields from `scripts/tide_audit.py --scores-only`:
- `"solver_replay": false`
- `"promotion": false`
- `"model_calls": 0`
- `"original_pair": "incomplete"` (preserving the initial San Francisco `9414290` gap record in `reports/relay/t44/9414290-gap.json`)
- `"next_question": "omitted_components_vs_estimation_variance"`

---

## Two Mandatory Counterexamples & Known Limitations

Inspect `t45.<station>.terminal.revision.against.rebuild_refined` (the strong control: a from-scratch rebuild also permitted local refinement; percentage gains are computed from **unrounded RMSE**, whereas recomputing Seattle from the displayed 3-decimal rounded RMSE gives `15.7940%` instead of `15.7939%`):

| Station | Valid Hours | Weekly Wins vs Strong Control | RMSE Gain (Unrounded) | RMSE Gate (`>= 5%`) | Phase Criterion | Joint Effect | `beats_all` |
|---|---:|---:|---:|---|---|---|---|
| **Boston (`8443970`)** | 1,968 | 4 / 4 | `2.6001%` | `false` | `true` | `true` | `false` |
| **Seattle (`9447130`)** | 1,968 | 4 / 4 | `15.7939%` | `true` | `false` | `false` | `true` |

1. **Why Seattle (`9447130`) fails the joint criterion despite a `15.7939%` RMSE reduction (4/4 weekly wins)**:
   The pre-registered mechanistic prediction required late-window phase error reduction (weeks 3–4) to exceed early-window reduction (weeks 1–2). Measured weekly phase improvements were `+2.01° / +11.16° / +5.10° / -1.49°`: late mean `1.80°` < early mean `6.59°` (`phase_criterion: false`, `predicted_joint_effect: false`). Boston (`8443970`) failed in the **opposite** direction (phase passed, RMSE gain `2.6001% < 5%`). Averaging across stations to declare success is strictly forbidden.
2. **Shared Observation-Window Limitation**:
   Each round selected the highest-disagreement window among three 3-day candidates, and all baselines shared the revealed observations. Replaying the archive verifies offline consistency of highest-disagreement selection only; it does **not** yet benchmark adaptive window selection against fixed or randomized window selection.

---

## Repository Layout

```text
.
├── .github/workflows/offline-verify.yml   # Stdlib-only CI + zero compiled-artifact check
├── LICENSE                                # Apache-2.0 (code, scripts, tests, structured artifacts)
├── LICENSE-CONTENT.md                     # CC BY 4.0 (documentation and explanatory prose)
├── README.md                              # English overview & Quickstart
├── README.zh-CN.md                        # Chinese overview & Quickstart
├── RELEASE_NOTES_v1.0.0.md                # v1.0.0 release summary & verification receipts
├── VERSION                                # 1.0.0
├── lab/
│   ├── __init__.py
│   ├── mdl_review.py                      # MDL complexity & overfitting review rules
│   └── pix_eval/                          # PIX-EVAL v1.0 protocol, budget, and scoring core
├── reports/relay/
│   ├── t44/                               # 2024 archived NOAA lock, custody, gap record & receipts
│   └── t45/                               # 2025 archived NOAA lock, custody & dual-station receipts
├── scripts/
│   ├── tide_audit.py                      # Hash-chain verifier, RMSE & complex-projection phase checker
│   └── verify_offline.py                  # Full stdlib offline verification entrypoint
└── tests/
    ├── behavioral/
    │   ├── test_mdl_review.py             # MDL review behavioral tests
    │   ├── test_pix_eval.py               # PIX-EVAL v1.0 behavioral & synthetic receipt tests
    │   └── test_tide_scores.py            # Tamper-detection & follow-up routing tests
    └── ci/
        └── test_offline.py                # 9 fail-closed counterexample, byte-integrity & test-discovery guards
```

---

## Licensing & Data Provenance

- **Code, Scripts, Tests & Project Artifacts**: Licensed under **Apache License 2.0** (full text in [`LICENSE`](LICENSE); `Copyright 2026 PIX Moving / Eight Arcminutes Contributors`).
- **Documentation & Prose**: Licensed under **CC BY 4.0** (see [`LICENSE-CONTENT.md`](LICENSE-CONTENT.md)).
- **Archived Observational Data**: Raw hourly water-level series inside `reports/relay/t44/` and `reports/relay/t45/` originate from **NOAA CO-OPS** verified observations (United States federal public-domain data; product `hourly_height`, datum `MSL`, timezone `GMT`, metric values stored as integer millimeters, quality flags `0,0`, zero interpolation):
  - **T44 (2024, starting `2024-04-27`)**: Boston `8443970`, supplemental Seattle `9447130`, and preserved initial San Francisco `9414290` gap record (`9414290-gap.json`).
  - **T45 (2025, starting `2025-07-21`)**: Boston `8443970` and Seattle `9447130`.
  - Official NOAA disclaimers: <https://tidesandcurrents.noaa.gov/disclaimers.html>
