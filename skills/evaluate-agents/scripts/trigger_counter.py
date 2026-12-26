#!/usr/bin/env python3
"""Scan Agent trajectories (JSON / JSONL / ATIF / log) for component trigger rates.

Reports total runs, total triggers, unique touched tasks, task_touch_rate,
per-task trigger distribution, fork-replay candidates, and emits a prominent
NOISE_WARNING when touched tasks < 10 or task_touch_rate < 0.10.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

COMPONENT_PATTERNS: dict[str, str] = {
    "compaction": (
        r"(?:auto_?compact|compaction|compact_history|context_summary|summarize_context|"
        r"compress_context|summarize_history|context_compacted|compact_start|compact_end|"
        r"上下文压缩|自动压缩)"
    ),
    "skill": (
        r"(?:load_skill|lookup_skill|get_skill|use_skill|invoke_skill|read_skill|"
        r"skill_loaded|skill_invoked|SKILL\.md|\"skill_name\"|技能加载)"
    ),
    "mcp": (
        r"(?:mcp__[a-zA-Z0-9_\-]+|mcp_tool|call_mcp|list_mcp|use_mcp|mcp_server|"
        r"\"server_name\"|\"mcp\"|Model Context Protocol)"
    ),
    "subagent": (
        r"(?:subagent|spawn_agent|delegate_task|dispatch_agent|child_agent|"
        r"browser_subagent|invoke_subagent|task_tool|send_message|\"agent_id\"|子代理)"
    ),
    "memory": (
        r"(?:save_memory|recall_memory|search_memory|read_memory|update_memory|"
        r"long_term_memory|MEMORY\.md|memory_hit|memory_write|memory_read|长期记忆)"
    ),
}


def _extract_step_text(step: Any) -> str:
    if isinstance(step, str):
        return step
    if isinstance(step, dict):
        # Prioritize structured fields so we catch tool calls, event types, names, and content.
        parts: list[str] = []
        for k in (
            "type",
            "event",
            "event_type",
            "role",
            "source",
            "name",
            "tool_name",
            "action",
            "message",
            "content",
            "text",
            "tool_calls",
            "observation",
            "extra",
            "metadata",
            "component",
            "skill_name",
        ):
            if k in step and step[k] is not None:
                v = step[k]
                parts.append(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
        if not parts:
            parts.append(json.dumps(step, ensure_ascii=False))
        return " ".join(parts)
    return json.dumps(step, ensure_ascii=False)


def _extract_context_len(step: Any, context_key: str) -> float | None:
    if not isinstance(step, dict):
        return None
    if context_key in step and isinstance(step[context_key], (int, float)):
        return float(step[context_key])
    for container in ("metrics", "usage", "extra", "metadata"):
        sub = step.get(container)
        if isinstance(sub, dict) and context_key in sub and isinstance(sub[context_key], (int, float)):
            return float(sub[context_key])
    return None


def _normalize_run_records(file_path: Path) -> list[dict[str, Any]]:
    """Parse a JSON, JSONL, ATIF, or text file into normalized run objects:
    [{"task_id": str, "trial_id": str, "arm": str|None, "steps": list, "source": str}, ...]
    """
    suffix = file_path.suffix.lower()
    raw = file_path.read_text(encoding="utf-8", errors="replace")
    stem = file_path.stem

    if suffix in (".jsonl", ".ndjson"):
        objs: list[dict[str, Any]] = []
        for line_no, line in enumerate(raw.splitlines(), start=1):
            s = line.strip()
            if not s:
                continue
            try:
                parsed = json.loads(s)
            except json.JSONDecodeError:
                objs.append({"task_id": stem, "trial_id": f"{stem}#L{line_no}", "_raw_line": s})
                continue
            if isinstance(parsed, dict):
                objs.append(parsed)
        if not objs:
            return []
        # Distinguish "1 line = 1 complete trial" vs "1 line = 1 step/event"
        has_nested = any(
            isinstance(o.get(k), list)
            for o in objs
            for k in ("steps", "trajectory", "messages", "events", "turns")
        )
        if has_nested:
            runs: list[dict[str, Any]] = []
            for idx, o in enumerate(objs):
                steps = (
                    o.get("steps")
                    or o.get("trajectory")
                    or o.get("messages")
                    or o.get("events")
                    or o.get("turns")
                    or []
                )
                runs.append(
                    {
                        "task_id": str(o.get("task_id") or o.get("problem_id") or stem),
                        "trial_id": str(o.get("trial_id") or o.get("run_id") or o.get("session_id") or f"{stem}_{idx}"),
                        "arm": str(o["arm"]) if o.get("arm") is not None else None,
                        "steps": steps,
                        "source": str(file_path),
                    }
                )
            return runs
        # Otherwise check if lines share (task_id, trial_id) step events
        looks_like_events = any(
            k in o for o in objs for k in ("step_index", "step", "event", "event_type", "tool_name", "role")
        )
        if looks_like_events:
            grouped: dict[tuple[str, str, str | None], list[Any]] = defaultdict(list)
            for idx, o in enumerate(objs):
                tid = str(o.get("task_id") or o.get("problem_id") or stem)
                trid = str(o.get("trial_id") or o.get("run_id") or o.get("session_id") or f"{tid}#0")
                arm = str(o["arm"]) if o.get("arm") is not None else None
                grouped[(tid, trid, arm)].append(o)
            return [
                {
                    "task_id": tid,
                    "trial_id": trid,
                    "arm": arm,
                    "steps": steps,
                    "source": str(file_path),
                }
                for (tid, trid, arm), steps in grouped.items()
            ]
        # Treat each JSON object as a single-step run
        return [
            {
                "task_id": str(o.get("task_id") or o.get("problem_id") or f"{stem}_{idx}"),
                "trial_id": str(o.get("trial_id") or o.get("run_id") or o.get("session_id") or f"{stem}_{idx}"),
                "arm": str(o["arm"]) if o.get("arm") is not None else None,
                "steps": [o],
                "source": str(file_path),
            }
            for idx, o in enumerate(objs)
        ]

    if suffix == ".json":
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return [{"task_id": stem, "trial_id": stem, "arm": None, "steps": raw.splitlines(), "source": str(file_path)}]

        if isinstance(data, dict):
            # ATIF / single trajectory object
            extra = data.get("extra") if isinstance(data.get("extra"), dict) else {}
            if "runs" in data and isinstance(data["runs"], list):
                out = []
                for idx, item in enumerate(data["runs"]):
                    if isinstance(item, dict):
                        steps = (
                            item.get("steps")
                            or item.get("trajectory")
                            or item.get("messages")
                            or item.get("events")
                            or [item]
                        )
                        out.append(
                            {
                                "task_id": str(item.get("task_id") or f"{stem}_{idx}"),
                                "trial_id": str(item.get("trial_id") or item.get("run_id") or f"{stem}_{idx}"),
                                "arm": str(item["arm"]) if item.get("arm") is not None else None,
                                "steps": steps,
                                "source": str(file_path),
                            }
                        )
                return out
            steps = (
                data.get("steps")
                or data.get("trajectory")
                or data.get("messages")
                or data.get("events")
                or data.get("turns")
            )
            if isinstance(steps, list):
                task_id = str(
                    data.get("task_id")
                    or extra.get("task_id")
                    or data.get("problem_id")
                    or stem.split("__")[0]
                )
                trial_id = str(
                    data.get("trial_id")
                    or data.get("run_id")
                    or data.get("session_id")
                    or extra.get("trial_id")
                    or stem
                )
                arm = data.get("arm") or extra.get("arm")
                return [
                    {
                        "task_id": task_id,
                        "trial_id": trial_id,
                        "arm": str(arm) if arm is not None else None,
                        "steps": steps,
                        "source": str(file_path),
                    }
                ]
            return [
                {
                    "task_id": str(data.get("task_id") or stem),
                    "trial_id": str(data.get("trial_id") or data.get("session_id") or stem),
                    "arm": str(data["arm"]) if data.get("arm") is not None else None,
                    "steps": [data],
                    "source": str(file_path),
                }
            ]

        if isinstance(data, list):
            if all(isinstance(x, dict) and any(k in x for k in ("steps", "trajectory", "messages", "events")) for x in data):
                return [
                    {
                        "task_id": str(x.get("task_id") or f"{stem}_{idx}"),
                        "trial_id": str(x.get("trial_id") or x.get("session_id") or f"{stem}_{idx}"),
                        "arm": str(x["arm"]) if x.get("arm") is not None else None,
                        "steps": x.get("steps") or x.get("trajectory") or x.get("messages") or x.get("events") or [],
                        "source": str(file_path),
                    }
                    for idx, x in enumerate(data)
                ]
            # List of steps in one trace
            return [{"task_id": stem, "trial_id": stem, "arm": None, "steps": data, "source": str(file_path)}]

    # Plain log / text fallback
    return [
        {
            "task_id": stem.split("__")[0],
            "trial_id": stem,
            "arm": None,
            "steps": raw.splitlines(),
            "source": str(file_path),
        }
    ]


def _collect_files(paths: list[str]) -> list[Path]:
    allowed = {".json", ".jsonl", ".ndjson", ".log", ".txt"}
    files: list[Path] = []
    for raw_p in paths:
        p = Path(raw_p).expanduser().resolve()
        if not p.exists():
            raise FileNotFoundError(f"Input path does not exist: {p}")
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in allowed:
                    files.append(child)
    return files


def scan_triggers(
    inputs: list[str],
    component: str | None = None,
    pattern: str | None = None,
    min_tasks: int = 10,
    min_touch_rate: float = 0.10,
    max_fork_candidates: int = 30,
    side_filter: str | None = None,
    old_threshold: float | None = None,
    new_threshold: float | None = None,
    context_key: str = "prompt_tokens",
) -> dict[str, Any]:
    """Scan trajectory files/dirs and compute component trigger statistics."""
    if not component and not pattern:
        raise ValueError("Specify --component or --pattern.")
    regex_parts: list[str] = []
    if component:
        if component not in COMPONENT_PATTERNS:
            raise ValueError(f"Unknown component '{component}'; choose from {sorted(COMPONENT_PATTERNS)}")
        regex_parts.append(f"(?:{COMPONENT_PATTERNS[component]})")
    if pattern:
        regex_parts.append(f"(?:{pattern})")
    compiled = re.compile("|".join(regex_parts), re.IGNORECASE)

    files = _collect_files(inputs)
    runs: list[dict[str, Any]] = []
    for f in files:
        runs.extend(_normalize_run_records(f))
    if side_filter is not None:
        runs = [r for r in runs if r.get("arm") == side_filter]

    total_runs = len(runs)
    triggered_runs = 0
    total_triggers = 0
    per_task: dict[str, dict[str, Any]] = {}
    fork_candidates: list[dict[str, Any]] = []
    narrow_gap_touched_runs = 0
    has_context_metrics = False

    lo_th = min(old_threshold, new_threshold) if (old_threshold is not None and new_threshold is not None) else None
    hi_th = max(old_threshold, new_threshold) if (old_threshold is not None and new_threshold is not None) else None

    for run in runs:
        tid = run["task_id"]
        trid = run["trial_id"]
        entry = per_task.setdefault(
            tid,
            {"runs": 0, "triggered_runs": 0, "trigger_count": 0, "zero_trigger": True},
        )
        entry["runs"] += 1

        run_hits = 0
        run_crossed_gap = False
        prev_ctx: float | None = None
        for idx, step in enumerate(run["steps"]):
            step_idx = step.get("step_index", step.get("step", idx)) if isinstance(step, dict) else idx
            text = _extract_step_text(step)
            m = compiled.search(text)
            if m:
                run_hits += 1
                total_triggers += 1
                if len(fork_candidates) < max_fork_candidates:
                    s_pos = max(0, m.start() - 20)
                    e_pos = min(len(text), m.end() + 40)
                    fork_candidates.append(
                        {
                            "task_id": tid,
                            "trial_id": trid,
                            "step_index": step_idx,
                            "match_preview": text[s_pos:e_pos].replace("\n", " "),
                            "source": run["source"],
                        }
                    )
            if lo_th is not None and hi_th is not None:
                ctx_val = _extract_context_len(step, context_key)
                if ctx_val is not None:
                    has_context_metrics = True
                    if lo_th <= ctx_val < hi_th or (prev_ctx is not None and prev_ctx < lo_th and ctx_val >= lo_th):
                        run_crossed_gap = True
                    prev_ctx = ctx_val

        if run_hits > 0:
            triggered_runs += 1
            entry["triggered_runs"] += 1
            entry["trigger_count"] += run_hits
            entry["zero_trigger"] = False
        if run_crossed_gap:
            narrow_gap_touched_runs += 1

    unique_tasks = len(per_task)
    touched_tasks = sum(1 for v in per_task.values() if v["trigger_count"] > 0)
    zero_trigger_tasks = sorted(k for k, v in per_task.items() if v["trigger_count"] == 0)
    run_touch_rate = (triggered_runs / total_runs) if total_runs > 0 else 0.0
    task_touch_rate = (touched_tasks / unique_tasks) if unique_tasks > 0 else 0.0

    warnings: list[str] = []
    noise_warning = False
    if total_runs == 0:
        noise_warning = True
        warnings.append("NOISE_WARNING: 未发现任何可解析运行记录，无法评估触发率。")
    elif touched_tasks < min_tasks or task_touch_rate < min_touch_rate:
        noise_warning = True
        warnings.append(
            f"NOISE_WARNING: 仅触碰 {touched_tasks}/{unique_tasks} 道独立题 "
            f"(task_touch_rate={task_touch_rate:.1%}, 触发 {total_triggers} 次 / {total_runs} 次运行)。"
            f"低于门槛（独立题 >= {min_tasks} 且 task_touch_rate >= {min_touch_rate:.0%}）。"
            "严禁直接拿全集总分比较部件效果，请改用分叉重跑（fork_candidates）或提高触发率。"
        )
    elif run_touch_rate < 0.30:
        warnings.append(
            f"LOW_TRIGGER_NOTE: 运行级触发率为 {run_touch_rate:.1%}（低于经验线 30%），"
            "总体分数信号会被未触发运行大幅稀释，建议并报“仅触发题”口径或分叉实验。"
        )

    result: dict[str, Any] = {
        "component": component,
        "pattern": pattern,
        "files_scanned": len(files),
        "total_runs": total_runs,
        "triggered_runs": triggered_runs,
        "run_touch_rate": round(run_touch_rate, 6),
        "total_triggers": total_triggers,
        "unique_tasks": unique_tasks,
        "touched_tasks": touched_tasks,
        "task_touch_rate": round(task_touch_rate, 6),
        "min_tasks_threshold": min_tasks,
        "min_touch_rate_threshold": min_touch_rate,
        "noise_warning": noise_warning,
        "warnings": warnings,
        "zero_trigger_tasks": zero_trigger_tasks,
        "per_task_distribution": per_task,
        "fork_candidates": fork_candidates,
    }

    if lo_th is not None and hi_th is not None:
        gap_rate = (narrow_gap_touched_runs / total_runs) if total_runs > 0 else 0.0
        result["threshold_gap_check"] = {
            "context_key": context_key,
            "old_threshold": old_threshold,
            "new_threshold": new_threshold,
            "has_context_metrics": has_context_metrics,
            "gap_touched_runs": narrow_gap_touched_runs,
            "gap_touch_rate": round(gap_rate, 6),
        }
        if old_threshold == new_threshold:
            result["warnings"].append("NO_OP_THRESHOLD: 新旧生效阈值完全相同，属于空改动。")
        elif has_context_metrics and gap_rate == 0.0:
            result["warnings"].append("ZERO_GAP_TOUCH: 旧轨迹中 0% 运行进入新旧阈值分歧窄缝。")
        elif has_context_metrics and gap_rate < 0.10:
            result["warnings"].append(
                f"LOW_GAP_TOUCH: 仅 {gap_rate:.2%} 运行进入新旧阈值分歧区间，不宜以总通过率为主指标。"
            )

    return result


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Count component triggers in Agent trajectories and emit fork candidates."
    )
    p.add_argument("inputs", nargs="*", help="Trajectory file(s) or directory(ies).")
    p.add_argument("--input", dest="input_opt", action="append", default=[], help="Additional input path.")
    p.add_argument(
        "--component",
        choices=tuple(sorted(COMPONENT_PATTERNS)),
        default=None,
        help="Built-in component matcher.",
    )
    p.add_argument("--pattern", default=None, help="Custom regex event matcher.")
    p.add_argument("--min-tasks", type=int, default=10, help="Minimum unique touched tasks (default: 10).")
    p.add_argument(
        "--min-touch-rate",
        type=float,
        default=0.10,
        help="Minimum unique task touch rate (default: 0.10).",
    )
    p.add_argument("--max-fork-candidates", type=int, default=30, help="Max fork candidates to return.")
    p.add_argument("--side-filter", default=None, help="Only scan runs matching this arm label.")
    p.add_argument("--old-threshold", type=float, default=None, help="Old threshold for narrow-gap check.")
    p.add_argument("--new-threshold", type=float, default=None, help="New threshold for narrow-gap check.")
    p.add_argument("--context-key", default="prompt_tokens", help="Step field name for context length.")
    p.add_argument("--strict", action="store_true", help="Exit with code 2 when NOISE_WARNING triggers.")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    all_inputs = list(args.inputs) + list(args.input_opt)
    if not all_inputs:
        print("Error: provide at least one trajectory file or directory.", file=sys.stderr)
        return 2
    res = scan_triggers(
        inputs=all_inputs,
        component=args.component,
        pattern=args.pattern,
        min_tasks=args.min_tasks,
        min_touch_rate=args.min_touch_rate,
        max_fork_candidates=args.max_fork_candidates,
        side_filter=args.side_filter,
        old_threshold=args.old_threshold,
        new_threshold=args.new_threshold,
        context_key=args.context_key,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"Files scanned: {res['files_scanned']} | Runs: {res['total_runs']} | Total triggers: {res['total_triggers']}")
        print(
            f"Triggered runs: {res['triggered_runs']}/{res['total_runs']} ({res['run_touch_rate']:.1%}) | "
            f"Touched tasks: {res['touched_tasks']}/{res['unique_tasks']} ({res['task_touch_rate']:.1%})"
        )
        for w in res["warnings"]:
            print(w)
        if res["fork_candidates"]:
            print(f"Fork candidates (showing up to {len(res['fork_candidates'])}):")
            for fc in res["fork_candidates"][:10]:
                print(f"  - task={fc['task_id']} trial={fc['trial_id']} step={fc['step_index']} | {fc['match_preview']}")
    if args.strict and res["noise_warning"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
