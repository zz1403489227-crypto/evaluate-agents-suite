# `evaluate-agents-suite` — 专业 Agent 评测工程包

面向评测工程师与 Agent 研发团队的跨 Harness 评测方法论、专题经验包与确定性统计/审计关口套件。整体架构借鉴 Cursor `pstack` (`poteto-mode`) 的**“单一极简总纲路由 + 阶段流程分册 + 专题规则卡 + 平台动词适配层 + 确定性计算程序”**，避免平级多 Skill 导致的隐式路由失效与上下文撑爆。

## 核心设计原则

1. **单一入口、单层按需加载**：常驻入口 [`skills/evaluate-agents/SKILL.md`](./skills/evaluate-agents/SKILL.md) 严格控制在 `< 8,000` 字节以内（兼容 Codex CLI、Claude Code、Antigravity、DeepSeek Harness `dsh`、OpenCode、Pi 最紧加载与压缩上限），按 11 类评测场景精准路由至同目录分册。
2. **重头在“结果可不可信”，不在“怎么跑命令”**：覆盖审题七对照（`oracle`/`nop`/捷径）、模型服务接口劣化探针、最小可检出差距（MDE）、分叉重跑与安慰剂自愈率扣减、模型裁判敏感度/特异度与 Rogan-Gladen 校准、反作弊封路与过关式结论。
3. **数字一律由确定性 Python 标准库脚本产生**：所有统计区间（严格以“题/仓库”为证据单位）、`pass@k` / `pass^k`、单次成功总花费（含失败成本分摊）、部件触发率与预登记/报告核账均由 [`skills/evaluate-agents/scripts/`](./skills/evaluate-agents/scripts/) 零外部依赖脚本计算。
4. **人机协作停点与盲审双状态隔离**：通过“先问人的第一反应、横线后再给倾向”的决定卡防止 Agent 倾向带偏判断；将实验状态严格拆分为 `DONE（跑完了）` 与 `VERIFIED（独立只读核对通过）`。

## 目录结构速览

- `plugin.json` & `.claude-plugin/plugin.json`：跨 Harness 标准插件清单与 Claude Code 兼容清单
- `skills/evaluate-agents/`
  - `SKILL.md`：`< 8 KB` 总纲路由入口
  - `references/`：93 条原则单一出处总表、术语口径表、看分数十问与九大矛盾速查、子代理执行契约（`subagent-worker.md`）与盲审契约（`independent-verifier.md`）
  - `playbooks/`：`01` 至 `07` 七本阶段流程手册（定问题 → 定指标 → 选题审题 → 实验设计 → 预检运行 → 核判分与归因 → 下结论与线上闭环）
  - `packs/`：六大专题经验包（上下文压缩、记忆/Skill/MCP、多智能体、提示词/循环/极小参数、换模型与接口探针、16 类横切能力域），严格区分“已定规则卡”与“业内未定论边界”
  - `registries/`：2026Q4 现有 Benchmark 家谱与退役清单、开源评测工具栈选型表（带核对日期与半衰期提示）
  - `adapters/`：运行平台七动词标准契约、六大宿主 Harness 五维映射表、Harbor/Inspect 与 Langfuse/Phoenix/ATIF 2.0 适配卡
  - `governance/`：经验卡准入双门槛、升级梯子、退休规矩与历史改名转向牌
  - `templates/`：初始化到具体评测项目 `.eval-workspace/` 的 6 份持久化状态文件模板
  - `scripts/`：7 个纯 Python 3.12 标准库确定性工具（`init_workspace.py`、`mde_power.py`、`trigger_counter.py`、`endpoint_probe.py`、`paired_stats.py`、`judge_calibration.py`、`lint_gate.py`）

## 安装与自检

- **作为项目级或全局 Skill 安装**（Antigravity / Codex / Claude Code / OpenCode）：将 `skills/evaluate-agents` 复制或软链接至 `.agents/skills/evaluate-agents`（或 `~/.gemini/config/skills/evaluate-agents`、`~/.claude/skills/evaluate-agents`）。
- **作为 Plugin 整包安装**：直接指向本仓库根目录（已同时内置 `plugin.json` 与 `.claude-plugin/plugin.json`）。
- **运行包完整性硬关口自检**：
  ```bash
  python3 skills/evaluate-agents/scripts/lint_gate.py --self-check
  ```
