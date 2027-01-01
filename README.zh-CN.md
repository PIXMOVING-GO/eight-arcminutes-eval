# 8′ 发现引擎 — 可验证离线评测与归档复算核心（`v1.0.0`）

[English](README.md) | [简体中文](README.zh-CN.md) | [发版说明](RELEASE_NOTES_v1.0.0.md)

**8′ 发现引擎（Eight Arcminutes）** 是一套面向迭代式科学发现流程的**离线可验证评测与归档复算引擎**，核心目标是在评测端彻底阻断指标注水、事后挑样本与假阳性晋升。

本次 `v1.0.0` 纯净开源版本提供**零外部依赖的 Python 3.12 标准库核心**：

1. **加密哈希链双站潮位归档复算（`scripts/tide_audit.py` + `reports/relay/t44/`、`t45/`）**：完整复核两个真实 NOAA CO-OPS 潮位站（波士顿 `8443970` 与西雅图 `9447130`）的全部哈希链封条、逐周 RMSE、谐波相位角改善与强对照比较，完整保留阻断晋升的负向反例（`promotion: false`）。
2. **PIX-EVAL v1.0 评测原语（`lab/pix_eval/`）**：确定性协议锁、预算核算与防作弊计分核心，附标准合成回执位级确定性校验（`SHA-256: 38d5a104020c14970e99e272c6f4b3ff9ab856eccb7cd61b81c92ce648e2abc1`）。
3. **MDL 复杂度审查护栏（`lab/mdl_review.py`）**：最小描述长度（MDL）复杂度与过拟合审查规则。
4. **失败即闭锁（Fail-Closed）离线验收与负例回归套件（`scripts/verify_offline.py` + `tests/`）**：验证丢弃失败站点、偷换强对照、隐藏相位失败、伪造 `predicted_joint_effect` / `beats_all` 布尔结论、篡改归档 JSON 任意单字节或强行晋升历史结果时，系统全部严格报错拦截。

> **诚实边界声明**：全部离线测试通过仅证明**归档计分一致性与评测规则确定性**。本版本**零在线模型调用**、**无需联网或第三方依赖**、未打包完整数值求解器，**不构成科学晋升批准或物理机理确认**（`promotion: false`）。

---

## 30 秒快速复现

环境要求：**Python 3.12+**（仅使用标准库；无需 `pip install`、无需 NumPy、无需联网）。

```sh
# 1. 复算并校验双站 NOAA 潮位归档哈希链与评分
python3 -IBS scripts/tide_audit.py --scores-only

# 2. 运行完整离线验证套件（PIX-EVAL、MDL 审查、36 份归档逐字节防篡改、41 项必跑测试锁与 9 项必挂反例护栏）
python3 -IBS scripts/verify_offline.py
```

`scripts/tide_audit.py --scores-only` 预期关键输出：
- `"solver_replay": false`
- `"promotion": false`
- `"model_calls": 0`
- `"original_pair": "incomplete"`（原样保留旧金山 `9414290` 初始缺测记录 `reports/relay/t44/9414290-gap.json`）
- `"next_question": "omitted_components_vs_estimation_variance"`

---

## 两项必核反例与已知局限

在 `t45.<站号>.terminal.revision.against.rebuild_refined` 下读取强对照（同样允许局部微调的从头重建；以下降幅均基于**未舍入 RMSE** 计算，直接用展示的三位小数 RMSE 反推西雅图会得 `15.7940%` 而非 `15.7939%`）：

| 站点 | 有效小时数 | 相对强对照周胜 | RMSE 降幅（未舍入） | 5% 降幅门槛 | 相位判据 | 联合判据 | `beats_all` |
|---|---:|---:|---:|---|---|---|---|
| **波士顿（`8443970`）** | 1,968 | 4 / 4 | `2.6001%` | `false` | `true` | `true` | `false` |
| **西雅图（`9447130`）** | 1,968 | 4 / 4 | `15.7939%` | `true` | `false` | `false` | `true` |

1. **西雅图（`9447130`）RMSE 降低 `15.7939%`（4/4 周胜），为何仍未通过联合判据？**
   预设机理预测要求“后两周相位角误差降幅大于前两周”。实测西雅图逐周相位改善为 `+2.01° / +11.16° / +5.10° / -1.49°`，后两周均值 `1.80°` 小于前两周均值 `6.59°`（`phase_criterion: false`、`predicted_joint_effect: false`）。波士顿（`8443970`）失败方向恰好相反（相位通过，但误差降幅 `2.6001% < 5%`）。严禁跨站平均后宣称通过。
2. **共用观察窗局限**：
   每轮在三个 3 日候选窗中选取预测分歧最大者，且所有对照共用已揭示数据。离线复算仅验证“选到分歧最大窗”这一步的记录一致性，**尚未对比固定选窗或随机选窗的真实净收益**。

---

## 目录结构

```text
.
├── .github/workflows/offline-verify.yml   # 标准库离线 CI 与零编译产物门禁
├── LICENSE                                # Apache-2.0（代码、脚本、测试与结构化产物）
├── LICENSE-CONTENT.md                     # CC BY 4.0（文档与说明正文）
├── README.md                              # 英文主说明与 Quickstart
├── README.zh-CN.md                        # 中文主说明与 Quickstart
├── RELEASE_NOTES_v1.0.0.md                # v1.0.0 发版说明与复验回执
├── VERSION                                # 1.0.0
├── lab/
│   ├── __init__.py
│   ├── mdl_review.py                      # MDL 复杂度与过拟合审查规则
│   └── pix_eval/                          # PIX-EVAL v1.0 协议、预算与计分核心
├── reports/relay/
│   ├── t44/                               # 2024 年 NOAA 归档锁、保管记录、缺测原件与回执
│   └── t45/                               # 2025 年 NOAA 归档锁、保管记录与双站回执
├── scripts/
│   ├── tide_audit.py                      # 哈希链校验、RMSE 与复数投影相位角复算脚本
│   └── verify_offline.py                  # 标准库全量离线验证入口
└── tests/
    ├── behavioral/
    │   ├── test_mdl_review.py             # MDL 审查行为测试
    │   ├── test_pix_eval.py               # PIX-EVAL v1.0 行为与合成回执确定性测试
    │   └── test_tide_scores.py            # 哈希链防篡改与后续问题路由测试
    └── ci/
        └── test_offline.py                # 9 项失败即闭锁反例、单字节防篡改与必跑测试发现护栏
```

---

## 开源许可与数据溯源（严格分列）

- **代码、脚本、测试与项目产物**：采用 **Apache License 2.0** 许可（全文见 [`LICENSE`](LICENSE)；`Copyright 2026 PIX Moving / Eight Arcminutes Contributors`）。
- **文档与说明正文**：采用 **CC BY 4.0** 许可（见 [`LICENSE-CONTENT.md`](LICENSE-CONTENT.md)）。
- **归档原始观测数据**：`reports/relay/t44/` 与 `reports/relay/t45/` 中的逐小时水位观测来源于 **NOAA CO-OPS** 官方核验接口（美国联邦公共领域数据；产品 `hourly_height`、高程基准 `MSL`、时区 `GMT`、公制单位换算为整数毫米存储，质控标志要求 `0,0`，零插值）：
  - **T44（2024 年，`2024-04-27` 起）**：波士顿 `8443970`、补充西雅图 `9447130`，及原样保留的旧金山 `9414290` 初始缺测记录（`9414290-gap.json`）。
  - **T45（2025 年，`2025-07-21` 起）**：波士顿 `8443970` 与西雅图 `9447130`。
  - 官方免责声明：<https://tidesandcurrents.noaa.gov/disclaimers.html>
