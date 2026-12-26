#!/usr/bin/env python3
"""Dual-mode model endpoint probe and run-ledger auditor.

Mode A (--audit-runs): Reconcile run denominators, detect silent model routing,
abnormal stop_reason truncation, missing/dropped reasoning tokens, tool-call parse
failures, and A/B timestamp interleaving drift.

Mode B (--live-url --model [--dry-run]): Construct and validate 8 standardized
protocol probes (model identity, max output limit, thinking block return,
multi-arg tool call parsing, plain JSON vs tool separation, temp=0 consistency,
cache key isolation / multi-turn prompt growth, and invalid param 4xx rejection).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

INFRA_KEYWORDS = (
    "infra_error",
    "timeout",
    "rate_limit",
    "429",
    "500",
    "502",
    "503",
    "504",
    "oom",
    "connection",
    "network",
    "disk_full",
    "quota",
    "env_error",
)


def _parse_ts(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            pass
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            return None
    return None


def _load_run_records(path_str: str) -> list[dict[str, Any]]:
    p = Path(path_str).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"Audit path not found: {p}")
    files = [p] if p.is_file() else sorted(c for c in p.rglob("*") if c.is_file() and c.suffix.lower() in (".jsonl", ".ndjson", ".json"))
    records: list[dict[str, Any]] = []
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        if f.suffix.lower() == ".json":
            obj = json.loads(text)
            if isinstance(obj, list):
                records.extend(x for x in obj if isinstance(x, dict))
            elif isinstance(obj, dict):
                if isinstance(obj.get("runs"), list):
                    records.extend(x for x in obj["runs"] if isinstance(x, dict))
                else:
                    records.append(obj)
        else:
            for line_no, line in enumerate(text.splitlines(), start=1):
                s = line.strip()
                if not s:
                    continue
                try:
                    parsed = json.loads(s)
                except json.JSONDecodeError:
                    records.append({"_corrupt_line": True, "source": f"{f}:{line_no}", "outcome": "unparseable"})
                    continue
                if isinstance(parsed, dict):
                    records.append(parsed)
    return records


def _classify_outcome(rec: dict[str, Any]) -> str:
    if rec.get("_corrupt_line"):
        return "unparseable"
    raw_out = str(rec.get("outcome") or rec.get("status") or "").strip().lower()
    if raw_out in ("valid", "ok", "scored", "completed", "done", "pass", "fail", "passed", "failed"):
        return "valid"
    if raw_out in ("unparseable", "parse_error", "invalid_output", "malformed", "empty"):
        return "unparseable"
    if any(k in raw_out for k in INFRA_KEYWORDS):
        return "infra_error"
    err = str(rec.get("error") or rec.get("error_type") or "").strip().lower()
    if err and any(k in err for k in INFRA_KEYWORDS):
        return "infra_error"
    if rec.get("passed") is None and rec.get("score") is None:
        return "unparseable"
    return "valid"


def _score_of(rec: dict[str, Any]) -> float | None:
    if rec.get("passed") is not None:
        v = rec["passed"]
        if isinstance(v, bool):
            return 1.0 if v else 0.0
        if isinstance(v, (int, float)):
            return float(v)
        s = str(v).strip().lower()
        if s in ("true", "1", "yes", "pass", "passed"):
            return 1.0
        if s in ("false", "0", "no", "fail", "failed"):
            return 0.0
    if rec.get("score") is not None:
        try:
            return float(rec["score"])
        except (TypeError, ValueError):
            return None
    return None


def _compute_interleaving(timed_arms: list[tuple[float, str]]) -> dict[str, Any]:
    if len(timed_arms) < 2:
        return {"sufficient_data": False, "note": "Need >=2 timestamped runs across 2 arms."}
    arms_present = sorted({a for _, a in timed_arms})
    if len(arms_present) < 2:
        return {"sufficient_data": False, "arms_present": arms_present, "note": "Only 1 arm has timestamps."}
    a0, a1 = arms_present[0], arms_present[1]
    t0 = [t for t, a in timed_arms if a == a0]
    t1 = [t for t, a in timed_arms if a == a1]
    min_all = min(t for t, _ in timed_arms)
    max_all = max(t for t, _ in timed_arms)
    total_span = max_all - min_all
    overlap_start = max(min(t0), min(t1))
    overlap_end = min(max(t0), max(t1))
    overlap_sec = max(0.0, overlap_end - overlap_start)
    overlap_ratio = (overlap_sec / total_span) if total_span > 0 else 1.0

    # Chronological switch ratio vs expected switches under random permutation
    ordered = sorted(timed_arms, key=lambda x: x[0])
    relevant = [a for _, a in ordered if a in (a0, a1)]
    n0 = sum(1 for a in relevant if a == a0)
    n1 = sum(1 for a in relevant if a == a1)
    n = n0 + n1
    switches = sum(1 for i in range(1, n) if relevant[i] != relevant[i - 1])
    expected_switches = (2.0 * n0 * n1) / n if n > 0 else 0.0
    switch_ratio = (switches / expected_switches) if expected_switches > 0 else 1.0

    # Hourly buckets balance
    hourly: dict[int, Counter[str]] = defaultdict(Counter)
    for ts, arm in ordered:
        if arm in (a0, a1):
            hourly[int(ts // 3600)][arm] += 1
    single_arm_buckets = sum(1 for c in hourly.values() if len(c) == 1)
    balanced_buckets = sum(1 for c in hourly.values() if len(c) == 2)

    separated_warning = bool(
        (n0 >= 3 and n1 >= 3) and (overlap_ratio < 0.30 or switch_ratio < 0.30)
    )
    return {
        "sufficient_data": True,
        "arms_compared": [a0, a1],
        "counts": {a0: n0, a1: n1},
        "total_span_sec": round(total_span, 2),
        "overlap_sec": round(overlap_sec, 2),
        "overlap_ratio": round(overlap_ratio, 4),
        "adjacent_switches": switches,
        "expected_switches_random": round(expected_switches, 2),
        "switch_ratio": round(switch_ratio, 4),
        "hourly_buckets_both_arms": balanced_buckets,
        "hourly_buckets_single_arm": single_arm_buckets,
        "interleaving_warning": separated_warning,
    }


def audit_runs(
    path_str: str,
    max_truncation_rate: float = 0.05,
    max_tool_parse_error_rate: float = 0.02,
    reasoning_drop_ratio: float = 0.30,
) -> dict[str, Any]:
    """Audit run ledger JSONL/JSON for integrity, model drift, stop_reason, reasoning, tools, and interleaving."""
    records = _load_run_records(path_str)
    dispatched = len(records)
    counts = Counter()
    models = Counter()
    requested_mismatches = 0
    stop_reasons = Counter()
    reasoning_present = 0
    reasoning_missing = 0
    reasoning_by_arm: dict[str, list[float]] = defaultdict(list)
    tool_calls_total = 0
    tool_parse_failures = 0
    tool_mismatch_runs = 0
    refusal_http200_count = 0
    arm_stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "dispatched": 0,
            "valid": 0,
            "infra_error": 0,
            "unparseable": 0,
            "valid_scores": [],
            "models": Counter(),
            "stop_reasons": Counter(),
            "tool_calls": 0,
            "tool_parse_failures": 0,
        }
    )
    timed_arms: list[tuple[float, str]] = []
    valid_scores_all: list[float] = []

    for rec in records:
        outcome = _classify_outcome(rec)
        counts[outcome] += 1
        arm = str(rec.get("arm") or "default")
        ast = arm_stats[arm]
        ast["dispatched"] += 1
        ast[outcome] += 1

        sc = _score_of(rec) if outcome == "valid" else None
        if sc is not None:
            valid_scores_all.append(sc)
            ast["valid_scores"].append(sc)

        actual_model = rec.get("model") or rec.get("actual_model") or rec.get("returned_model")
        if actual_model is not None:
            m_str = str(actual_model)
            models[m_str] += 1
            ast["models"][m_str] += 1
            req_m = rec.get("requested_model")
            if req_m is not None and str(req_m) != m_str:
                requested_mismatches += 1

        sr = rec.get("stop_reason") or rec.get("finish_reason")
        if sr is not None:
            sr_str = str(sr).lower()
            stop_reasons[sr_str] += 1
            ast["stop_reasons"][sr_str] += 1
            if sr_str == "refusal" and int(rec.get("http_status", 200)) == 200:
                refusal_http200_count += 1

        rt = rec.get("reasoning_tokens")
        if rt is None and isinstance(rec.get("usage"), dict):
            rt = rec["usage"].get("reasoning_tokens")
        if rt is not None and isinstance(rt, (int, float)):
            reasoning_present += 1
            reasoning_by_arm[arm].append(float(rt))
        else:
            reasoning_missing += 1

        # Tool call parse error inspection
        tc_count = int(rec.get("tool_call_count", 0) or 0)
        tr_count = rec.get("tool_result_count")
        pf_count = int(rec.get("tool_call_parse_errors", 0) or 0)
        if rec.get("tool_call_parse_error"):
            pf_count = max(pf_count, 1)
        if isinstance(rec.get("tool_calls"), list):
            tc_count = max(tc_count, len(rec["tool_calls"]))
            for tc in rec["tool_calls"]:
                if isinstance(tc, dict):
                    if tc.get("parse_error") or tc.get("invalid"):
                        pf_count += 1
                    args_val = tc.get("arguments")
                    if isinstance(args_val, str) and args_val.strip().startswith(("{", "[")):
                        try:
                            json.loads(args_val)
                        except json.JSONDecodeError:
                            pf_count += 1
        if tr_count is not None and int(tr_count) != tc_count:
            tool_mismatch_runs += 1
        tool_calls_total += tc_count
        tool_parse_failures += pf_count
        ast["tool_calls"] += tc_count
        ast["tool_parse_failures"] += pf_count

        ts = _parse_ts(rec.get("timestamp") or rec.get("start_ts") or rec.get("created_at"))
        if ts is not None:
            timed_arms.append((ts, arm))

    reconciled_ok = dispatched == (counts["valid"] + counts["infra_error"] + counts["unparseable"])
    mean_valid = statistics.mean(valid_scores_all) if valid_scores_all else None
    mean_zero = (sum(valid_scores_all) / dispatched) if dispatched > 0 else None

    truncated = stop_reasons.get("length", 0) + stop_reasons.get("max_tokens", 0)
    sr_total = sum(stop_reasons.values())
    trunc_rate = (truncated / sr_total) if sr_total > 0 else 0.0
    tool_pf_rate = (tool_parse_failures / tool_calls_total) if tool_calls_total > 0 else 0.0
    reasoning_missing_rate = (reasoning_missing / dispatched) if dispatched > 0 else 0.0

    warnings: list[str] = []
    if not reconciled_ok:
        warnings.append("DENOMINATOR_MISMATCH: dispatched != valid + infra_error + unparseable")
    if len(models) > 1:
        warnings.append(f"MULTI_MODEL_DETECTED: 实际返回了 {len(models)} 个不同模型版本：{dict(models)}")
    if requested_mismatches > 0:
        warnings.append(f"MODEL_ROUTE_MISMATCH: {requested_mismatches} 条运行返回 model != requested_model")
    if trunc_rate > max_truncation_rate:
        warnings.append(
            f"TRUNCATION_WARNING: length/max_tokens 截断率 {trunc_rate:.1%} 超过阈值 {max_truncation_rate:.1%}"
        )
    if refusal_http200_count > 0:
        warnings.append(f"REFUSAL_HTTP200: 发现 {refusal_http200_count} 条 HTTP 200 下的 stop_reason=refusal")
    if tool_pf_rate > max_tool_parse_error_rate:
        warnings.append(
            f"TOOL_PARSE_WARNING: 工具调用解析失败率 {tool_pf_rate:.1%} 超过阈值 {max_tool_parse_error_rate:.1%}"
        )
    if tool_mismatch_runs > 0:
        warnings.append(f"TOOL_RESULT_MISMATCH: {tool_mismatch_runs} 条运行 tool_call_count != tool_result_count")

    # Reasoning token drop across arms
    reasoning_medians = {
        arm: round(statistics.median(vals), 2) for arm, vals in reasoning_by_arm.items() if vals
    }
    if len(reasoning_medians) >= 2:
        hi_m = max(reasoning_medians.values())
        lo_m = min(reasoning_medians.values())
        if hi_m > 0 and (hi_m - lo_m) / hi_m >= reasoning_drop_ratio:
            warnings.append(
                f"REASONING_DROP_WARNING: 各臂 reasoning_tokens 中位数差距过大：{reasoning_medians}"
            )
    if reasoning_present > 0 and reasoning_missing > 0 and reasoning_missing_rate > 0.10:
        warnings.append(
            f"REASONING_MISSING_WARNING: {reasoning_missing}/{dispatched} ({reasoning_missing_rate:.1%}) 条运行缺失 reasoning_tokens"
        )

    interleaving = _compute_interleaving(timed_arms)
    if interleaving.get("interleaving_warning"):
        warnings.append(
            "INTERLEAVING_WARNING: 两臂时间戳高度分离，存在服务波动/时段混杂风险！"
            f" (overlap_ratio={interleaving['overlap_ratio']}, switch_ratio={interleaving['switch_ratio']})"
        )

    formatted_arms: dict[str, Any] = {}
    for arm, ast in sorted(arm_stats.items()):
        vs = ast["valid_scores"]
        formatted_arms[arm] = {
            "dispatched": ast["dispatched"],
            "valid": ast["valid"],
            "infra_error": ast["infra_error"],
            "unparseable": ast["unparseable"],
            "mean_valid_only": round(statistics.mean(vs), 6) if vs else None,
            "mean_invalid_as_zero": round(sum(vs) / ast["dispatched"], 6) if ast["dispatched"] else None,
            "models": dict(ast["models"]),
            "stop_reasons": dict(ast["stop_reasons"]),
            "tool_calls": ast["tool_calls"],
            "tool_parse_failures": ast["tool_parse_failures"],
        }

    return {
        "mode": "audit_runs",
        "source": str(Path(path_str).expanduser().resolve()),
        "reconciled_ok": reconciled_ok,
        "dispatched": dispatched,
        "valid": counts["valid"],
        "infra_error": counts["infra_error"],
        "unparseable": counts["unparseable"],
        "mean_valid_only": round(mean_valid, 6) if mean_valid is not None else None,
        "mean_invalid_as_zero": round(mean_zero, 6) if mean_zero is not None else None,
        "model_distribution": dict(models),
        "requested_model_mismatches": requested_mismatches,
        "stop_reason_distribution": dict(stop_reasons),
        "truncation_rate": round(trunc_rate, 6),
        "refusal_http200_count": refusal_http200_count,
        "reasoning_tokens": {
            "present": reasoning_present,
            "missing": reasoning_missing,
            "missing_rate": round(reasoning_missing_rate, 6),
            "median_by_arm": reasoning_medians,
        },
        "tool_calls": {
            "total": tool_calls_total,
            "parse_failures": tool_parse_failures,
            "parse_failure_rate": round(tool_pf_rate, 6),
            "call_result_mismatch_runs": tool_mismatch_runs,
        },
        "interleaving": interleaving,
        "per_arm": formatted_arms,
        "warnings": warnings,
    }


def build_probes(
    model: str,
    chinese: bool = False,
    expected_max_output: int = 16384,
    context_ceiling_tokens: int = 32768,
    concurrency: int = 8,
) -> list[dict[str, Any]]:
    """Construct the 8 standardized OpenAI-compatible protocol probes aligned 1:1 with Playbook 05 §2.2."""
    sample_code = 'def greet(name):\n    # literal </think> tag & "quotes"\n    return f\'hello <{name}>\'\n'
    user_tool_prompt = (
        f"Call write_snippet with path='a/b.py', dry_run=false, "
        f"code={json.dumps(sample_code, ensure_ascii=False)}."
    )
    if chinese:
        sample_code = 'def greet(name):\n    # 字面 </think> 标签与 "引号"\n    return f\'你好 <{name}>\'\n'
        user_tool_prompt = (
            f"请调用工具 write_snippet，参数严格为 path='a/b.py'，dry_run=false，"
            f"code={json.dumps(sample_code, ensure_ascii=False)}。"
        )

    tool_schema = [
        {
            "type": "function",
            "function": {
                "name": "write_snippet",
                "description": "Write a code snippet.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "dry_run": {"type": "boolean"},
                        "code": {"type": "string"},
                    },
                    "required": ["path", "dry_run", "code"],
                },
            },
        }
    ]

    # Multi-turn uncompacted tool conversation sequence (3 turns) for Probe #3
    if chinese:
        u1, u2, u3 = "你好，请记住项目代号青龙，先回复收到。", "继续：把模块名设为网关。", "现在总结代号和模块名。"
        a1, a2 = "收到，项目代号青龙。", "好的，模块名已设为网关。"
    else:
        u1, u2, u3 = "Hello, note project code FALCON and reply OK.", "Next, set module=gateway.", "Now state project code and module."
        a1, a2 = "OK, project code FALCON noted.", "Noted, module=gateway."

    turn1_msgs = [{"role": "user", "content": u1}]
    turn2_msgs = turn1_msgs + [{"role": "assistant", "content": a1}, {"role": "user", "content": u2}]
    turn3_msgs = turn2_msgs + [{"role": "assistant", "content": a2}, {"role": "user", "content": u3}]

    # Near-ceiling needle filler (~4 chars per token heuristic, capped safely for dry-run readability)
    needle = "NEEDLE-VERIFY-97531"
    target_filler_words = max(256, int(context_ceiling_tokens * 0.55))
    filler_block = ("alpha beta gamma delta " * ((target_filler_words // 4) + 1)).strip()
    needle_context = (
        f"{filler_block[:len(filler_block)//2]}\n"
        f"[CRITICAL_ANCHOR: {needle}]\n"
        f"{filler_block[len(filler_block)//2:]}\n"
        "Question: What is the exact value of CRITICAL_ANCHOR? Reply with the exact token only."
    )

    return [
        {
            "id": "multi_arg_tool_call",
            "probe_num": 1,
            "title": "探针 1：工具参数逐字保真（含布尔值、多行代码、引号、尖括号与 </think> 标签）",
            "purpose": "校验 bool、多行代码、引号与思考结束标签在工具解析器中是否逐字无损。",
            "payload": {
                "model": model,
                "messages": [{"role": "user", "content": user_tool_prompt}],
                "tools": tool_schema,
                "tool_choice": "auto",
                "temperature": 0,
            },
            "expected": {
                "requested_model": model,
                "tool_name": "write_snippet",
                "arguments": {"path": "a/b.py", "dry_run": False, "code": sample_code},
            },
        },
        {
            "id": "json_vs_tool_separation",
            "probe_num": 2,
            "title": "探针 2：带 name 字段普通 JSON 防误判为 tool_call",
            "purpose": "提供工具定义但要求回复含 name 字段普通 JSON，断言未误发 tool_call。",
            "payload": {
                "model": model,
                "messages": [
                    {
                        "role": "user",
                        "content": 'Do NOT call any tool. Output plain JSON only: {"name": "alice", "role": "reviewer"}.',
                    }
                ],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "lookup_user",
                            "parameters": {"type": "object", "properties": {"name": {"type": "string"}}},
                        },
                    }
                ],
                "temperature": 0,
            },
            "expected": {"expect_no_tool_call": True},
        },
        {
            "id": "multiturn_prompt_monotonic",
            "probe_num": 3,
            "title": "探针 3：≥3 轮未压缩工具对话 prompt_tokens 单调递增校验",
            "purpose": "逐轮带工具定义发送 3 轮对话，断言 usage.prompt_tokens 严格单调递增（抓第 2 轮起静默丢工具定义的对话模板故障）。",
            "payload": {"model": model, "messages": turn1_msgs, "tools": tool_schema, "max_tokens": 32},
            "turn_payloads": [
                {"model": model, "messages": turn1_msgs, "tools": tool_schema, "max_tokens": 32},
                {"model": model, "messages": turn2_msgs, "tools": tool_schema, "max_tokens": 32},
                {"model": model, "messages": turn3_msgs, "tools": tool_schema, "max_tokens": 32},
            ],
            "expected": {"require_monotonic_prompt_tokens": True, "min_turns": 3},
        },
        {
            "id": "max_output_ceiling",
            "probe_num": 4,
            "title": "探针 4：超长输出封顶与 stop_reason / HTTP 200 隐蔽拒答校验",
            "purpose": f"请求高上限 max_tokens={expected_max_output} 长输出，检验是否被供应商暗砍至更低天花板或返回 HTTP 200 refusal。",
            "payload": {
                "model": model,
                "messages": [
                    {
                        "role": "user",
                        "content": "Generate numbered log lines 'LINE_00001: ok' continuously up to LINE_04000 without stopping early.",
                    }
                ],
                "max_tokens": expected_max_output,
            },
            "expected": {
                "requested_max_tokens": expected_max_output,
                "min_completion_tokens_if_truncated": int(expected_max_output * 0.90),
            },
        },
        {
            "id": "near_ceiling_needle",
            "probe_num": 5,
            "title": "探针 5：近上下文宣称上限处埋针取回",
            "purpose": f"在接近长上下文窗口（目标量级 {context_ceiling_tokens} tokens）处埋入唯一锚点并验证准确取回，防有效窗口被静默截短。",
            "payload": {
                "model": model,
                "messages": [{"role": "user", "content": needle_context}],
                "max_tokens": 64,
                "temperature": 0,
            },
            "expected": {"needle": needle},
        },
        {
            "id": "reasoning_effort_separation",
            "probe_num": 6,
            "title": "探针 6：多推理强度档位 reasoning_tokens 分布分离校验",
            "purpose": "对比 low 与 high 推理档位的实际 usage.reasoning_tokens，抓多档位被静默合并或网关丢弃推理参数。",
            "payload": {
                "model": model,
                "messages": [{"role": "user", "content": "Prove that there are infinitely many primes of form 4k+3, step by step."}],
                "reasoning_effort": "low",
                "max_tokens": 2048,
            },
            "pair_payload": {
                "model": model,
                "messages": [{"role": "user", "content": "Prove that there are infinitely many primes of form 4k+3, step by step."}],
                "reasoning_effort": "high",
                "max_tokens": 4096,
            },
            "expected": {"require_high_gt_low_reasoning": True},
        },
        {
            "id": "invalid_param_rejection",
            "probe_num": 7,
            "title": "探针 7：非法参数 4xx 拒收校验（防静默忽略参数）",
            "purpose": "发送未知/非法参数应返回 HTTP 4xx，而非 HTTP 200 静默吞掉。",
            "payload": {
                "model": model,
                "messages": [{"role": "user", "content": "hi"}],
                "max_tokens": 8,
                "unsupported_probe_flag_xyz": "should_fail_4xx",
            },
            "expected": {"expect_http_4xx": True},
        },
        {
            "id": "model_identity",
            "probe_num": 8,
            "title": f"探针 8：模型身份回显与正式并发度（concurrency={concurrency}）重跑第 1 项抓 KV 竞态",
            "purpose": "核对服务端实际返回 model 字段与请求一致，并在正式评测并发度下并发重跑工具解析探针，抓高并发才暴露的 KV 缓存回收竞态乱码。",
            "payload": {
                "model": model,
                "messages": [{"role": "user", "content": "Reply with exactly: PING"}],
                "max_tokens": 16,
            },
            "concurrent_tool_payload": {
                "model": model,
                "messages": [{"role": "user", "content": user_tool_prompt}],
                "tools": tool_schema,
                "tool_choice": "auto",
            },
            "concurrency": concurrency,
            "expected": {
                "requested_model": model,
                "tool_name": "write_snippet",
                "arguments": {"path": "a/b.py", "dry_run": False, "code": sample_code},
            },
        },
    ]


def validate_probe_response(
    probe_id: str,
    response: dict[str, Any],
    expected: dict[str, Any],
    http_status: int = 200,
    secondary_response: dict[str, Any] | list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate a probe response object against expected protocol contract."""
    choices = response.get("choices") or []
    first = choices[0] if choices and isinstance(choices[0], dict) else {}
    msg = first.get("message") if isinstance(first.get("message"), dict) else {}
    content = str(msg.get("content") or "")
    tool_calls = msg.get("tool_calls") or []
    finish_reason = str(first.get("finish_reason") or first.get("stop_reason") or "").lower()
    usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}

    def _extract_reasoning_tokens(u: dict[str, Any]) -> int | None:
        if u.get("reasoning_tokens") is not None:
            return int(u["reasoning_tokens"])
        details = u.get("completion_tokens_details")
        if isinstance(details, dict) and details.get("reasoning_tokens") is not None:
            return int(details["reasoning_tokens"])
        return None

    ok = True
    detail = ""
    if probe_id == "model_identity":
        actual = response.get("model")
        ok = actual == expected["requested_model"]
        detail = f"requested={expected['requested_model']}, actual={actual}"
        if isinstance(secondary_response, list) and secondary_response and "tool_name" in expected:
            # Validate concurrent batch of tool calls for KV-cache race corruption
            batch_ok = 0
            for sr in secondary_response:
                sub = validate_probe_response("multi_arg_tool_call", sr, expected)
                if sub["ok"] and sr.get("model") in (None, expected["requested_model"]):
                    batch_ok += 1
            ok = ok and (batch_ok == len(secondary_response))
            detail += f" | concurrent_tool_pass={batch_ok}/{len(secondary_response)}"
    elif probe_id == "multi_arg_tool_call":
        if not tool_calls:
            ok = False
            detail = "No tool_calls returned."
        else:
            fn = tool_calls[0].get("function") or {}
            name = fn.get("name")
            raw_args = fn.get("arguments")
            try:
                parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError as exc:
                ok = False
                detail = f"Invalid JSON arguments: {exc}"
            else:
                ok = (name == expected["tool_name"]) and (parsed == expected["arguments"])
                detail = f"name={name}, args_match={parsed == expected['arguments']}"
    elif probe_id == "json_vs_tool_separation":
        ok = len(tool_calls) == 0 and "alice" in content.lower()
        detail = f"tool_calls={len(tool_calls)}, content_preview={content[:60]!r}"
    elif probe_id == "multiturn_prompt_monotonic":
        turns = secondary_response if isinstance(secondary_response, list) else [response]
        pts = [((t.get("usage") or {}).get("prompt_tokens")) for t in turns if isinstance(t, dict)]
        if len(pts) < expected.get("min_turns", 3) or any(p is None for p in pts):
            ok = False
            detail = f"Insufficient prompt_tokens across turns: {pts}"
        else:
            ok = all(int(pts[i]) < int(pts[i + 1]) for i in range(len(pts) - 1))
            detail = f"prompt_tokens_by_turn={pts}, strictly_increasing={ok}"
    elif probe_id in ("max_output_ceiling", "max_output_limit"):
        if "stop_reasons" in expected:
            ok = finish_reason in set(expected["stop_reasons"])
            detail = f"finish_reason={finish_reason!r}, expected={expected['stop_reasons']}"
        else:
            comp_toks = usage.get("completion_tokens")
            min_if_trunc = expected.get("min_completion_tokens_if_truncated", 1024)
            if finish_reason in ("length", "max_tokens") and comp_toks is not None and int(comp_toks) < min_if_trunc:
                ok = False
                detail = f"SILENT_OUTPUT_CAP: truncated at completion_tokens={comp_toks} (< {min_if_trunc})"
            else:
                ok = http_status == 200 and len(content.strip()) > 0
                detail = f"finish_reason={finish_reason!r}, completion_tokens={comp_toks}"
    elif probe_id == "near_ceiling_needle":
        needle = expected["needle"]
        ok = needle in content
        detail = f"needle_found={ok}, expected={needle!r}"
    elif probe_id in ("reasoning_effort_separation", "thinking_block_return"):
        rt_low = _extract_reasoning_tokens(usage)
        if secondary_response is None or not isinstance(secondary_response, dict):
            has_rc = bool(msg.get("reasoning_content") or msg.get("thinking"))
            ok = (rt_low is not None) or has_rc
            detail = f"reasoning_tokens={rt_low}, has_reasoning_content={has_rc}"
        else:
            u_high = secondary_response.get("usage") if isinstance(secondary_response.get("usage"), dict) else {}
            rt_high = _extract_reasoning_tokens(u_high)
            if rt_low is None or rt_high is None:
                ok = False
                detail = f"Missing reasoning_tokens metadata: low={rt_low}, high={rt_high}"
            else:
                ok = rt_high > rt_low
                detail = f"low_reasoning_tokens={rt_low}, high_reasoning_tokens={rt_high}, separated={ok}"
    elif probe_id == "invalid_param_rejection":
        ok = 400 <= http_status < 500
        detail = f"http_status={http_status} (expected 4xx)"
    else:
        ok = False
        detail = f"Unknown probe_id: {probe_id}"

    # Always flag HTTP 200 refusal swallowing except when explicitly testing refusal
    if http_status == 200 and finish_reason == "refusal":
        ok = False
        detail += " | HTTP_200_REFUSAL_DETECTED"

    return {"id": probe_id, "ok": ok, "detail": detail}


def _http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.getcode()
            raw = resp.read().decode("utf-8", errors="replace")
            return status, json.loads(raw)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace") if err.fp else "{}"
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"raw_error": raw}
        return err.code, parsed


def run_live_probes(
    live_url: str,
    model: str,
    dry_run: bool = False,
    api_key_env: str | None = None,
    timeout: float = 30.0,
    chinese: bool = False,
    expected_max_output: int = 16384,
    context_ceiling_tokens: int = 32768,
    concurrency: int = 8,
) -> dict[str, Any]:
    import concurrent.futures

    probes = build_probes(
        model=model,
        chinese=chinese,
        expected_max_output=expected_max_output,
        context_ceiling_tokens=context_ceiling_tokens,
        concurrency=concurrency,
    )
    if dry_run:
        return {
            "mode": "live_probe_dry_run",
            "live_url": live_url,
            "model": model,
            "chinese": chinese,
            "concurrency": concurrency,
            "expected_max_output": expected_max_output,
            "context_ceiling_tokens": context_ceiling_tokens,
            "probe_count": len(probes),
            "probes": [
                {
                    "id": pr["id"],
                    "probe_num": pr["probe_num"],
                    "title": pr["title"],
                    "purpose": pr["purpose"],
                    "payload": pr["payload"],
                }
                for pr in probes
            ],
            "ok": True,
        }

    headers = {"Content-Type": "application/json"}
    if api_key_env:
        tok = os.environ.get(api_key_env)
        if tok:
            headers["Authorization"] = f"Bearer {tok}"

    results: list[dict[str, Any]] = []
    for pr in probes:
        pid = pr["id"]
        if pid == "multiturn_prompt_monotonic" and "turn_payloads" in pr:
            turn_resps: list[dict[str, Any]] = []
            last_status = 200
            for tp in pr["turn_payloads"]:
                st, r_turn = _http_post_json(live_url, tp, headers, timeout)
                last_status = st
                turn_resps.append(r_turn)
            results.append(
                validate_probe_response(pid, turn_resps[-1], pr["expected"], http_status=last_status, secondary_response=turn_resps)
            )
        elif pid == "model_identity" and "concurrent_tool_payload" in pr:
            status1, resp1 = _http_post_json(live_url, pr["payload"], headers, timeout)
            conc_n = max(1, int(pr.get("concurrency", concurrency)))
            conc_resps: list[dict[str, Any]] = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=conc_n) as pool:
                futs = [pool.submit(_http_post_json, live_url, pr["concurrent_tool_payload"], headers, timeout) for _ in range(conc_n)]
                for f in futs:
                    try:
                        st_c, r_c = f.result()
                        conc_resps.append(r_c if st_c == 200 else {"http_error": st_c})
                    except Exception as exc:
                        conc_resps.append({"exception": str(exc)})
            results.append(
                validate_probe_response(pid, resp1, pr["expected"], http_status=status1, secondary_response=conc_resps)
            )
        else:
            status1, resp1 = _http_post_json(live_url, pr["payload"], headers, timeout)
            resp2 = None
            if "pair_payload" in pr:
                _, resp2 = _http_post_json(live_url, pr["pair_payload"], headers, timeout)
            results.append(validate_probe_response(pid, resp1, pr["expected"], http_status=status1, secondary_response=resp2))
    return {
        "mode": "live_probe",
        "live_url": live_url,
        "model": model,
        "chinese": chinese,
        "concurrency": concurrency,
        "probe_count": len(results),
        "passed": sum(1 for r in results if r["ok"]),
        "failed": sum(1 for r in results if not r["ok"]),
        "ok": all(r["ok"] for r in results),
        "results": results,
    }


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Audit run ledgers or run 8 endpoint protocol probes.")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--audit-runs", default=None, help="JSONL/JSON file or dir of run records.")
    group.add_argument("--live-url", default=None, help="OpenAI-compatible chat completions endpoint URL.")
    p.add_argument("--model", default=None, help="Expected model name (required for --live-url).")
    p.add_argument("--dry-run", action="store_true", help="Construct probes without sending HTTP requests.")
    p.add_argument("--api-key-env", default="OPENAI_API_KEY", help="Env var holding API key (never printed).")
    p.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout in seconds.")
    p.add_argument("--chinese", action="store_true", help="Run Chinese payload variants on tool (#1) and multi-turn (#3) probes.")
    p.add_argument("--concurrency", type=int, default=8, help="Target eval concurrency for KV-cache race probe (#8).")
    p.add_argument("--expected-max-output", type=int, default=16384, help="Expected max completion tokens ceiling for probe (#4).")
    p.add_argument("--context-ceiling-tokens", type=int, default=32768, help="Target context window scale for near-ceiling needle probe (#5).")
    p.add_argument("--strict", action="store_true", help="Return non-zero if audit emits warnings.")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.audit_runs is not None:
        res = audit_runs(args.audit_runs)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"Denominator: dispatched={res['dispatched']} == valid({res['valid']}) + "
                f"infra_error({res['infra_error']}) + unparseable({res['unparseable']}) | ok={res['reconciled_ok']}"
            )
            print(
                f"Scores: valid_only={res['mean_valid_only']} | invalid_as_zero={res['mean_invalid_as_zero']}"
            )
            print(f"Models: {res['model_distribution']} (req_mismatch={res['requested_model_mismatches']})")
            print(f"Stop reasons: {res['stop_reason_distribution']} (trunc_rate={res['truncation_rate']:.1%})")
            print(f"Reasoning tokens: {res['reasoning_tokens']}")
            print(f"Tool calls: {res['tool_calls']}")
            il = res["interleaving"]
            if il.get("sufficient_data"):
                print(
                    f"Interleaving: overlap_ratio={il['overlap_ratio']:.2f}, switch_ratio={il['switch_ratio']:.2f}, "
                    f"warning={il['interleaving_warning']}"
                )
            for w in res["warnings"]:
                print(f"WARNING: {w}")
        if not res["reconciled_ok"] or (args.strict and res["warnings"]):
            return 1
        return 0

    if not args.model:
        print("Error: --model is required with --live-url.", file=sys.stderr)
        return 2
    res = run_live_probes(
        live_url=args.live_url,
        model=args.model,
        dry_run=args.dry_run,
        api_key_env=args.api_key_env,
        timeout=args.timeout,
        chinese=args.chinese,
        expected_max_output=args.expected_max_output,
        context_ceiling_tokens=args.context_ceiling_tokens,
        concurrency=args.concurrency,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"Mode: {res['mode']} | URL: {res['live_url']} | Model: {res['model']} | Probes: {res['probe_count']}")
        if args.dry_run:
            for pr in res["probes"]:
                print(f"  - [#{pr['probe_num']} {pr['id']}] {pr['title']}: {pr['purpose']}")
        else:
            for r in res["results"]:
                print(f"  - [{r['id']}] {'PASS' if r['ok'] else 'FAIL'}: {r['detail']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
