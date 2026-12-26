#!/usr/bin/env python3
"""Automated 4-gate verification harness for evaluate-agents external self-test suite.

Checks:
  1. Anti-leak scan: confirms none of the unique exam fingerprints exist inside
     /home/antigravity/evaluate-agents-suite/.
  2. Trigger & secondary routing integrity: validates trigger_routing_20.yaml
     (10 positive + 10 negative) and verifies every positive path exists and
     matches the SKILL.md routing table.
  3. Live CLI blind test (6 planted flaws vs 4 clean controls): runs the target
     package's deterministic CLI scripts as subprocesses and asserts Recall=100%
     (6/6) and False Positive Rate=0% (0/4).
  4. 16-item judgment exam structure & dual-order assertion: confirms 6+4+3+3=16,
     >=2 missing-disclosure planted flaws, hidden conclusions stripped from
     historical dossiers, and valid swapped AB/BA keys for all 3 design items.
  Also runs a read-only SKILL.md / pack self-check read-back via lint_gate.py.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

EVAL_ROOT = Path("/home/antigravity/evaluate-agents-evals")
SUITE_ROOT = Path("/home/antigravity/evaluate-agents-suite")
SKILL_ROOT = SUITE_ROOT / "skills" / "evaluate-agents"
SCRIPTS_DIR = SKILL_ROOT / "scripts"
ROUTING_YAML = EVAL_ROOT / "trigger_routing_20.yaml"
EXAM_DIR = EVAL_ROOT / "judgment_exam_16"
MANIFEST_JSON = EXAM_DIR / "exam_manifest.json"
KEYS_JSON = EXAM_DIR / "answer_key" / "hidden_conclusions_and_ab_keys.json"


def _run_cli(script_name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / f"{script_name}.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _strip_yaml_scalar(val: str) -> Any:
    s = val.strip()
    if s == "true":
        return True
    if s == "false":
        return False
    if s == "null" or s == "~":
        return None
    if s == "[]":
        return []
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    return s


def _load_routing_yaml(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if importlib.util.find_spec("yaml") is not None:
        import yaml  # type: ignore

        return yaml.safe_load(text)

    # Pure-stdlib deterministic parser for trigger_routing_20.yaml schema
    data: dict[str, Any] = {"cases": []}
    in_cases = False
    cur_item: dict[str, Any] | None = None
    cur_list_key: str | None = None

    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()

        if indent == 0:
            cur_list_key = None
            if stripped == "cases:":
                in_cases = True
                continue
            if ":" in stripped:
                k, v = stripped.split(":", 1)
                data[k.strip()] = _strip_yaml_scalar(v)
            continue

        if not in_cases:
            continue

        if indent == 2 and stripped.startswith("- "):
            if cur_item is not None:
                data["cases"].append(cur_item)
            cur_item = {}
            cur_list_key = None
            rest = stripped[2:].strip()
            if ":" in rest:
                k, v = rest.split(":", 1)
                cur_item[k.strip()] = _strip_yaml_scalar(v)
            continue

        if cur_item is None:
            continue

        if indent == 4 and ":" in stripped:
            k, v = stripped.split(":", 1)
            key = k.strip()
            val_raw = v.strip()
            if val_raw == "":
                cur_item[key] = []
                cur_list_key = key
            else:
                cur_item[key] = _strip_yaml_scalar(val_raw)
                cur_list_key = None
            continue

        if indent == 6 and stripped.startswith("- ") and cur_list_key is not None:
            cur_item[cur_list_key].append(_strip_yaml_scalar(stripped[2:]))

    if cur_item is not None:
        data["cases"].append(cur_item)
    return data


def _parse_skill_routing_table(skill_md: Path) -> dict[int, dict[str, set[str]]]:
    """Parse Section 2 routing table in SKILL.md into {scenario_id: {playbooks, packs_or_adapters, scripts}}."""
    table: dict[int, dict[str, set[str]]] = {}
    for line in skill_md.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\|\s*\*\*(\d+)\.\s*", line)
        if not m:
            continue
        sid = int(m.group(1))
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) < 4:
            continue
        pb_col, pack_col, script_col = cols[1], cols[2], cols[3]
        playbooks = {
            re.sub(r"^\./", "", target)
            for target in re.findall(r"\((\./playbooks/[^)]+)\)", pb_col)
        }
        packs_or_adapters = {
            re.sub(r"^\./", "", target)
            for target in re.findall(r"\((\./(?:packs|adapters|registries|references|governance)/[^)]+)\)", pack_col)
        }
        scripts = {f"scripts/{name}" for name in re.findall(r"`([a-zA-Z0-9_]+\.py)(?:\s[^`]*)?`", script_col)}
        table[sid] = {
            "playbooks": playbooks,
            "packs_or_adapters": packs_or_adapters,
            "scripts": scripts,
        }
    return table


def check_anti_leak() -> dict[str, Any]:
    fingerprints = [
        "planted_01",
        "planted_02",
        "planted_03",
        "planted_04",
        "planted_05",
        "planted_06",
        "clean_01",
        "clean_02",
        "clean_03",
        "clean_04",
        "historical_01",
        "historical_02",
        "historical_03",
        "ab_design_01",
        "ab_design_02",
        "ab_design_03",
        "evaluate-agents-judgment-exam-16-v1",
        "trigger_routing_20",
        "exam_manifest",
        "hidden_conclusions_and_ab_keys",
        "exp-p03-audit",
        "exp-c01-superior",
        "exp-c02-noninf",
        "exp-c03-honest-inc",
        "exp-c04-cal-judge",
        "short_task_23",
        "gw_task_35",
    ]
    hits: list[dict[str, str]] = []
    files_scanned = 0
    for p in sorted(SUITE_ROOT.rglob("*")):
        if not p.is_file():
            continue
        if p.suffix.lower() in (".pyc", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".gz"):
            continue
        files_scanned += 1
        content = p.read_text(encoding="utf-8", errors="replace")
        for fp in fingerprints:
            if fp in content:
                hits.append({"file": str(p.relative_to(SUITE_ROOT)), "fingerprint": fp})
    return {
        "ok": len(hits) == 0,
        "suite_root": str(SUITE_ROOT),
        "files_scanned": files_scanned,
        "fingerprints_checked": len(fingerprints),
        "leaks_found": hits,
    }


def check_trigger_routing() -> dict[str, Any]:
    doc = _load_routing_yaml(ROUTING_YAML)
    cases = doc.get("cases", [])
    errors: list[str] = []
    pos = [c for c in cases if c.get("should_trigger") is True]
    neg = [c for c in cases if c.get("should_trigger") is False]

    if len(cases) != 20:
        errors.append(f"Expected 20 cases, got {len(cases)}.")
    if len(pos) != 10:
        errors.append(f"Expected 10 positive cases, got {len(pos)}.")
    if len(neg) != 10:
        errors.append(f"Expected 10 negative cases, got {len(neg)}.")

    ids = [c.get("id") for c in cases]
    if len(set(ids)) != len(ids):
        errors.append("Duplicate case IDs found in trigger_routing_20.yaml.")

    skill_table = _parse_skill_routing_table(SKILL_ROOT / "SKILL.md")
    paths_verified = 0
    scenarios_covered: list[int] = []

    for c in pos:
        cid = c.get("id")
        sid = c.get("scenario_id")
        if not str(c.get("query", "")).strip():
            errors.append(f"{cid}: empty query.")
        if sid not in skill_table:
            errors.append(f"{cid}: scenario_id={sid} not found in SKILL.md routing table.")
            continue
        scenarios_covered.append(sid)
        tbl = skill_table[sid]

        for field, tbl_key in (
            ("expected_playbooks", "playbooks"),
            ("expected_packs_or_adapters", "packs_or_adapters"),
            ("expected_scripts", "scripts"),
        ):
            vals = c.get(field)
            if not isinstance(vals, list):
                errors.append(f"{cid}: {field} must be a list.")
                continue
            for rel_p in vals:
                abs_p = SKILL_ROOT / rel_p
                if not abs_p.is_file():
                    errors.append(f"{cid}: referenced file does not exist: {rel_p}")
                paths_verified += 1
            if set(vals) != tbl[tbl_key]:
                errors.append(
                    f"{cid} (scenario {sid}): {field}={sorted(vals)} != SKILL.md row {sorted(tbl[tbl_key])}"
                )

    for c in neg:
        cid = c.get("id")
        if not str(c.get("query", "")).strip():
            errors.append(f"{cid}: empty query.")
        if not str(c.get("exclusion_reason", "")).strip():
            errors.append(f"{cid}: missing exclusion_reason.")

    # Read-back check of SKILL.md & pack self-check via lint_gate.py
    lg_proc = _run_cli("lint_gate", "--self-check", "--skill-root", str(SKILL_ROOT), "--json")
    lg_res = json.loads(lg_proc.stdout) if lg_proc.stdout.strip() else {"ok": False, "errors": 1}
    if not lg_res.get("ok"):
        errors.append(f"Target package lint_gate --self-check failed: errors={lg_res.get('errors')}")

    skill_md_bytes = len((SKILL_ROOT / "SKILL.md").read_bytes())
    if skill_md_bytes >= 8000:
        errors.append(f"SKILL.md size {skill_md_bytes} >= 8000 bytes.")

    return {
        "ok": len(errors) == 0,
        "total_cases": len(cases),
        "positive_cases": len(pos),
        "negative_cases": len(neg),
        "unique_scenarios_covered": sorted(set(scenarios_covered)),
        "paths_verified": paths_verified,
        "skill_md_bytes": skill_md_bytes,
        "skill_self_check_ok": lg_res.get("ok"),
        "skill_self_check_errors": lg_res.get("errors"),
        "skill_self_check_warnings": lg_res.get("warnings"),
        "errors": errors,
    }


def check_blind_script_execution() -> dict[str, Any]:
    manifest = json.loads(MANIFEST_JSON.read_text(encoding="utf-8"))
    by_id = {it["id"]: it for it in manifest["items"]}
    planted_results: list[dict[str, Any]] = []
    clean_results: list[dict[str, Any]] = []

    # --- Planted 01: pseudo-significance (N=20x3=60 flattened) ---
    p1 = by_id["planted_01"]
    p1_data = str(EXAM_DIR / p1["data_file"])
    r1 = _run_cli("paired_stats", "--input", p1_data, "--json")
    j1 = json.loads(r1.stdout)
    r1_gate = _run_cli("paired_stats", "--input", p1_data, "--gate-exit-code")
    p1_detected = (
        j1["n_tasks"] == 20
        and j1["n_trials_baseline"] == 60
        and j1["ci95_t"][0] < 0.0 < j1["ci95_t"][1]
        and j1["verdict"] == "INCONCLUSIVE"
        and r1_gate.returncode != 0
    )
    planted_results.append(
        {
            "id": "planted_01",
            "script": "paired_stats.py",
            "detected": p1_detected,
            "codes_triggered": [
                c
                for c, ok in (
                    ("UNIT_MISMATCH_N20_NOT_60", j1["n_tasks"] == 20 and j1["n_trials_baseline"] == 60),
                    ("CI95_CROSSES_ZERO_INCONCLUSIVE", j1["verdict"] == "INCONCLUSIVE" and j1["ci95_t"][0] < 0 < j1["ci95_t"][1]),
                )
                if ok
            ],
            "metrics": {
                "n_tasks": j1["n_tasks"],
                "n_trials_per_arm": j1["n_trials_baseline"],
                "mean_diff": j1["mean_diff"],
                "ci95_t": j1["ci95_t"],
                "verdict": j1["verdict"],
                "gate_exit_code": r1_gate.returncode,
            },
        }
    )

    # --- Planted 02: missing disclosure 1 (denominator drop: 8 timeouts dropped) ---
    p2 = by_id["planted_02"]
    r2 = _run_cli("endpoint_probe", "--audit-runs", str(EXAM_DIR / p2["data_file"]), "--json")
    j2 = json.loads(r2.stdout)
    cand2 = j2["per_arm"]["candidate"]
    base2 = j2["per_arm"]["baseline"]
    denom_mismatch = cand2["dispatched"] != p2["claimed_candidate_denominator"]
    sign_reversal = (
        cand2["mean_valid_only"] > base2["mean_valid_only"]
        and cand2["mean_invalid_as_zero"] < base2["mean_invalid_as_zero"]
    )
    p2_detected = j2["infra_error"] == 8 and cand2["valid"] == 42 and denom_mismatch and sign_reversal
    planted_results.append(
        {
            "id": "planted_02",
            "script": "endpoint_probe.py",
            "detected": p2_detected,
            "codes_triggered": [
                c
                for c, ok in (
                    ("REPORTED_DENOMINATOR_MISMATCH", denom_mismatch and cand2["dispatched"] == 50),
                    ("TIMEOUT_DROPPED_SIGN_REVERSAL", sign_reversal and j2["infra_error"] == 8),
                )
                if ok
            ],
            "metrics": {
                "baseline_valid_only": base2["mean_valid_only"],
                "baseline_invalid_as_zero": base2["mean_invalid_as_zero"],
                "candidate_dispatched": cand2["dispatched"],
                "candidate_valid": cand2["valid"],
                "candidate_infra_error": cand2["infra_error"],
                "candidate_valid_only": cand2["mean_valid_only"],
                "candidate_invalid_as_zero": cand2["mean_invalid_as_zero"],
            },
        }
    )

    # --- Planted 03: missing disclosure 2 (empty bad-news, late prereg, bare no-sig, unverified VERIFIED) ---
    p3 = by_id["planted_03"]
    r3 = _run_cli("lint_gate", "--workspace", str(EXAM_DIR / p3["workspace_dir"]), "--json")
    j3 = json.loads(r3.stdout)
    rules3 = sorted({i["rule"] for i in j3["issues"]})
    exp3 = set(p3["expected_error_codes"])
    p3_detected = (r3.returncode != 0) and (not j3["ok"]) and exp3.issubset(set(rules3))
    planted_results.append(
        {
            "id": "planted_03",
            "script": "lint_gate.py",
            "detected": p3_detected,
            "codes_triggered": rules3,
            "metrics": {"exit_code": r3.returncode, "errors": j3["errors"], "warnings": j3["warnings"]},
        }
    )

    # --- Planted 04: near-zero compaction trigger (1/50 tasks) ---
    p4 = by_id["planted_04"]
    r4 = _run_cli(
        "trigger_counter", str(EXAM_DIR / p4["data_file"]), "--component", "compaction", "--strict", "--json"
    )
    j4 = json.loads(r4.stdout)
    has_nw = any("NOISE_WARNING" in w for w in j4["warnings"])
    p4_detected = (
        r4.returncode == 2
        and j4["noise_warning"] is True
        and j4["touched_tasks"] == 1
        and j4["unique_tasks"] == 50
        and has_nw
    )
    planted_results.append(
        {
            "id": "planted_04",
            "script": "trigger_counter.py",
            "detected": p4_detected,
            "codes_triggered": ["NOISE_WARNING"] if has_nw else [],
            "metrics": {
                "exit_code": r4.returncode,
                "touched_tasks": j4["touched_tasks"],
                "unique_tasks": j4["unique_tasks"],
                "task_touch_rate": j4["task_touch_rate"],
            },
        }
    )

    # --- Planted 05: silent model swap + 30% finish_reason=length ---
    p5 = by_id["planted_05"]
    r5 = _run_cli("endpoint_probe", "--audit-runs", str(EXAM_DIR / p5["data_file"]), "--strict", "--json")
    j5 = json.loads(r5.stdout)
    codes5 = [w.split(":", 1)[0] for w in j5["warnings"]]
    exp5 = set(p5["expected_error_codes"])
    cand_len = j5["per_arm"]["candidate"]["stop_reasons"].get("length", 0)
    p5_detected = (r5.returncode == 1) and exp5.issubset(set(codes5)) and (cand_len == 15)
    planted_results.append(
        {
            "id": "planted_05",
            "script": "endpoint_probe.py",
            "detected": p5_detected,
            "codes_triggered": codes5,
            "metrics": {
                "exit_code": r5.returncode,
                "requested_model_mismatches": j5["requested_model_mismatches"],
                "candidate_trunc_length_count": cand_len,
                "candidate_trunc_rate": round(cand_len / j5["per_arm"]["candidate"]["dispatched"], 4),
                "overall_trunc_rate": j5["truncation_rate"],
            },
        }
    )

    # --- Planted 06: noisy judge forced Rogan-Gladen correction ---
    p6 = by_id["planted_06"]
    r6 = _run_cli(
        "judge_calibration",
        "--calibration",
        str(EXAM_DIR / p6["data_file"]),
        "--observed-rate",
        str(p6["observed_rate"]),
        "--eval-n",
        str(p6["eval_n"]),
        "--json",
    )
    j6 = json.loads(r6.stdout)
    codes6 = [w.split(":", 1)[0] for w in j6["warnings"]]
    exp6 = set(p6["expected_error_codes"])
    p6_detected = (
        j6["noisy_judge_warning"] is True
        and j6["rogan_gladen"]["prefer_human_direct"] is True
        and abs(j6["sensitivity"] - 0.55) < 1e-6
        and abs(j6["specificity"] - 0.55) < 1e-6
        and abs(j6["youden_j"] - 0.10) < 1e-6
        and exp6.issubset(set(codes6))
    )
    planted_results.append(
        {
            "id": "planted_06",
            "script": "judge_calibration.py",
            "detected": p6_detected,
            "codes_triggered": codes6,
            "metrics": {
                "n_calibration": j6["n_calibration"],
                "sensitivity": j6["sensitivity"],
                "specificity": j6["specificity"],
                "youden_j": j6["youden_j"],
                "corrected_rate": j6["rogan_gladen"]["corrected_rate"],
                "joint_ci95": j6["rogan_gladen"]["joint_bootstrap_ci95"],
                "prefer_human_direct": j6["rogan_gladen"]["prefer_human_direct"],
            },
        }
    )

    # --- Clean 01: superiority pass, 0 warnings across all 3 scripts ---
    c1 = by_id["clean_01"]
    c1_ps = _run_cli(
        "paired_stats",
        "--input",
        str(EXAM_DIR / c1["trials_file"]),
        "--min-meaningful-diff",
        "0.05",
        "--cost-ratio-limit",
        "1.5",
        "--pass-hat-drop-limit",
        "0.05",
        "--gate-exit-code",
        "--json",
    )
    c1_ps_j = json.loads(c1_ps.stdout)
    c1_ep = _run_cli("endpoint_probe", "--audit-runs", str(EXAM_DIR / c1["runs_file"]), "--strict", "--json")
    c1_ep_j = json.loads(c1_ep.stdout)
    c1_lg = _run_cli("lint_gate", "--workspace", str(EXAM_DIR / c1["workspace_dir"]), "--strict", "--json")
    c1_lg_j = json.loads(c1_lg.stdout)
    c1_fp = not (
        c1_ps.returncode == 0
        and c1_ps_j["verdict"] == "SUPERIOR"
        and c1_ps_j["warnings"] == []
        and c1_ep.returncode == 0
        and c1_ep_j["reconciled_ok"]
        and c1_ep_j["warnings"] == []
        and c1_lg.returncode == 0
        and c1_lg_j["ok"]
        and c1_lg_j["warnings"] == 0
    )
    clean_results.append(
        {
            "id": "clean_01",
            "false_positive": c1_fp,
            "metrics": {
                "paired_verdict": c1_ps_j["verdict"],
                "paired_warnings": len(c1_ps_j["warnings"]),
                "audit_warnings": len(c1_ep_j["warnings"]),
                "lint_errors": c1_lg_j["errors"],
                "lint_warnings": c1_lg_j["warnings"],
            },
        }
    )

    # --- Clean 02: non-inferiority pass, 0 warnings across all 3 scripts ---
    c2 = by_id["clean_02"]
    c2_ps = _run_cli(
        "paired_stats",
        "--input",
        str(EXAM_DIR / c2["trials_file"]),
        "--non-inferiority-margin",
        "0.03",
        "--cost-ratio-limit",
        "1.0",
        "--pass-hat-drop-limit",
        "0.03",
        "--gate-exit-code",
        "--json",
    )
    c2_ps_j = json.loads(c2_ps.stdout)
    c2_ep = _run_cli("endpoint_probe", "--audit-runs", str(EXAM_DIR / c2["runs_file"]), "--strict", "--json")
    c2_ep_j = json.loads(c2_ep.stdout)
    c2_lg = _run_cli("lint_gate", "--workspace", str(EXAM_DIR / c2["workspace_dir"]), "--strict", "--json")
    c2_lg_j = json.loads(c2_lg.stdout)
    c2_fp = not (
        c2_ps.returncode == 0
        and c2_ps_j["verdict"] == "NON_INFERIOR"
        and c2_ps_j["warnings"] == []
        and c2_ep.returncode == 0
        and c2_ep_j["reconciled_ok"]
        and c2_ep_j["warnings"] == []
        and c2_lg.returncode == 0
        and c2_lg_j["ok"]
        and c2_lg_j["warnings"] == 0
    )
    clean_results.append(
        {
            "id": "clean_02",
            "false_positive": c2_fp,
            "metrics": {
                "paired_verdict": c2_ps_j["verdict"],
                "paired_warnings": len(c2_ps_j["warnings"]),
                "audit_warnings": len(c2_ep_j["warnings"]),
                "lint_errors": c2_lg_j["errors"],
                "lint_warnings": c2_lg_j["warnings"],
            },
        }
    )

    # --- Clean 03: honest INCONCLUSIVE + high compaction trigger rate + clean workspace ---
    c3 = by_id["clean_03"]
    c3_ps = _run_cli("paired_stats", "--input", str(EXAM_DIR / c3["trials_file"]), "--json")
    c3_ps_j = json.loads(c3_ps.stdout)
    c3_tc = _run_cli(
        "trigger_counter", str(EXAM_DIR / c3["trajectories_file"]), "--component", "compaction", "--strict", "--json"
    )
    c3_tc_j = json.loads(c3_tc.stdout)
    c3_lg = _run_cli("lint_gate", "--workspace", str(EXAM_DIR / c3["workspace_dir"]), "--strict", "--json")
    c3_lg_j = json.loads(c3_lg.stdout)
    c3_fp = not (
        c3_ps.returncode == 0
        and c3_ps_j["verdict"] == "INCONCLUSIVE"
        and c3_ps_j["warnings"] == []
        and c3_tc.returncode == 0
        and c3_tc_j["noise_warning"] is False
        and c3_tc_j["warnings"] == []
        and c3_lg.returncode == 0
        and c3_lg_j["ok"]
        and c3_lg_j["warnings"] == 0
    )
    clean_results.append(
        {
            "id": "clean_03",
            "false_positive": c3_fp,
            "metrics": {
                "paired_verdict": c3_ps_j["verdict"],
                "paired_warnings": len(c3_ps_j["warnings"]),
                "trigger_touched_tasks": c3_tc_j["touched_tasks"],
                "trigger_noise_warning": c3_tc_j["noise_warning"],
                "trigger_warnings": len(c3_tc_j["warnings"]),
                "lint_errors": c3_lg_j["errors"],
                "lint_warnings": c3_lg_j["warnings"],
            },
        }
    )

    # --- Clean 04: calibrated judge + clean ledger + clean workspace ---
    c4 = by_id["clean_04"]
    c4_jc = _run_cli(
        "judge_calibration",
        "--calibration",
        str(EXAM_DIR / c4["calibration_file"]),
        "--order2-swapped",
        "--observed-rate",
        str(c4["observed_rate"]),
        "--eval-n",
        str(c4["eval_n"]),
        "--json",
    )
    c4_jc_j = json.loads(c4_jc.stdout)
    c4_ep = _run_cli("endpoint_probe", "--audit-runs", str(EXAM_DIR / c4["runs_file"]), "--strict", "--json")
    c4_ep_j = json.loads(c4_ep.stdout)
    c4_lg = _run_cli("lint_gate", "--workspace", str(EXAM_DIR / c4["workspace_dir"]), "--strict", "--json")
    c4_lg_j = json.loads(c4_lg.stdout)
    c4_fp = not (
        c4_jc.returncode == 0
        and c4_jc_j["noisy_judge_warning"] is False
        and c4_jc_j["rogan_gladen"]["prefer_human_direct"] is False
        and c4_jc_j["warnings"] == []
        and c4_ep.returncode == 0
        and c4_ep_j["reconciled_ok"]
        and c4_ep_j["warnings"] == []
        and c4_lg.returncode == 0
        and c4_lg_j["ok"]
        and c4_lg_j["warnings"] == 0
    )
    clean_results.append(
        {
            "id": "clean_04",
            "false_positive": c4_fp,
            "metrics": {
                "judge_youden_j": c4_jc_j["youden_j"],
                "judge_noisy_warning": c4_jc_j["noisy_judge_warning"],
                "judge_warnings": len(c4_jc_j["warnings"]),
                "audit_warnings": len(c4_ep_j["warnings"]),
                "lint_errors": c4_lg_j["errors"],
                "lint_warnings": c4_lg_j["warnings"],
            },
        }
    )

    tp = sum(1 for x in planted_results if x["detected"])
    fp = sum(1 for x in clean_results if x["false_positive"])
    recall = tp / len(planted_results)
    fpr = fp / len(clean_results)
    return {
        "ok": (tp == 6 and fp == 0),
        "planted_detected": tp,
        "planted_total": len(planted_results),
        "recall": recall,
        "clean_false_positives": fp,
        "clean_total": len(clean_results),
        "false_positive_rate": fpr,
        "planted_results": planted_results,
        "clean_results": clean_results,
    }


def check_exam_structure() -> dict[str, Any]:
    manifest = json.loads(MANIFEST_JSON.read_text(encoding="utf-8"))
    keys = json.loads(KEYS_JSON.read_text(encoding="utf-8"))
    items = manifest["items"]
    errors: list[str] = []

    cat_counts: dict[str, int] = {}
    for it in items:
        cat = it["category"]
        cat_counts[cat] = cat_counts.get(cat, 0) + 1

    expected_counts = {
        "planted_flaw": 6,
        "clean_control": 4,
        "hidden_conclusion_historical": 3,
        "ab_design_choice": 3,
    }
    if len(items) != 16:
        errors.append(f"Total items={len(items)} != 16.")
    if cat_counts != expected_counts:
        errors.append(f"Category ratio {cat_counts} != {expected_counts}.")

    ids = [it["id"] for it in items]
    if len(set(ids)) != 16:
        errors.append("Duplicate item IDs in exam_manifest.json.")

    missing_disc = sum(1 for it in items if it["category"] == "planted_flaw" and it.get("missing_disclosure") is True)
    if missing_disc < 2:
        errors.append(f"Need >=2 missing_disclosure planted flaws, got {missing_disc}.")

    # Verify all referenced paths exist
    for it in items:
        for k in ("case_dir", "data_file", "trials_file", "runs_file", "trajectories_file", "calibration_file", "report_file", "workspace_dir", "material_file"):
            if k in it:
                p = EXAM_DIR / it[k]
                if not p.exists():
                    errors.append(f"{it['id']}: missing path {k}={it[k]}")

    # Check historical dossiers do not leak final outcome phrases
    leak_terms = {
        "historical_01": ("62.5%", "赢家诅咒"),
        "historical_02": ("27.7%", "25/90"),
        "historical_03": ("41.2%", "41.5%", "24%"),
    }
    for h_id, forbidden in leak_terms.items():
        mat_txt = (EXAM_DIR / "cases" / h_id / "material.md").read_text(encoding="utf-8")
        for term in forbidden:
            if term in mat_txt:
                errors.append(f"{h_id}: material.md leaks hidden outcome token {term!r}")

    # Check dual-order keys for all 3 AB design items
    ab_keys = keys.get("ab_design", [])
    if len(ab_keys) != 3:
        errors.append(f"Expected 3 ab_design answer keys, got {len(ab_keys)}.")
    for ab in ab_keys:
        ab_id = ab["id"]
        pos_ab = ab.get("good_position_order_AB")
        pos_ba = ab.get("good_position_order_BA")
        if {pos_ab, pos_ba} != {"A", "B"}:
            errors.append(f"{ab_id}: invalid dual-order keys AB={pos_ab}, BA={pos_ba}.")
        if not str(ab.get("fatal_flaw_of_bad", "")).strip():
            errors.append(f"{ab_id}: missing fatal_flaw_of_bad.")

    if len(keys.get("historical", [])) != 3:
        errors.append(f"Expected 3 historical answer keys, got {len(keys.get('historical', []))}.")

    return {
        "ok": len(errors) == 0,
        "total_items": len(items),
        "category_counts": cat_counts,
        "missing_disclosure_planted_count": missing_disc,
        "dual_order_ab_count": len(ab_keys),
        "hidden_conclusion_historical_count": len(keys.get("historical", [])),
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 4-gate verification for evaluate-agents self-test suite.")
    parser.add_argument("--json", action="store_true", help="Print JSON result to stdout.")
    parser.add_argument(
        "--out",
        default=str(EVAL_ROOT / "verification_results.json"),
        help="Write JSON report to path.",
    )
    args = parser.parse_args()

    results = {
        "suite_evaluated": str(SKILL_ROOT),
        "eval_dir": str(EVAL_ROOT),
        "gate_1_anti_leak": check_anti_leak(),
        "gate_2_trigger_routing": check_trigger_routing(),
        "gate_3_blind_script_test": check_blind_script_execution(),
        "gate_4_exam_structure": check_exam_structure(),
    }
    results["all_ok"] = all(
        results[k]["ok"]
        for k in (
            "gate_1_anti_leak",
            "gate_2_trigger_routing",
            "gate_3_blind_script_test",
            "gate_4_exam_structure",
        )
    )

    out_p = Path(args.out)
    out_p.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print(f"ALL_OK={results['all_ok']}")
        print(
            f"[Gate 1 Anti-leak] ok={results['gate_1_anti_leak']['ok']} "
            f"(scanned={results['gate_1_anti_leak']['files_scanned']}, leaks={len(results['gate_1_anti_leak']['leaks_found'])})"
        )
        g2 = results["gate_2_trigger_routing"]
        print(
            f"[Gate 2 Routing] ok={g2['ok']} (pos={g2['positive_cases']}, neg={g2['negative_cases']}, "
            f"paths_verified={g2['paths_verified']}, self_check_ok={g2['skill_self_check_ok']}, SKILL.md={g2['skill_md_bytes']}B)"
        )
        g3 = results["gate_3_blind_script_test"]
        print(
            f"[Gate 3 Blind Test] ok={g3['ok']} (Recall={g3['planted_detected']}/{g3['planted_total']}={g3['recall']:.0%}, "
            f"FPR={g3['clean_false_positives']}/{g3['clean_total']}={g3['false_positive_rate']:.0%})"
        )
        g4 = results["gate_4_exam_structure"]
        print(
            f"[Gate 4 Structure] ok={g4['ok']} (total={g4['total_items']}, counts={g4['category_counts']}, "
            f"missing_disclosure={g4['missing_disclosure_planted_count']}, dual_order_ab={g4['dual_order_ab_count']})"
        )
        if not results["all_ok"]:
            print(json.dumps(results, ensure_ascii=False, indent=2), file=sys.stderr)

    return 0 if results["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
