---
name: evaluate-agents
description: >-
  面向评测工程师的专业 Agent 评测工程总纲（借鉴 pstack 极简路由架构）。用于设计、执行、审查或复盘 Agent / Harness / 模型切换 / 部件消融（上下文压缩、记忆、子代理、MCP、Skill、提示词、推理强度）评测，排查异常分数与线上脱节，校准裁判或从坏例造回归题。
---

# `evaluate-agents` — Agent 评测工程总纲

评测交付的不是分数，而是**做决定的可靠依据**：证明尺子是准的，证明差别不是运气，证明原因是你以为的那个。
本入口只负责**守底线、分情形路由、调确定性脚本与派隔离子代理**。开工前请先说明你按路由表加载了哪几份分册。

---

## 一、七条绝对底线（防压缩置顶，任何时候不可跳过）

1. **先写决定，再写评测**：开工前问清“结果拿去决定什么？甲、乙、判不了分别做什么动作？”若结果如何动作都一样，建议不测。
2. **关键选择“先问人，再给倾向”，预登记早于开跑**：会改变结论的选择（指标口径、超时归属、非劣效界值、重跑规则、预算上限），用 `[DECISION_CARDS.md.tmpl](./templates/DECISION_CARDS.md.tmpl)` 先问人的第一反应，横线后再给倾向与默认动作；开跑前锁定 `[EXPERIMENT_CARD.md.tmpl](./templates/EXPERIMENT_CARD.md.tmpl)`。
3. **数字全归确定性脚本算，严禁心算**：MDE、触发率、题级配对区间、单次成功总花费（含失败成本）、`pass@k` / `pass^k`、裁判敏感度/特异度，一律调 `./scripts/` 产出。
4. **考场与接口未验不跑考生**：正式开跑前必验标准答案（`oracle` = 满分）、空跑（`nop` = 零分）与接口探针（`./scripts/endpoint_probe.py`）；公开题默认断网并清理 Git 未来历史。
5. **看结果四步铁序不可反**：① 核判分与校准裁判（通过的也抽查）→ ② 查作弊失真 → ③ 读轨迹找“首处未挽回错误”（报失败与成功双比例）→ ④ 分叉重跑（带重放证书与安慰剂对照）证因果。未走完前两步禁谈强弱。
6. **没测出差别 ≠ 一样好；证据单位是题 ≠ 运行次数**：20 题各跑 3 次样本量是 20 不是 60。结论必带配对区间与 MDE，保留“判不了”档；按序过关（门槛事故 → 主指标 → 单次成功花费 → 护栏/稳定），禁用加权综合分。
7. **“跑完 (`DONE`)” ≠ “验收过 (`VERIFIED`)”**：执行汇报视为待核草稿，须经 `./scripts/lint_gate.py` 与独立只读核对者复核。中途若人要求改指标、删题或加跑凑显著，提示另开探索版，原预登记结果照报。

---

## 二、十一类评测场景分流表（按需只读命中分册）

| 你要解决的问题 | 必读阶段手册（`./playbooks/`） | 必读专题包 / 清单 / 适配卡 | 必调脚本（`./scripts/`） |
|---|---|---|---|
| **1. Harness 大版本整体对比** | `[01](./playbooks/01-frame-decision.md)` → `[04](./playbooks/04-experiment-design.md)` → `[05](./playbooks/05-preflight-and-run.md)` → `[07](./playbooks/07-conclude-and-online.md)` | `[benchmarks](./registries/benchmarks-2026Q4.yaml)`、`[runner-contract](./adapters/runner-contract.md)` | `mde_power.py`、`paired_stats.py`、`lint_gate.py` |
| **2. 单部件消融：上下文压缩** | `[04](./playbooks/04-experiment-design.md)` → `[06](./playbooks/06-verify-and-diagnose.md)` | `[components-compaction](./packs/components-compaction.md)` | `trigger_counter.py`、`paired_stats.py` |
| **3. 单部件消融：记忆 / Skill / MCP** | `[02](./playbooks/02-metrics-and-rubrics.md)` → `[04](./playbooks/04-experiment-design.md)` | `[components-memory-skills](./packs/components-memory-skills.md)` | `trigger_counter.py`、`paired_stats.py` |
| **4. 测多智能体 / 子代理值不值** | `[02](./playbooks/02-metrics-and-rubrics.md)` → `[04](./playbooks/04-experiment-design.md)` | `[components-multiagent](./packs/components-multiagent.md)` | `paired_stats.py`（同预算对照） |
| **5. 提示词 / 编辑格式 / 推理强度 / 极小参数** | `[01](./playbooks/01-frame-decision.md)` → `[04](./playbooks/04-experiment-design.md)` | `[components-prompt-loop](./packs/components-prompt-loop.md)` | `trigger_counter.py`、`mde_power.py` |
| **6. 固定 Harness 换模型 / 换接口 / 自部署** | `[03](./playbooks/03-select-audit-tasks.md)` → `[05](./playbooks/05-preflight-and-run.md)` | `[model-and-endpoint-swap](./packs/model-and-endpoint-swap.md)` | `endpoint_probe.py`、`paired_stats.py` |
| **7. 发版回归把关（非劣效检验）** | `[01](./playbooks/01-frame-decision.md)` → `[04](./playbooks/04-experiment-design.md)` → `[07](./playbooks/07-conclude-and-online.md)` | `[adapter-harbor-inspect](./adapters/adapter-harbor-inspect.md)` | `mde_power.py`、`paired_stats.py` |
| **8. 测特定能力域（GUI/科研/生化/网安/中文）** | `[02](./playbooks/02-metrics-and-rubrics.md)` → `[03](./playbooks/03-select-audit-tasks.md)` | `[capability-domains](./packs/capability-domains.md)`、`[benchmarks](./registries/benchmarks-2026Q4.yaml)` | `judge_calibration.py` |
| **9. 查失败根因 / 异常分 / 审外部榜单** | `[06](./playbooks/06-verify-and-diagnose.md)` | `[ten-questions-audit](./references/ten-questions-audit.md)` | `endpoint_probe.py`、`judge_calibration.py` |
| **10. 线上体感变差分数没动 / 线上线下闭环** | `[02](./playbooks/02-metrics-and-rubrics.md)` → `[07](./playbooks/07-conclude-and-online.md)` | `[adapter-observability](./adapters/adapter-observability.md)` | `init_workspace.py`、`paired_stats.py` |
| **11. 提炼经验卡 / 养题单 / 维护本包** | — | `[experience-lifecycle](./governance/experience-lifecycle.md)`、`[host-harnesses](./adapters/host-harnesses.md)` | `lint_gate.py --self-check` |

---

## 三、项目工作区持久化与全局索引

正式评测前先执行 `python3 <本Skill路径>/scripts/init_workspace.py --dir <项目路径>/.eval-workspace`，生成六份持久化文件（模板在 `./templates/`）：
- `STATUS.md`（一页现状，区分 `DONE` 与 `VERIFIED`）、`DECISION_CARDS.md` & `DECISIONS_LOG.jsonl`（决定卡与只增不改流水）、`EXPERIMENT_CARD.md`（预登记卡）、`REPORT.md`（9 节防报喜报告）、`HANDOFF.md`（拆开“已核实附证据”与“仅推测未核实”）。
- 93 条原则单一出处总表见 `[principles-index.md](./references/principles-index.md)`；术语见 `[glossary.md](./references/glossary.md)`；工具选型见 `[toolstack-2026Q4.yaml](./registries/toolstack-2026Q4.yaml)`。原始运行记录一律留在 `.eval-workspace/`，禁入本包。

---

## 四、子智能体派活与盲审隔离（`pstack` + `ARIS`）

子代理看不到主会话已读的 `SKILL.md`：
1. **派执行或批量筛轨迹子代理**（仅限可切分的跑题或筛轨迹）：提示词**首行**必写 `[subagent-worker.md](./references/subagent-worker.md)` 的绝对路径。
2. **派独立只读验收子代理**：提示词**首行**必写 `[independent-verifier.md](./references/independent-verifier.md)` 的绝对路径；只给任务原文、`EXPERIMENT_CARD.md` 与产物路径，**严禁传执行方解释或耗时暗示**。
