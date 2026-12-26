#!/usr/bin/env python3
"""Initialize a standard .eval-workspace directory and 6 persistent state files.

Pure Python 3.12 standard library, zero third-party dependencies.
Prefers rendering templates from ../templates/*.tmpl when present, and falls
back to complete built-in templates otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STANDARD_DIRS = ("runs", "traces", "analysis", "candidates")

BUILTIN_TEMPLATES: dict[str, str] = {
    "STATUS.md": """# 实验状态追踪（STATUS）

- experiment_id: {{experiment_id}}
- created_at: {{created_at}}
- workspace_dir: {{workspace_dir}}
- phase: PLANNING
- run_status: PENDING
- verification_status: UNVERIFIED
- reviewer_id: ""
- verification_record: ""

> 状态枚举说明：`phase` ∈ `{PLANNING, PREFLIGHT, RUNNING, ANALYZING, REVIEW, CLOSED, ABORTED}`；
> `run_status` ∈ `{PENDING, DONE}`（跑完了）；
> `verification_status` ∈ `{UNVERIFIED, VERIFIED}`（验收过了）。
> 严禁把 `run_status: DONE` 当作 `verification_status: VERIFIED`；标记 `VERIFIED` 前必须填写非空 `reviewer_id` 并落盘独立验收记录。

## 当前进度检查表

- [ ] 实验卡已预登记（提交时间早于首条运行日志）
- [ ] 接口探针与考场隔离预检通过
- [ ] 最小功效/样本量与目标部件触发率已核查
- [ ] 正式运行完成并完成分母对账（`dispatched == valid + infra_error + unparseable`）
- [ ] 判分核验与模型裁判校准完成
- [ ] 9 节防报喜报告已完成并通过 `lint_gate.py --workspace`
- [ ] 独立只读验收通过并写入 `reviewer_id` 与验收记录路径

## 停止与预算硬上限

- 预算上限：<!-- TODO: 待填写 -->
- 墙钟时长上限：<!-- TODO: 待填写 -->
- 连续无进展/无效运行熔断线：<!-- TODO: 待填写 -->
""",
    "EXPERIMENT_CARD.md": """# 实验预登记卡（EXPERIMENT_CARD）

- experiment_id: {{experiment_id}}
- preregistered_at: <!-- TODO: 填写 ISO8601 时间戳，且必须早于首条运行日志 -->
- status: DRAFT
- owner: <!-- TODO: 待填写 -->

## 1. 决策问题与假设

- 本次实验要拍板的决定：<!-- TODO: 待填写（日常快筛 / 正式结论） -->
- 检验模式：`superiority | non-inferiority`（<!-- TODO: 待填写 -->）
- 预设假设与预期机制：<!-- TODO: 待填写 -->

## 2. 题集与版本锁定

- benchmark_name / taskset_version: <!-- TODO: 待填写 -->
- dataset_checksum / git_commit: <!-- TODO: 待填写 -->
- image_digest（禁 `:latest`）: <!-- TODO: 待填写 -->
- 留出集（Holdout）使用次数：<!-- TODO: 待填写 -->

## 3. 对照臂与改动 Diff

- baseline_arm: <!-- TODO: 待填写 -->
- candidate_arm: <!-- TODO: 待填写 -->
- placebo_or_noise_arm（如 A/A 或分叉安慰剂）: <!-- TODO: 待填写 -->
- 单一改动变量 Diff（若改 >1 项须显式标注“整包比较”）: <!-- TODO: 待填写 -->
- 候选尝试总数 M（用于多重比较校正防赢家诅咒）: <!-- TODO: 待填写 -->

## 4. 服务身份证与运行配额

- requested_model / effort / harness_version: <!-- TODO: 待填写 -->
- endpoint / network_policy（断网/白名单）: <!-- TODO: 待填写 -->
- repeats_per_task (K) & task_count (N): <!-- TODO: 待填写 -->
- timeout_sec / step_cap / concurrency: <!-- TODO: 待填写 -->
- 无效运行/超时/环境错误归类口径: <!-- TODO: 待填写 -->

## 5. 指标、界值与统计方法

- 唯一主指标（及聚合单位 `task_id` / `repo_id`）: <!-- TODO: 待填写 -->
- 一票否决安全门槛: <!-- TODO: 待填写 -->
- 最小有意义差值（MDE / margin）: <!-- TODO: 待填写 -->
- 预设子组（`subgroup`）: <!-- TODO: 待填写 -->
- 护栏指标（`pass^k` / `cost_per_solved_task`）: <!-- TODO: 待填写 -->
- 分析脚本版本或 commit hash: <!-- TODO: 待填写 -->

## 6. 事后偏离声明（开跑后任何变动必填）

- <!-- TODO: 无偏离须写明“无偏离（核对时间）” -->
""",
    "DECISION_CARDS.md": """# 关键决定卡（DECISION_CARDS）

> 每当遇到口径变更、剔除坏题、提前停机、换判分器、跳过门禁或选型拍板时，追加一张决定卡并同步记录到 `DECISIONS_LOG.jsonl`。

## D-001（示例模板 — 请替换或追加）

- timestamp: {{created_at}}
- experiment_id: {{experiment_id}}
- status: PENDING
- trigger: <!-- TODO: 触发原因 -->
- options: <!-- TODO: 备选方案 A / B / C -->
- evidence_refs: <!-- TODO: 运行 ID / 文件路径 / 行号 -->
- reversible: <!-- TODO: yes | no -->
- decision: <!-- TODO: 最终决定及放弃原因 -->
- owner: <!-- TODO: 决策人/审批人 -->
""",
    "HANDOFF.md": """# 交接备忘（HANDOFF）

- experiment_id: {{experiment_id}}
- updated_at: {{created_at}}
- current_phase: PLANNING

## 已核实的事实（附证据路径与行号）

- [INIT] 工作区目录结构与 6 份状态文件已由 `init_workspace.py` 初始化（`{{workspace_dir}}/STATUS.md#L1-L10`）。

## 仅推测/尚未核实的说法

- <!-- TODO: 记录所有尚未用工具输出/原始日志核实的猜测、口头结论或待确认假设；切勿混入“已核实的事实” -->

## 下一步可执行动作

1. 填写 `EXPERIMENT_CARD.md` 并核对样本量（`mde_power.py`）与部件触发率（`trigger_counter.py`）。
2. 执行预检与接口探针（`endpoint_probe.py`），通过后方可派发正式运行。

## 风险与阻塞项

- 尚无已核实运行数据；不得输出任何性能结论。
""",
    "REPORT.md": """# 评测报告（REPORT）

- experiment_id: {{experiment_id}}
- generated_at: {{created_at}}
- verdict: PENDING

## 1. 一句话结论与决定

<!-- TODO: 待填写。必须给出界值、95% 置信区间及三/四态结论（SUPERIOR / NON_INFERIOR / INFERIOR / INCONCLUSIVE），禁止裸写“没有显著差异”。 -->

## 2. 实验条件与服务身份证

<!-- TODO: 待填写。记录题集版本/校验和、镜像 digest、harness 版本、requested_model vs actual_model 分布、stop_reason、时段穿插度检查结果。 -->

## 3. 判分核验与作弊排查

<!-- TODO: 待填写。记录审题对照（nop/oracle）、模型裁判敏感度/特异度/Rogan-Gladen 校正（如使用）、阳性金丝雀检测与封路检查结果。 -->

## 4. 主结果表（附涨跌题数、去极值 3 题与预设分组）

<!-- TODO: 待填写。证据单位必须为 task_id / repo_id；附变好/变坏/打平题数、去掉影响最大 3 题后的剩余差值、预设 subgroup 结果。 -->

## 5. 坏消息与退化明细

<!-- TODO: 待填写。严禁留空：列出所有变坏题 ID、典型失败轨迹首处未挽回错误、安全门槛事件及环境故障明细。 -->

## 6. 替人做的决定与口径变更

<!-- TODO: 待填写。严禁留空：列出所有偏离初始计划的改动（删题、改超时、重判、换模型快照、重试策略）及对应决定卡 ID。 -->

## 7. 花费、耗时与稳定性

<!-- TODO: 待填写。报告含失败成本分摊的每做成一件事总花费（cost_per_solved_task）、同题成功花费比、P50/P90 耗时、无偏 pass@k 与 pass^k。 -->

## 8. 仅推测/尚未核实的说法与没测到的范围

<!-- TODO: 待填写。严禁留空：显式列出未验证假设、业内未定论边界、没测到的能力域与样本局限。 -->

## 9. 可复现证据索引与下一步动作

<!-- TODO: 待填写。附上确定性脚本输出文件路径、原始轨迹目录、git commit hash 与建议下一步。 -->
""",
}

TEMPLATE_CANDIDATES: dict[str, tuple[str, ...]] = {
    "STATUS.md": ("STATUS.md.tmpl",),
    "EXPERIMENT_CARD.md": ("EXPERIMENT_CARD.md.tmpl",),
    "DECISION_CARDS.md": ("DECISION_CARDS.md.tmpl",),
    "HANDOFF.md": ("HANDOFF.md.tmpl",),
    "REPORT.md": ("REPORT_TEMPLATE.md.tmpl", "REPORT.md.tmpl"),
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _default_experiment_id() -> str:
    return "exp-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _render_template(text: str, context: dict[str, str]) -> str:
    rendered = text
    for key, val in context.items():
        rendered = rendered.replace("{{" + key + "}}", val)
        rendered = rendered.replace("{{ " + key + " }}", val)
    return rendered


def _find_external_template(templates_dir: Path | None, filename: str) -> Path | None:
    if templates_dir is None or not templates_dir.is_dir():
        return None
    for cand in TEMPLATE_CANDIDATES.get(filename, (filename + ".tmpl",)):
        p = templates_dir / cand
        if p.is_file():
            return p
    return None


def init_workspace(
    workspace_dir: str | Path,
    experiment_id: str | None = None,
    templates_dir: str | Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Create standard workspace directories and 6 persistent state files."""
    ws = Path(workspace_dir).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)

    exp_id = experiment_id or _default_experiment_id()
    created_at = _now_iso()
    if templates_dir is None:
        default_tpl = Path(__file__).resolve().parent.parent / "templates"
        tpl_path: Path | None = default_tpl if default_tpl.is_dir() else None
    else:
        tpl_path = Path(templates_dir).expanduser().resolve()

    context = {
        "experiment_id": exp_id,
        "EXPERIMENT_ID": exp_id,
        "created_at": created_at,
        "CREATED_AT": created_at,
        "timestamp": created_at,
        "workspace_dir": str(ws),
        "WORKSPACE_DIR": str(ws),
    }

    created_dirs: list[str] = []
    for sub in STANDARD_DIRS:
        d = ws / sub
        if not d.exists():
            d.mkdir(parents=True, exist_ok=True)
            created_dirs.append(sub)

    created_files: list[str] = []
    skipped_files: list[str] = []
    template_sources: dict[str, str] = {}

    for filename, builtin_text in BUILTIN_TEMPLATES.items():
        target = ws / filename
        ext_tpl = _find_external_template(tpl_path, filename)
        if ext_tpl is not None:
            raw_text = ext_tpl.read_text(encoding="utf-8")
            source = str(ext_tpl)
        else:
            raw_text = builtin_text
            source = "builtin"
        template_sources[filename] = source

        if target.exists() and not force:
            skipped_files.append(filename)
            continue
        target.write_text(_render_template(raw_text, context), encoding="utf-8")
        created_files.append(filename)

    # 6th file: DECISIONS_LOG.jsonl
    decisions_log = ws / "DECISIONS_LOG.jsonl"
    ext_log_tpl = _find_external_template(tpl_path, "DECISIONS_LOG.jsonl")
    if decisions_log.exists() and not force:
        skipped_files.append("DECISIONS_LOG.jsonl")
        template_sources["DECISIONS_LOG.jsonl"] = "existing"
    else:
        if ext_log_tpl is not None:
            content = _render_template(ext_log_tpl.read_text(encoding="utf-8"), context)
            template_sources["DECISIONS_LOG.jsonl"] = str(ext_log_tpl)
        else:
            init_event = {
                "timestamp": created_at,
                "experiment_id": exp_id,
                "event": "workspace_init",
                "decision_id": "D-000",
                "actor": "init_workspace.py",
                "summary": "Initialized .eval-workspace with 4 directories and 6 state files.",
            }
            content = json.dumps(init_event, ensure_ascii=False) + "\n"
            template_sources["DECISIONS_LOG.jsonl"] = "builtin"
        decisions_log.write_text(content, encoding="utf-8")
        created_files.append("DECISIONS_LOG.jsonl")

    return {
        "ok": True,
        "workspace_dir": str(ws),
        "experiment_id": exp_id,
        "created_at": created_at,
        "standard_dirs": list(STANDARD_DIRS),
        "created_dirs": created_dirs,
        "created_files": created_files,
        "skipped_files": skipped_files,
        "template_sources": template_sources,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Initialize a standard Agent evaluation workspace (.eval-workspace)."
    )
    parser.add_argument(
        "--dir",
        default=".eval-workspace",
        help="Target workspace directory path (default: .eval-workspace).",
    )
    parser.add_argument(
        "--experiment-id",
        default=None,
        help="Optional experiment ID; auto-generated UTC timestamp ID if omitted.",
    )
    parser.add_argument(
        "--templates-dir",
        default=None,
        help="Optional template directory overriding ../templates.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing state files instead of skipping them.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    result = init_workspace(
        workspace_dir=args.dir,
        experiment_id=args.experiment_id,
        templates_dir=args.templates_dir,
        force=args.force,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Workspace initialized: {result['workspace_dir']}")
        print(f"Experiment ID: {result['experiment_id']}")
        print(f"Directories ensured: {', '.join(result['standard_dirs'])}")
        print(f"Files created ({len(result['created_files'])}): {', '.join(result['created_files']) or 'none'}")
        if result["skipped_files"]:
            print(f"Files skipped ({len(result['skipped_files'])}): {', '.join(result['skipped_files'])}")
        used_ext = [k for k, v in result["template_sources"].items() if v not in ("builtin", "existing")]
        if used_ext:
            print(f"External templates used for: {', '.join(used_ext)}")
        else:
            print("Templates used: built-in fallback")
    return 0


if __name__ == "__main__":
    sys.exit(main())
