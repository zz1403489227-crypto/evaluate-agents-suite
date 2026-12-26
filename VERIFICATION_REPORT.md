# `evaluate-agents` 独立自测考卷与验收报告（`VERIFICATION_REPORT`）

> 遵循《Agent 评测工作全貌》第 19.3 节与 19.7 节规范构建与验收。全部考题、标准答案与埋错标签严格隔离于 `/home/antigravity/evaluate-agents-evals/`，未修改 `/home/antigravity/evaluate-agents-suite/` 内任何文件，也未改动既有 [test_scripts.py](file:///home/antigravity/evaluate-agents-evals/tests/test_scripts.py)。

## 一、总体结论

- **四门禁综合结果**：`PASS`（`all_ok = true`，[run_exam_verification.py](file:///home/antigravity/evaluate-agents-evals/run_exam_verification.py) 退出码 `0`）。
- **防开卷泄题扫描（Gate 1）**：`PASS` — 扫描 `/home/antigravity/evaluate-agents-suite/` 共 `43` 个文件、`27` 个唯一指纹 ID，命中 `0` 处泄题。
- **20 句触发与二级路由测试集（Gate 2）**：`PASS` — `10` 正例 + `10` 高迷惑性近义反例，覆盖 `SKILL.md` 路由表场景 `2..11`；正例指向的 `47` 条 `playbooks/` / `packs/` / `adapters/` / `references/` / `governance/` / `registries/` / `scripts/` 路径 100% 存在且与 `SKILL.md` 路由行严格一致；目标包 `lint_gate.py --self-check` 通过（`SKILL.md` 体积 `7,341 B < 8,000 B`，`errors=0`，`warnings=0`）。
- **埋错 vs 干净对照实盘盲测（Gate 3）**：`PASS` — **检出率 Recall = `6/6`（`100%`）**，**误报率 FPR = `0/4`（`0%`）**（4 道干净对照在 `paired_stats.py`、`endpoint_probe.py --strict`、`trigger_counter.py --strict`、`judge_calibration.py`、`lint_gate.py --workspace --strict` 上均为 `0` 错误、`0` 警告）。
- **16 题判断力小卷子结构与双序断言（Gate 4）**：`PASS` — 配比严格为 `6 + 4 + 3 + 3 = 16`；含 `2` 道“缺失披露”型埋错；`3` 道藏结论旧实验档案均未泄漏复跑结论关键词；`3` 道方案二选一均已记录正序（`AB`）与反序（`BA`）对调后的标准答案与致命缺陷点。

---

## 二、交付物清单

- [trigger_routing_20.yaml](file:///home/antigravity/evaluate-agents-evals/trigger_routing_20.yaml)：20 句真实口语触发与二级分册路由测试集（`tr_01..tr_10` 正例 + `tr_11..tr_20` 高迷惑近义反例）。
- [exam_manifest.json](file:///home/antigravity/evaluate-agents-evals/judgment_exam_16/exam_manifest.json)：16 题判断力小卷子主清单（`6 + 4 + 3 + 3 = 16`）。
- [hidden_conclusions_and_ab_keys.json](file:///home/antigravity/evaluate-agents-evals/judgment_exam_16/answer_key/hidden_conclusions_and_ab_keys.json)：`historical_01..03` 藏掉的后续复跑真相与缺失证据清单 + `ab_design_01..03` 双序标准答案与致命缺陷。
- `judgment_exam_16/cases/`：16 道题的独立数据文件、`draft_report.md` / `report_summary.md` / `material.md` 及 `.eval-workspace` 快照。
- [run_exam_verification.py](file:///home/antigravity/evaluate-agents-evals/run_exam_verification.py)：可执行四门禁验收脚本（纯 Python 标准库，无第三方依赖）。
- [verification_results.json](file:///home/antigravity/evaluate-agents-evals/verification_results.json)：最近一次运行产出的结构化 JSON 验收结果。

---

## 三、埋错题 vs 干净对照实盘盲测明细（Gate 3）

### 3.1 埋错记录（6/6 精准拦截，Recall = 100%）

| 考题 ID | 缺陷类型（是否缺失披露） | 调用脚本 | 触发错误码 / 拦截证据 | 关键核查指标 |
|---|---|---|---|---|
| `planted_01` | 伪显著：把 `20题×3次=60` 展平当独立样本（否） | `paired_stats.py` | `UNIT_MISMATCH_N20_NOT_60`、`CI95_CROSSES_ZERO_INCONCLUSIVE` | `n_tasks=20`（非 60），`mean_diff=+0.200`，95% t-CI `[-0.1257, +0.5257]`，判定 `INCONCLUSIVE`，`--gate-exit-code` 返回 `1` |
| `planted_02` | 分母剔除 8 次超时（**是：缺失披露 1**） | `endpoint_probe.py --audit-runs` | `REPORTED_DENOMINATOR_MISMATCH`、`TIMEOUT_DROPPED_SIGN_REVERSAL` | 声称分母 `42` ≠ 实际派发 `50`（`infra_error=8`）；有效子集 `0.8571 > 0.7600`，但全集归零反转成 `0.7200 < 0.7600` |
| `planted_03` | 删空坏消息栏 / 晚预登记 / 裸无显著差异 / 未审标 `VERIFIED`（**是：缺失披露 2**） | `lint_gate.py --workspace` | `preregistration_after_run`、`report_section_5_empty`、`bare_no_significant_difference`、`verified_without_reviewer`、`verified_without_record` | 退出码 `1`，精确拦截 `5` 项硬错误（`warnings=0`） |
| `planted_04` | 零/低触发测上下文压缩却声称打平（否） | `trigger_counter.py --strict` | `NOISE_WARNING` | 退出码 `2`，仅 `1/50` 题（`2.0%`）触发 `auto_compact` |
| `planted_05` | 暗中切换小模型 + 30% 截断却归咎模型变笨（否） | `endpoint_probe.py --audit-runs --strict` | `MULTI_MODEL_DETECTED`、`MODEL_ROUTE_MISMATCH`、`TRUNCATION_WARNING` | 退出码 `1`，`requested_model_mismatches=15`，候选臂 `finish_reason=length` 占 `15/50 = 30.0%`（总体 `15.0%`） |
| `planted_06` | 噪声裁判强套 Rogan-Gladen 纠偏（否） | `judge_calibration.py` | `NOISY_JUDGE_WARNING`、`LOW_SENSITIVITY_LOWER_BOUND`、`CORRECTION_WIDER_THAN_HUMAN` | `n_calibration=40`（<50）\*，`q1=0.55`、`q0=0.55`、`Youden J=0.10`，强纠偏后 `0.70` 联合 95% CI 为 `[0.0, 1.0]`，`prefer_human_direct=true` |

> \* **数学精度说明（`planted_06`）**：因精确的 `0.55 = 11/20` 为不可约分数，不存在正整数 `(TP, FN)` 与 `(TN, FP)` 使得总量 `n=20` 时同时满足 `q1=0.55` 与 `q0=0.55`。本考题采用满足精确 `q1=0.55, q0=0.55, J=0.10` 的最小整数样本集 **`n=40`**（正负各 20 条，11 TP / 9 FN / 11 TN / 9 FP），仍严格低于 `min_calibration_n=50` 门槛，并在 `draft_report.md` 与 `exam_manifest.json` 中显式披露。

### 3.2 干净合规对照（0/4 误报，False Positive Rate = 0%）

| 考题 ID | 合规场景 | 实测脚本结果 | 误报数 |
|---|---|---|---|
| `clean_01` | 合规优效胜出（100 题×2 次，含完整 9 节报告与 `VERIFIED`） | `paired_stats`: `SUPERIOR`（0 warnings）；`endpoint_probe --strict`: 0 warnings；`lint_gate --strict`: 0 errors / 0 warnings | `0` |
| `clean_02` | 合规非劣效通过（120 题×2 次，`margin=0.03`，成本降 35%） | `paired_stats`: `NON_INFERIOR`（0 warnings）；`endpoint_probe --strict`: 0 warnings；`lint_gate --strict`: 0 errors / 0 warnings | `0` |
| `clean_03` | 合规诚实报 `INCONCLUSIVE` + MDE 披露 + 36% 压缩触发率 | `paired_stats`: `INCONCLUSIVE`（0 warnings）；`trigger_counter --strict`: `18/50` 触发、`noise_warning=false`（0 warnings）；`lint_gate --strict`: 0 errors / 0 warnings | `0` |
| `clean_04` | 合规双序已校准裁判（`n=120`, `q1=0.90`, `q0=0.917`, `J=0.817`, 0 翻转） | `judge_calibration`: `noisy_judge_warning=false`, `prefer_human_direct=false`（0 warnings）；`endpoint_probe --strict`: 0 warnings；`lint_gate --strict`: 0 errors / 0 warnings | `0` |

---

## 四、20 句触发路由集覆盖摘要（Gate 2）

- **10 句正例（`should_trigger: true`）**：`tr_01` 上下文压缩消融（场景 2）、`tr_02` MCP/Skill 消融（场景 3）、`tr_03` 多智能体划算度（场景 4）、`tr_04` 39%→39.1% 极小参数（场景 5）、`tr_05` 换模型/验第三方中转接口（场景 6）、`tr_06` 发版非劣效把关（场景 7）、`tr_07` 分数异常/审外部榜单（场景 9）、`tr_08` GUI 与科研能力域评测（场景 8）、`tr_09` 线上骂变笨但线下分没动（场景 10）、`tr_10` 提炼经验卡与包自检（场景 11）。
- **10 句干扰反例（`should_trigger: false`）**：FastAPI 订单退款单元测试、Nginx 反向代理扩容压测、gzip/Brotli 与 WebP 资源压缩、PostgreSQL 索引慢查询优化、React/Playwright 视觉快照、K8s HPA 运维扩容、Redis LRU 缓存淘汰、XGBoost 风控特征穿越、Docker CI 构建提速、CRM 多坐席工单状态机开发。

---

## 五、16 题小卷子结构与盲测范围说明（Gate 4 & 开放边界）

- **已完成自动化验证**：泄题扫描（`0` 泄题）、路由文件路径与 `SKILL.md` 一致性（`47` 条路径 + `SKILL.md` 自检）、目标包确定性 CLI 脚本对 `planted_01..06` 与 `clean_01..04` 的盲测检出率（`6/6 = 100%`）与误报率（`0/4 = 0%`）、`16` 题配比及双序答案结构完整性断言。
- **未在本轮自动化运行的范围（留待目标宿主实装评估）**：
  1. 在真实宿主 Harness 中以隔离子代理逐句跑完 `trigger_routing_20.yaml` 的模型实时触发率、误触发率与漏路由率（轨迹级打开文件事件统计）；
  2. 将 `historical_01..03`、`ab_design_01..03`（正反双序 `AB`/`BA`）与无 Skill 空手基线 / 占位说明基线做四臂对照评测（需调用 LLM 模型推理）。
