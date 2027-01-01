# Release Notes — Eight Arcminutes (`8′`) `v1.0.0` (2027-01-01)

## Highlights

`v1.0.0` is the initial public cleanroom release of the **Eight Arcminutes (`8′`) Verified Discovery Engine** offline evaluation and archival replay core.

Built to run strictly on the **Python 3.12+ standard library** with zero network calls and zero third-party packages, this release makes the full verification boundary transparent and independently reproducible:

- **Archival NOAA Dual-Station Tidal Replay (`scripts/tide_audit.py` + `reports/relay/t44/` & `t45/`)**
  - Verifies 14 hash-chained station-step records per run (28 total across both runs: `7` steps × `2` stations per run) and `1,968` verified hourly observations per station per run (NOAA CO-OPS `hourly_height`, `MSL`, `GMT`, QC `0,0`, zero interpolation).
  - Recomputes weekly RMSE and harmonic phase improvements directly from archived integer-millimeter observations and forecasts, confirming both stations fail promotion in opposite directions (`Boston 8443970`: `2.6001%` gain < `5%` gate; `Seattle 9447130`: `15.7939%` gain but late-window phase improvement `1.80°` < early `6.59°`).
  - Preserves the incomplete original pair record (`9414290-gap.json`), keeping `promotion: false` and routing cleanly to `next_question: omitted_components_vs_estimation_variance`.
- **PIX-EVAL v1.0 & MDL Review Core (`lab/pix_eval/`, `lab/mdl_review.py`)**
  - Protocol pre-registration locks, budget accounting, anti-cheat scoring primitives, and minimum-description-length (MDL) complexity review rules.
  - Bit-exact synthetic receipt verification: `38d5a104020c14970e99e272c6f4b3ff9ab856eccb7cd61b81c92ce648e2abc1`.
- **Hardened Fail-Closed Offline Verification (`scripts/verify_offline.py`, `tests/ci/test_offline.py`, `tests/behavioral/test_tide_scores.py`)**
  - Includes 9 fail-closed negative tests covering dropped stations, substituted strong controls, hidden phase failures, unauthorized retrospective promotion, contradictory `predicted_joint_effect` / `beats_all` flags, single-byte custody/archive tampering (all 36 locked archival files byte-pinned separately from parsed-JSON replay), and missing required test groups (exact 41-test ID discovery lock).
- **Dual License System & Cleanroom Release Hygiene**
  - **Code & structured artifacts**: Apache License 2.0 (`LICENSE`).
  - **Documentation & prose**: CC BY 4.0 (`LICENSE-CONTENT.md`).
  - **NOAA CO-OPS observational records**: US Federal Public Domain (see NOAA disclaimers).
  - Single-commit cleanroom tree with zero compiled artifacts (`__pycache__` / `.pyc`) and zero secrets or internal environment references.

## Verification Commands

```sh
python3 -IBS scripts/tide_audit.py --scores-only
python3 -IBS scripts/verify_offline.py
```

## Non-Claims & Known Boundaries

- This release does **not** perform live model calls, does **not** bundle the optional numerical solver (`solver_replay: false`), and does **not** claim scientific promotion (`promotion: false`) or physical mechanism confirmation.
- Adaptive observation-window selection has not yet been benchmarked against fixed or randomized window baselines on independent future datasets.

---

## 中文摘要（`v1.0.0` · `2027-01-01`）

`v1.0.0` 为 **8′ 发现引擎** 首个纯净公开版本，完整开放仅依赖 **Python 3.12+ 标准库** 的离线评测与归档复算核心：

- **双站 NOAA 潮位加密哈希链归档复算**：完整校验 `T44/T45` 每轮 `14` 份、两轮共 `28` 份站点步骤记录，每站每轮 `1,968` 小时实测水位，以及波士顿（`2.6001%` 未过 `5%` 门槛）/ 西雅图（`15.7939%` 降幅但相位判据未过）两项反方向反例，严格维持 `promotion: false` 与 `next_question: omitted_components_vs_estimation_variance`。
- **PIX-EVAL v1.0 与 MDL 审查核心**：开放协议锁、预算核算、防作弊计分与 MDL 复杂度审查原语，标准合成回执 SHA-256 逐位复现（`38d5a104...abc1`）。
- **失败即闭锁离线验证套件**：内置 9 项负例护栏（覆盖站点丢弃、强对照替换、相位隐藏、越权晋升、`predicted_joint_effect`/`beats_all` 矛盾标志、全部 36 份归档文件含 `custody.json` 的逐字节防篡改锁，以及 41 项必跑测试 ID 精确发现锁）。
- **双轨开源许可**：代码与结构化产物采用 `Apache-2.0`（`LICENSE`），文档正文采用 `CC BY 4.0`（`LICENSE-CONTENT.md`），NOAA 原始水位观测属美国联邦公共领域数据。
- **明确不宣称事项**：本版零在线模型调用、不含可选数值求解器、不构成科学晋升或物理机理确认。
