#!/usr/bin/env python3
"""Comprehensive unit tests for all 7 evaluate-agents Python stdlib CLI scripts."""

from __future__ import annotations

import csv
import importlib.util
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path("/home/antigravity/evaluate-agents-suite/skills/evaluate-agents/scripts")


def _load_module(name: str):
    path = SCRIPTS_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


init_workspace = _load_module("init_workspace")
mde_power = _load_module("mde_power")
trigger_counter = _load_module("trigger_counter")
endpoint_probe = _load_module("endpoint_probe")
paired_stats = _load_module("paired_stats")
judge_calibration = _load_module("judge_calibration")
lint_gate = _load_module("lint_gate")


def _run_cli(script_name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / f"{script_name}.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _ch15_rows() -> list[dict]:
    """Exact Ch15 20 tasks x 3 repeats = 60 runs/arm worked example.

    old: 1-3(0), 4(1), 5(2), 6(0), 7(1), 8(3), 9(2), 10(1), 11-15(3), 16(2), 17(1), 18-20(0) => 28/60
    new: 1-3(3), 4(2), 5(3), 6(1), 7(2), 8(2), 9(1), 10(0), 11-15(3), 16(2), 17(1), 18-20(0) => 38/60
    """
    spec = [
        ("t01", 0, 3, "g1"),
        ("t02", 0, 3, "g1"),
        ("t03", 0, 3, "g1"),
        ("t04", 1, 2, "g1"),
        ("t05", 2, 3, "g1"),
        ("t06", 0, 1, "g2"),
        ("t07", 1, 2, "g2"),
        ("t08", 3, 2, "g2"),
        ("t09", 2, 1, "g2"),
        ("t10", 1, 0, "g2"),
        ("t11", 3, 3, "g1"),
        ("t12", 3, 3, "g1"),
        ("t13", 3, 3, "g1"),
        ("t14", 3, 3, "g1"),
        ("t15", 3, 3, "g1"),
        ("t16", 2, 2, "g2"),
        ("t17", 1, 1, "g2"),
        ("t18", 0, 0, "g2"),
        ("t19", 0, 0, "g2"),
        ("t20", 0, 0, "g2"),
    ]
    rows: list[dict] = []
    for tid, old_c, new_c, sg in spec:
        for r in range(3):
            rows.append(
                {
                    "arm": "old",
                    "task_id": tid,
                    "trial_id": f"{tid}_r{r}",
                    "passed": 1 if r < old_c else 0,
                    "cost": 1.0,
                    "subgroup": sg,
                }
            )
            rows.append(
                {
                    "arm": "new",
                    "task_id": tid,
                    "trial_id": f"{tid}_r{r}",
                    "passed": 1 if r < new_c else 0,
                    "cost": 1.2,
                    "subgroup": sg,
                }
            )
    return rows


class TestCliAndHelp(unittest.TestCase):
    def test_all_seven_scripts_exist_and_help_works(self):
        expected = [
            "init_workspace.py",
            "mde_power.py",
            "trigger_counter.py",
            "endpoint_probe.py",
            "paired_stats.py",
            "judge_calibration.py",
            "lint_gate.py",
        ]
        actual = sorted(p.name for p in SCRIPTS_DIR.glob("*.py"))
        self.assertEqual(actual, sorted(expected))
        for fname in expected:
            proc = _run_cli(fname[:-3], "--help")
            self.assertEqual(proc.returncode, 0, f"--help failed for {fname}: {proc.stderr}")
            self.assertIn("--json", proc.stdout)


class TestInitWorkspace(unittest.TestCase):
    def test_init_workspace_builtin_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / ".eval-workspace"
            no_tpl = Path(tmp) / "empty_templates"
            proc = _run_cli(
                "init_workspace",
                "--dir",
                str(ws),
                "--experiment-id",
                "exp-unit-01",
                "--templates-dir",
                str(no_tpl),
                "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["experiment_id"], "exp-unit-01")
            for d in ("runs", "traces", "analysis", "candidates"):
                self.assertTrue((ws / d).is_dir())
            for f in (
                "STATUS.md",
                "EXPERIMENT_CARD.md",
                "DECISION_CARDS.md",
                "DECISIONS_LOG.jsonl",
                "HANDOFF.md",
                "REPORT.md",
            ):
                self.assertTrue((ws / f).is_file())
            status_txt = (ws / "STATUS.md").read_text(encoding="utf-8")
            self.assertIn("PLANNING", status_txt)
            self.assertIn("run_status: PENDING", status_txt)
            self.assertIn("verification_status: UNVERIFIED", status_txt)
            self.assertIn('reviewer_id: ""', status_txt)

            handoff_txt = (ws / "HANDOFF.md").read_text(encoding="utf-8")
            self.assertIn("## 已核实的事实（附证据路径与行号）", handoff_txt)
            self.assertIn("## 仅推测/尚未核实的说法", handoff_txt)

            report_txt = (ws / "REPORT.md").read_text(encoding="utf-8")
            for idx in range(1, 10):
                self.assertIn(f"## {idx}.", report_txt)

            # DECISIONS_LOG.jsonl must be valid JSONL
            lines = (ws / "DECISIONS_LOG.jsonl").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0])["experiment_id"], "exp-unit-01")

    def test_init_workspace_prefers_external_templates_and_skips_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpl_dir = Path(tmp) / "tpl"
            tpl_dir.mkdir()
            (tpl_dir / "STATUS.md.tmpl").write_text("CUSTOM {{experiment_id}} PLANNING\n", encoding="utf-8")
            ws = Path(tmp) / "ws"
            res1 = init_workspace.init_workspace(ws, experiment_id="exp-ext", templates_dir=tpl_dir)
            self.assertIn("CUSTOM exp-ext PLANNING", (ws / "STATUS.md").read_text(encoding="utf-8"))
            self.assertEqual(res1["template_sources"]["STATUS.md"], str((tpl_dir / "STATUS.md.tmpl").resolve()))
            res2 = init_workspace.init_workspace(ws, experiment_id="exp-2", templates_dir=tpl_dir, force=False)
            self.assertIn("STATUS.md", res2["skipped_files"])


class TestMdePower(unittest.TestCase):
    def test_non_inferiority_90_margin_3pp_paired_vs_unpaired(self):
        # Benchmark from spec: 90% allowing 3pp drop -> unpaired ~1,774 vs paired ~600 (d≈0.07)
        res = mde_power.compute_mde_power(
            mode="non-inferiority",
            design="paired",
            p0=0.90,
            margin=0.03,
            discordant_rate=0.07,
            alpha=0.05,
            power=0.80,
        )
        self.assertTrue(550 <= res["required_tasks_paired"] <= 660, res)
        self.assertTrue(1700 <= res["required_tasks_unpaired_per_arm"] <= 1850, res)
        self.assertGreater(res["paired_savings_ratio"], 2.5)

    def test_ch10_mde_anchors_and_evan_miller_het(self):
        r50 = mde_power.compute_mde_power(tasks=50, repeats=1, discordant_rate=0.15)
        self.assertAlmostEqual(r50["mde_paired"], 0.1535, delta=0.01)
        r100x4 = mde_power.compute_mde_power(tasks=100, repeats=4, discordant_rate=0.15, sigma_het=0.20)
        r400x1 = mde_power.compute_mde_power(tasks=400, repeats=1, discordant_rate=0.15, sigma_het=0.20)
        # More unique tasks beats more repeats when heterogeneity > 0
        self.assertLess(r400x1["mde_paired"], r100x4["mde_paired"])

    def test_small_param_check_and_multi_candidates(self):
        proc = _run_cli(
            "mde_power",
            "--tasks",
            "100",
            "--p0",
            "0.5",
            "--num-candidates",
            "5",
            "--small-param-check",
            "--touch-rate",
            "0.002",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(proc.stdout)
        self.assertAlmostEqual(res["bonferroni_alpha"], 0.01)
        self.assertEqual(res["small_param_check"]["theoretical_max_impact"], 0.002)
        self.assertEqual(res["small_param_check"]["verdict"], "UNMEASURABLE_BY_OVERALL_PASS_RATE")
        self.assertTrue(any("SMALL_PARAM_WARNING" in w for w in res["warnings"]))

    def test_grader_dilution_winnability_rule_of_three_and_bisect(self):
        res = mde_power.compute_mde_power(
            p0=0.55,
            delta=0.05,
            grader_tpr=0.70,
            grader_fpr=0.10,
            old_fail_count=4,
            zero_events_n=300,
            bisect_commits=128,
            bisect_step_acc=0.80,
        )
        gd = res["grader_dilution"]
        self.assertAlmostEqual(gd["obs_pA"], 0.43, places=4)
        self.assertAlmostEqual(gd["obs_pB"], 0.46, places=4)
        self.assertAlmostEqual(gd["sample_size_inflation_factor"], 2.7778, places=3)
        self.assertFalse(res["paired_winnability"]["feasible"])
        self.assertAlmostEqual(res["zero_events_upper_bound"]["rule_of_three_95_upper"], 0.01, places=5)
        self.assertAlmostEqual(res["bisect_warning"]["end_to_end_accuracy"], 0.80 ** 7, places=4)


class TestTriggerCounter(unittest.TestCase):
    def test_low_trigger_emits_noise_warning_and_fork_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "traces.jsonl"
            lines = []
            for t in range(30):
                for tr in range(3):
                    steps = [{"step_index": 0, "role": "assistant", "content": "normal work"}]
                    if t == 7 and tr == 1:
                        steps.append({"step_index": 4, "event": "auto_compact", "content": "context compacted"})
                    lines.append(
                        json.dumps({"task_id": f"task_{t}", "trial_id": f"r{tr}", "steps": steps})
                    )
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            proc = _run_cli("trigger_counter", str(p), "--component", "compaction", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            self.assertEqual(res["total_runs"], 90)
            self.assertEqual(res["touched_tasks"], 1)
            self.assertEqual(res["total_triggers"], 1)
            self.assertTrue(res["noise_warning"])
            self.assertTrue(any("NOISE_WARNING" in w for w in res["warnings"]))
            self.assertEqual(len(res["fork_candidates"]), 1)
            self.assertEqual(res["fork_candidates"][0]["task_id"], "task_7")
            self.assertEqual(res["fork_candidates"][0]["trial_id"], "r1")
            self.assertEqual(res["fork_candidates"][0]["step_index"], 4)

            strict_proc = _run_cli("trigger_counter", str(p), "--component", "compaction", "--strict")
            self.assertEqual(strict_proc.returncode, 2)

    def test_high_trigger_no_noise_warning_and_custom_pattern(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "atif_dir"
            d.mkdir()
            for t in range(12):
                (d / f"task_{t}__r0.json").write_text(
                    json.dumps(
                        {
                            "task_id": f"task_{t}",
                            "session_id": f"s_{t}",
                            "steps": [{"step_index": 2, "tool_name": "lookup_skill", "content": "MY_EVENT"}],
                        }
                    ),
                    encoding="utf-8",
                )
            res = trigger_counter.scan_triggers([str(d)], component="skill")
            self.assertFalse(res["noise_warning"])
            self.assertEqual(res["touched_tasks"], 12)
            self.assertAlmostEqual(res["task_touch_rate"], 1.0)
            res_pat = trigger_counter.scan_triggers([str(d)], pattern="MY_EVENT")
            self.assertEqual(res_pat["total_triggers"], 12)


class TestEndpointProbe(unittest.TestCase):
    def test_audit_runs_catches_all_anomalies_and_reconciles(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "runs.jsonl"
            records = [
                # Baseline separated in earlier hour
                {"arm": "baseline", "task_id": "t1", "passed": 1, "requested_model": "m-v1", "model": "m-v1", "stop_reason": "stop", "reasoning_tokens": 500, "tool_call_count": 2, "tool_result_count": 2, "timestamp": "2026-12-26T01:00:00Z"},
                {"arm": "baseline", "task_id": "t2", "passed": 0, "requested_model": "m-v1", "model": "m-v1", "stop_reason": "length", "reasoning_tokens": 520, "tool_calls": [{"arguments": "{bad"}], "tool_result_count": 0, "timestamp": "2026-12-26T01:05:00Z"},
                {"arm": "baseline", "task_id": "t3", "outcome": "infra_error", "error": "timeout 504", "timestamp": "2026-12-26T01:10:00Z"},
                # Candidate separated in much later hour + silent model swap + reasoning drop + HTTP 200 refusal
                {"arm": "candidate", "task_id": "t1", "passed": 1, "requested_model": "m-v1", "model": "m-v1-mini", "stop_reason": "stop", "reasoning_tokens": 50, "timestamp": "2026-12-26T05:00:00Z"},
                {"arm": "candidate", "task_id": "t2", "passed": 0, "requested_model": "m-v1", "model": "m-v1-mini", "stop_reason": "refusal", "http_status": 200, "reasoning_tokens": None, "timestamp": "2026-12-26T05:05:00Z"},
                {"arm": "candidate", "task_id": "t3", "outcome": "unparseable", "timestamp": "2026-12-26T05:10:00Z"},
            ]
            f.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
            proc = _run_cli("endpoint_probe", "--audit-runs", str(f), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            self.assertTrue(res["reconciled_ok"])
            self.assertEqual(res["dispatched"], 6)
            self.assertEqual(res["valid"], 4)
            self.assertEqual(res["infra_error"], 1)
            self.assertEqual(res["unparseable"], 1)
            self.assertAlmostEqual(res["mean_valid_only"], 0.5, places=4)
            self.assertAlmostEqual(res["mean_invalid_as_zero"], 2 / 6, places=4)
            self.assertTrue(any("MULTI_MODEL_DETECTED" in w for w in res["warnings"]))
            self.assertTrue(any("MODEL_ROUTE_MISMATCH" in w for w in res["warnings"]))
            self.assertTrue(any("TRUNCATION_WARNING" in w for w in res["warnings"]))
            self.assertTrue(any("REFUSAL_HTTP200" in w for w in res["warnings"]))
            self.assertTrue(any("TOOL_PARSE_WARNING" in w for w in res["warnings"]))
            self.assertTrue(any("REASONING_DROP_WARNING" in w for w in res["warnings"]))
            self.assertTrue(any("INTERLEAVING_WARNING" in w for w in res["warnings"]))

    def test_live_probe_dry_run_and_validators(self):
        proc = _run_cli(
            "endpoint_probe",
            "--live-url",
            "https://example.invalid/v1/chat/completions",
            "--model",
            "test-model",
            "--dry-run",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(proc.stdout)
        self.assertEqual(res["probe_count"], 8)
        probes = {p["id"]: p for p in endpoint_probe.build_probes("test-model")}
        self.assertTrue(
            endpoint_probe.validate_probe_response(
                "model_identity", {"model": "test-model", "choices": [{"message": {"content": "PING"}, "finish_reason": "stop"}]}, probes["model_identity"]["expected"]
            )["ok"]
        )
        self.assertFalse(
            endpoint_probe.validate_probe_response(
                "model_identity", {"model": "wrong-model", "choices": [{"message": {"content": "PING"}, "finish_reason": "stop"}]}, probes["model_identity"]["expected"]
            )["ok"]
        )
        tool_resp = {
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "tool_calls": [
                            {"function": {"name": "write_snippet", "arguments": json.dumps(probes["multi_arg_tool_call"]["expected"]["arguments"])}}
                        ]
                    },
                }
            ]
        }
        self.assertTrue(
            endpoint_probe.validate_probe_response("multi_arg_tool_call", tool_resp, probes["multi_arg_tool_call"]["expected"])["ok"]
        )
        self.assertTrue(
            endpoint_probe.validate_probe_response("invalid_param_rejection", {}, probes["invalid_param_rejection"]["expected"], http_status=400)["ok"]
        )
        self.assertFalse(
            endpoint_probe.validate_probe_response("invalid_param_rejection", {}, probes["invalid_param_rejection"]["expected"], http_status=200)["ok"]
        )


class TestPairedStats(unittest.TestCase):
    def test_ch15_worked_example_exact_regression(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "ch15.jsonl"
            f.write_text("\n".join(json.dumps(r) for r in _ch15_rows()) + "\n", encoding="utf-8")
            proc = _run_cli("paired_stats", "--input", str(f), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            # Must use n_tasks == 20, NEVER 60!
            self.assertEqual(res["n_tasks"], 20)
            self.assertEqual(res["n_trials_baseline"], 60)
            self.assertEqual(res["n_trials_candidate"], 60)
            self.assertAlmostEqual(res["mean_baseline"], 28 / 60, places=4)
            self.assertAlmostEqual(res["mean_candidate"], 38 / 60, places=4)
            self.assertAlmostEqual(res["mean_diff"], 10 / 60, places=4)
            self.assertAlmostEqual(res["sd_diff"], 0.4118, delta=0.002)
            self.assertAlmostEqual(res["se_diff"], 0.0921, delta=0.002)
            self.assertAlmostEqual(res["t_critical_95"], 2.0930, delta=0.002)
            lo, hi = res["ci95_t"]
            self.assertAlmostEqual(lo, -0.0261, delta=0.003)
            self.assertAlmostEqual(hi, 0.3594, delta=0.003)
            self.assertLess(lo, 0.0)
            self.assertGreater(hi, 0.0)
            self.assertEqual(res["verdict"], "INCONCLUSIVE")
            self.assertAlmostEqual(res["drop_top3_influential"]["mean_diff_drop_top3"], 1 / 51, delta=0.002)
            self.assertEqual(res["flips"]["only_candidate_pass_count"], 7)
            self.assertEqual(res["flips"]["only_baseline_pass_count"], 3)
            self.assertAlmostEqual(res["flips"]["sign_flip_p"], 0.13, delta=0.02)
            self.assertIn("g1", res["subgroups"])
            self.assertIn("g2", res["subgroups"])

            # Gate exit code must be non-zero for INCONCLUSIVE
            gate_proc = _run_cli("paired_stats", "--input", str(f), "--gate-exit-code")
            self.assertNotEqual(gate_proc.returncode, 0)

    def test_aa_self_comparison_zero_false_positive(self):
        rows = []
        for i in range(30):
            p = 1 if i % 2 == 0 else 0
            rows.append({"arm": "baseline", "task_id": f"t{i}", "trial_id": "0", "passed": p, "cost": 1.0})
            rows.append({"arm": "candidate", "task_id": f"t{i}", "trial_id": "0", "passed": p, "cost": 1.0})
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "aa.csv"
            with f.open("w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=["arm", "task_id", "trial_id", "passed", "cost"])
                w.writeheader()
                w.writerows(rows)
            res = paired_stats.analyze_file(str(f))
            self.assertEqual(res["mean_diff"], 0.0)
            self.assertNotEqual(res["verdict"], "SUPERIOR")
            self.assertEqual(res["verdict"], "INCONCLUSIVE")
            self.assertEqual(res["flips"]["only_candidate_pass_count"], 0)
            self.assertEqual(res["flips"]["only_baseline_pass_count"], 0)

    def test_exact_sign_test_p_values(self):
        self.assertAlmostEqual(paired_stats.sign_test_pvalue(6, 0), 0.03125, places=6)
        self.assertLess(paired_stats.sign_test_pvalue(6, 0), 0.05)
        self.assertAlmostEqual(paired_stats.sign_test_pvalue(8, 1), 0.0390625, places=6)
        self.assertLess(paired_stats.sign_test_pvalue(8, 1), 0.05)
        self.assertAlmostEqual(paired_stats.sign_test_pvalue(9, 2), 0.0654296875, places=6)
        self.assertGreater(paired_stats.sign_test_pvalue(9, 2), 0.05)
        # Fisher check from spec: 5/5 vs 3/5 -> ~0.444, 5/5 vs 1/5 -> ~0.048
        self.assertAlmostEqual(paired_stats.fisher_exact_two_sided(5, 0, 3, 2), 0.4444, delta=0.01)
        self.assertAlmostEqual(paired_stats.fisher_exact_two_sided(5, 0, 1, 4), 0.0476, delta=0.01)

    def test_cost_including_failures_and_pass_at_k_vs_pass_hat_k(self):
        # Single task with n=3, c=2 -> pass@2 = 1 - C(1,2)/C(3,2) = 1.0
        # pass^2 plugin = (2/3)^2 = 4/9 = 0.444444; pass^2 unbiased = C(2,2)/C(3,2) = 1/3 = 0.333333
        # Costs: 2 solved @ $1.0 + 1 failed @ $4.0 => total $6.0 / 2 solved = $3.0/solved (NOT $1.0!)
        rows = [
            {"arm": "baseline", "task_id": "t1", "trial_id": "0", "passed": 1, "cost": 2.0},
            {"arm": "baseline", "task_id": "t1", "trial_id": "1", "passed": 0, "cost": 2.0},
            {"arm": "baseline", "task_id": "t1", "trial_id": "2", "passed": 0, "cost": 2.0},
            {"arm": "candidate", "task_id": "t1", "trial_id": "0", "passed": 1, "cost": 1.0},
            {"arm": "candidate", "task_id": "t1", "trial_id": "1", "passed": 1, "cost": 1.0},
            {"arm": "candidate", "task_id": "t1", "trial_id": "2", "passed": 0, "cost": 4.0},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "cost.json"
            f.write_text(json.dumps(rows), encoding="utf-8")
            res = paired_stats.analyze_file(str(f), k=2)
            self.assertAlmostEqual(res["cost"]["baseline"]["cost_per_solved_task"], 6.0, places=4)
            self.assertAlmostEqual(res["cost"]["candidate"]["cost_per_solved_task"], 3.0, places=4)
            self.assertAlmostEqual(res["cost"]["same_task_solved_cost_ratio"]["mean_per_task_ratio"], 0.5, places=4)
            self.assertAlmostEqual(res["stability"]["candidate"]["pass_at_k"], 1.0, places=5)
            self.assertAlmostEqual(res["stability"]["candidate"]["pass_hat_k_plugin"], 4 / 9, places=5)
            self.assertAlmostEqual(res["stability"]["candidate"]["pass_hat_k_unbiased"], 1 / 3, places=5)

    def test_placebo_fork_deduction_safety_veto_and_four_arm(self):
        rows = []
        # 10 fork tasks: baseline=0 on all; candidate=1 on 6; placebo=1 on 3 (30% self-heal!)
        for i in range(10):
            rows.append({"arm": "no_skill", "task_id": f"t{i}", "trial_id": "0", "passed": 0})
            rows.append({"arm": "old", "task_id": f"t{i}", "trial_id": "0", "passed": 0})
            rows.append({"arm": "old_dup", "task_id": f"t{i}", "trial_id": "0", "passed": 1 if i < 2 else 0})
            rows.append({"arm": "new", "task_id": f"t{i}", "trial_id": "0", "passed": 1 if i < 6 else 0, "safety_gate_Triggered": (i == 0)})
            rows.append({"arm": "placebo", "task_id": f"t{i}", "trial_id": "0", "passed": 1 if i < 3 else 0, "is_placebo_fork": True})
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "fork.jsonl"
            f.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            res = paired_stats.analyze_file(str(f))
            self.assertEqual(res["verdict"], "REJECT_SAFETY_GATE")
            self.assertAlmostEqual(res["placebo_fork"]["candidate_recovery_minus_break"], 0.6, places=4)
            self.assertAlmostEqual(res["placebo_fork"]["placebo_recovery_minus_break"], 0.3, places=4)
            self.assertAlmostEqual(res["placebo_fork"]["net_after_placebo"], 0.3, places=4)
            self.assertIn("noise_aa_old_dup_vs_old", res["auxiliary_arm_comparisons"])
            self.assertIn("new_vs_no_skill", res["auxiliary_arm_comparisons"])


class TestJudgeCalibration(unittest.TestCase):
    def test_rogan_gladen_math_and_joint_bootstrap(self):
        # Construct 200 calibration rows: 100 human pos (35 TP, 65 FN => sens=0.35)
        # 100 human neg (98 TN, 2 FP => spec=0.98, fpr=0.02)
        cal = (
            [{"human": 1, "judge": 1}] * 35
            + [{"human": 1, "judge": 0}] * 65
            + [{"human": 0, "judge": 0}] * 98
            + [{"human": 0, "judge": 1}] * 2
        )
        res = judge_calibration.calibrate_judge(cal, observed_rate=0.10, eval_n=1000, n_boot=500, seed=42)
        self.assertAlmostEqual(res["sensitivity"], 0.35, places=4)
        self.assertAlmostEqual(res["specificity"], 0.98, places=4)
        self.assertAlmostEqual(res["fpr"], 0.02, places=4)
        self.assertAlmostEqual(res["fnr"], 0.65, places=4)
        self.assertAlmostEqual(res["youden_j"], 0.33, places=4)
        # (0.10 - 0.02) / (0.35 - 0.02) = 0.08 / 0.33 = 0.242424
        self.assertAlmostEqual(res["rogan_gladen"]["corrected_rate"], 0.08 / 0.33, places=4)
        self.assertFalse(res["noisy_judge_warning"])
        self.assertIsNotNone(res["rogan_gladen"]["joint_bootstrap_ci95"])
        self.assertTrue(res["rogan_gladen"]["lower_bound_warning"])  # sens=0.35 < 0.80

    def test_noisy_judge_warning_and_dual_order_flips(self):
        # Low Youden J (sens=0.60, spec=0.55 => J=0.15 <= 0.20) + small n (<50)
        cal = (
            [{"human": 1, "judge_order1": "A", "judge_order2": "B"}] * 6
            + [{"human": 1, "judge_order1": "B", "judge_order2": "A"}] * 4
            + [{"human": 0, "judge_order1": "B", "judge_order2": "A"}] * 6
            + [{"human": 0, "judge_order1": "A", "judge_order2": "A"}] * 4  # Position flip!
            + [{"human": 1, "judge_order1": "", "judge_order2": "B"}]  # Unknown!
        )
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "cal.jsonl"
            f.write_text("\n".join(json.dumps(r) for r in cal) + "\n", encoding="utf-8")
            proc = _run_cli("judge_calibration", "--calibration", str(f), "--order2-swapped", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            self.assertTrue(res["noisy_judge_warning"])
            self.assertTrue(any("裁判噪声过大，校正不如直接报告人工抽样分" in w for w in res["warnings"]))
            self.assertEqual(res["dual_order"]["position_flip_count"], 4)
            self.assertEqual(res["dual_order"]["auto_tie_count"], 4)
            self.assertGreaterEqual(res["n_unknown"], 1)


class TestLintGate(unittest.TestCase):
    def _build_valid_skill_pack(self, root: Path) -> None:
        (root / "playbooks").mkdir(parents=True)
        (root / "packs").mkdir(parents=True)
        (root / "registries").mkdir(parents=True)
        (root / "governance").mkdir(parents=True)
        (root / "references").mkdir(parents=True)
        (root / "SKILL.md").write_text(
            "# evaluate-agents\nSee [pb](./playbooks/01-frame.md) and [pack](./packs/compaction.md).\n",
            encoding="utf-8",
        )
        (root / "playbooks" / "01-frame.md").write_text(
            "# Playbook 01\n只写抽象规则，不写模型版本。\n\n> **历史案例**：某实验中 gpt-5.1 与 opus-4.5 表现不同。\n",
            encoding="utf-8",
        )
        (root / "references" / "principles-index.md").write_text(
            "# Principles\n通用原则不包含具体模型型号。\n",
            encoding="utf-8",
        )
        (root / "packs" / "compaction.md").write_text(
            "## 3. 已定规则卡\n### [R-01] 触发率门槛\n- 适用条件：长轨迹\n- 证据等级：乙\n- 怎么查：运行 trigger_counter.py\n- 退休条件：上下文无限大时\n",
            encoding="utf-8",
        )
        (root / "registries" / "benchmarks.yaml").write_text(
            'last_verified: "2026-12-26"\nitems:\n  - name: demo\n    status: active\n',
            encoding="utf-8",
        )
        (root / "governance" / "redirects.yaml").write_text(
            'last_updated: "2026-12-26"\nredirects: []\n',
            encoding="utf-8",
        )

    def test_self_check_passes_valid_and_catches_violations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "evaluate-agents"
            self._build_valid_skill_pack(root)
            ok_proc = _run_cli("lint_gate", "--self-check", "--skill-root", str(root), "--json")
            self.assertEqual(ok_proc.returncode, 0, ok_proc.stdout + ok_proc.stderr)
            self.assertTrue(json.loads(ok_proc.stdout)["ok"])

            # Introduce violations:
            # 1) SKILL.md > 8000 bytes + bad link + escaping link + depth 2 link
            (root / "deep" / "sub").mkdir(parents=True)
            (root / "deep" / "sub" / "x.md").write_text("hi\n", encoding="utf-8")
            (root / "SKILL.md").write_text(
                "# big\n[miss](./playbooks/missing.md)\n[esc](../other/x.md)\n[deep](./deep/sub/x.md)\n" + ("a" * 8200),
                encoding="utf-8",
            )
            # 2) Playbook non-quote model version + personal path
            (root / "playbooks" / "01-frame.md").write_text(
                "Rule: always run gpt-5.2 at /Users/alice/evals.\n", encoding="utf-8"
            )
            # 3) Pack card missing metadata
            (root / "packs" / "compaction.md").write_text("### [R-02] Incomplete card\nJust text.\n", encoding="utf-8")
            # 4) Registry missing date & bad YAML
            (root / "registries" / "benchmarks.yaml").write_text("bad: 'unclosed\n", encoding="utf-8")
            (root / "governance" / "redirects.yaml").write_text("redirects: []\n", encoding="utf-8")

            bad_proc = _run_cli("lint_gate", "--self-check", "--skill-root", str(root), "--json")
            self.assertNotEqual(bad_proc.returncode, 0)
            rules = {i["rule"] for i in json.loads(bad_proc.stdout)["issues"]}
            for expected_rule in (
                "skill_md_size",
                "broken_relative_link",
                "link_escapes_skill_root",
                "skill_md_link_depth",
                "hardcoded_model_version",
                "hardcoded_personal_path",
                "pack_card_metadata",
                "yaml_syntax",
                "yaml_missing_freshness_date",
            ):
                self.assertIn(expected_rule, rules)

    def test_workspace_gate_positive_and_negative(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            init_workspace.init_workspace(ws, experiment_id="exp-gate-01")
            # Default freshly initialized workspace MUST fail (unfilled placeholders!)
            bad_init = _run_cli("lint_gate", "--workspace", str(ws), "--json")
            self.assertNotEqual(bad_init.returncode, 0)

            # Populate valid completed & verified workspace
            (ws / "EXPERIMENT_CARD.md").write_text(
                "# EXPERIMENT_CARD\n- experiment_id: exp-gate-01\n- preregistered_at: 2026-12-26T00:00:00Z\n"
                "- hypothesis: compare paired arms on 40 tasks with margin 0.03 and safety gate zero.\n"
                "- dataset_checksum: sha256:abc123\n- image_digest: sha256:def456\n",
                encoding="utf-8",
            )
            (ws / "runs" / "trial.jsonl").write_text(
                json.dumps({"task_id": "t1", "timestamp": "2026-12-26T01:00:00Z", "passed": 1}) + "\n",
                encoding="utf-8",
            )
            report_ok = "\n\n".join(
                [
                    "# REPORT",
                    "## 1. 一句话结论\nINCONCLUSIVE：差值 +0.02，95% CI [-0.03, +0.07]，未越过界值。",
                    "## 2. 实验条件\n版本已锁定，model 一致，时段穿插良好。",
                    "## 3. 判分核验\n审题七对照完成，阳性金丝雀检出 100%。",
                    "## 4. 主结果表\n涨 5 题跌 3 题打平 12 题，去极值 3 题后 +0.005。",
                    "## 5. 坏消息与退化明细\nt08、t09、t10 变坏，首处错误为遗漏边界校验。",
                    "## 6. 替人做的决定与口径变更\n无偏离预登记，超时与题单全程锁定。",
                    "## 7. 花费、耗时与稳定性\n单次成功总花费基线 1.2 元、候选 1.4 元。",
                    "## 8. 仅推测/尚未核实的说法\n尚未测长程多轮工具任务，业内未定论边界已注明。",
                    "## 9. 可复现证据索引\n详见 analysis/paired_stats.json 与 runs/trial.jsonl。",
                ]
            )
            (ws / "REPORT.md").write_text(report_ok, encoding="utf-8")
            (ws / "analysis" / "verification.md").write_text(
                "# Independent Verification\nAll numbers matched runs/trial.jsonl.\n", encoding="utf-8"
            )
            (ws / "STATUS.md").write_text(
                "run_status: DONE\nverification_status: VERIFIED\nreviewer_id: reviewer-alpha\nverification_record: analysis/verification.md\n",
                encoding="utf-8",
            )
            ok_proc = _run_cli("lint_gate", "--workspace", str(ws), "--json")
            self.assertEqual(ok_proc.returncode, 0, ok_proc.stdout)

            # Now inject: empty section 5, bare "没有显著差异", late prereg, missing reviewer_id
            (ws / "REPORT.md").write_text(
                report_ok.replace(
                    "t08、t09、t10 变坏，首处错误为遗漏边界校验。", ""
                )
                + "\n\n两组没有显著差异，因此可以上线。\n",
                encoding="utf-8",
            )
            (ws / "EXPERIMENT_CARD.md").write_text(
                (ws / "EXPERIMENT_CARD.md").read_text(encoding="utf-8").replace(
                    "2026-12-26T00:00:00Z", "2026-12-26T05:00:00Z"
                ),
                encoding="utf-8",
            )
            (ws / "analysis" / "verification.md").unlink()
            (ws / "STATUS.md").write_text(
                'run_status: DONE\nverification_status: VERIFIED\nreviewer_id: ""\n', encoding="utf-8"
            )
            fail_proc = _run_cli("lint_gate", "--workspace", str(ws), "--json")
            self.assertNotEqual(fail_proc.returncode, 0)
            rules = {i["rule"] for i in json.loads(fail_proc.stdout)["issues"]}
            self.assertIn("report_section_5_empty", rules)
            self.assertIn("bare_no_significant_difference", rules)
            self.assertIn("preregistration_after_run", rules)
            self.assertIn("verified_without_reviewer", rules)
            self.assertIn("verified_without_record", rules)


if __name__ == "__main__":
    unittest.main()
