#!/usr/bin/env python3
"""LLM judge calibration, dual-order flip check, and Rogan-Gladen correction.

Pure Python 3.12 standard library (zero required third-party dependencies).
Computes sensitivity (q1), specificity (q0), FPR, FNR, Cohen's kappa, dual-order
position flip rate, Rogan-Gladen prevalence correction, and joint bootstrap 95% CI
incorporating uncertainty from both the calibration set and the evaluation set.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


def _load_records(path_str: str) -> list[dict[str, Any]]:
    p = Path(path_str).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"File not found: {p}")
    suf = p.suffix.lower()
    if suf == ".csv":
        with p.open("r", encoding="utf-8", newline="") as fh:
            return [dict(r) for r in csv.DictReader(fh)]
    text = p.read_text(encoding="utf-8", errors="replace")
    if suf == ".json":
        data = json.loads(text)
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("rows"), list):
            return data["rows"]
        raise ValueError("JSON must be a list of records or contain 'rows'.")
    if suf in (".jsonl", ".ndjson"):
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    raise ValueError(f"Unsupported format: {suf}")


def _parse_label(val: Any) -> int | None:
    """Parse binary gold/judge label -> 1, 0, or None (unknown/unparseable/tie)."""
    if val is None:
        return None
    if isinstance(val, bool):
        return 1 if val else 0
    if isinstance(val, (int, float)):
        if val in (0, 1):
            return int(val)
        return None
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "y", "pass", "passed", "correct", "win", "a"):
        return 1
    if s in ("0", "false", "no", "n", "fail", "failed", "incorrect", "loss", "b"):
        return 0
    # Empty, timeout, truncated, refusal, tie, unclear -> explicitly unknown!
    return None


def _norm_pairwise_token(val: Any, swap_ab: bool = False) -> str:
    if val is None:
        return "unknown"
    s = str(val).strip().lower()
    if s in ("", "unknown", "error", "timeout", "truncated", "refusal", "unparseable", "null", "none"):
        return "unknown"
    if s in ("tie", "draw", "equal", "unclear"):
        return "tie"
    if swap_ab:
        if s == "a":
            return "b"
        if s == "b":
            return "a"
    return s


def _metrics_from_counts(tp: int, fp: int, tn: int, fn: int) -> dict[str, Any]:
    n = tp + fp + tn + fn
    pos = tp + fn
    neg = tn + fp
    sens = (tp / pos) if pos > 0 else 0.0
    spec = (tn / neg) if neg > 0 else 0.0
    fpr = 1.0 - spec if neg > 0 else 0.0
    fnr = 1.0 - sens if pos > 0 else 0.0
    prec = (tp / (tp + fp)) if (tp + fp) > 0 else 0.0
    acc = ((tp + tn) / n) if n > 0 else 0.0
    youden = sens + spec - 1.0
    # Cohen's kappa
    p_human_pos = pos / n if n > 0 else 0.0
    p_judge_pos = (tp + fp) / n if n > 0 else 0.0
    pe = p_human_pos * p_judge_pos + (1.0 - p_human_pos) * (1.0 - p_judge_pos)
    if abs(1.0 - pe) < 1e-12:
        kappa = 1.0 if abs(acc - 1.0) < 1e-12 else 0.0
    else:
        kappa = (acc - pe) / (1.0 - pe)
    return {
        "n": n,
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "n_human_pos": pos,
        "n_human_neg": neg,
        "sensitivity": sens,
        "specificity": spec,
        "fpr": fpr,
        "fnr": fnr,
        "precision": prec,
        "accuracy": acc,
        "youden_j": youden,
        "cohens_kappa": kappa,
    }


def rogan_gladen(p_obs: float, sensitivity: float, specificity: float) -> tuple[float | None, float | None]:
    """Return (clipped_estimate, unclipped_estimate) for Rogan-Gladen prevalence."""
    denom = sensitivity + specificity - 1.0
    if denom <= 0.0:
        return None, None
    unclipped = (p_obs + specificity - 1.0) / denom
    clipped = max(0.0, min(1.0, unclipped))
    return clipped, unclipped


def calibrate_judge(
    calibration_records: list[dict[str, Any]],
    eval_predictions: list[int] | None = None,
    observed_rate: float | None = None,
    eval_n: int | None = None,
    order2_swapped: bool = False,
    n_boot: int = 2000,
    seed: int = 20261226,
    min_calibration_n: int = 50,
    min_youden: float = 0.20,
    eval_model_changed: bool = False,
) -> dict[str, Any]:
    """Evaluate judge calibration metrics, dual-order flips, Rogan-Gladen correction, and joint bootstrap CI."""
    paired_binary: list[tuple[int, int]] = []  # (human, judge)
    n_unknown = 0
    n_truncated = 0
    n_dual = 0
    pos_flips = 0
    auto_ties = 0
    by_group: dict[str, list[tuple[int, int]]] = defaultdict(list)
    by_length: dict[str, list[tuple[int, int]]] = defaultdict(list)

    for rec in calibration_records:
        low = {k.lower(): v for k, v in rec.items()}
        h = _parse_label(low.get("human", low.get("gold", low.get("label"))))
        if low.get("truncated") in (True, "true", "1", 1):
            n_truncated += 1

        has_o1 = "judge_order1" in low and low["judge_order1"] not in (None, "")
        has_o2 = "judge_order2" in low and low["judge_order2"] not in (None, "")
        j_val: int | None
        if has_o1 and has_o2:
            n_dual += 1
            t1 = _norm_pairwise_token(low["judge_order1"], swap_ab=False)
            t2 = _norm_pairwise_token(low["judge_order2"], swap_ab=order2_swapped)
            if t1 == "unknown" or t2 == "unknown":
                n_unknown += 1
                j_val = None
            elif t1 != t2:
                pos_flips += 1
                auto_ties += 1
                # Disagreement across swapped order automatically counted as tie -> excluded from binary TP/FP/TN/FN
                j_val = None
            else:
                j_val = _parse_label(t1)
        else:
            raw_j = low.get("judge", low.get("pred", low.get("judge_pred")))
            j_val = _parse_label(raw_j)
            if j_val is None:
                n_unknown += 1

        if h is not None and j_val is not None:
            paired_binary.append((h, j_val))
            grp = low.get("arm") or low.get("group")
            if grp:
                by_group[str(grp)].append((h, j_val))
            ln = low.get("length") or low.get("steps")
            if ln is not None and str(ln).strip() != "":
                try:
                    lv = float(ln)
                    bucket = "short" if lv < 10 else ("medium" if lv < 30 else "long")
                    by_length[bucket].append((h, j_val))
                except ValueError:
                    pass

    tp = sum(1 for h, j in paired_binary if h == 1 and j == 1)
    fp = sum(1 for h, j in paired_binary if h == 0 and j == 1)
    tn = sum(1 for h, j in paired_binary if h == 0 and j == 0)
    fn = sum(1 for h, j in paired_binary if h == 1 and j == 0)
    m = _metrics_from_counts(tp, fp, tn, fn)

    n_cal = m["n"]
    q1 = m["sensitivity"]
    q0 = m["specificity"]
    youden = m["youden_j"]
    flip_rate = (pos_flips / n_dual) if n_dual > 0 else None

    warnings: list[str] = []
    noisy_judge_warning = False
    if youden <= min_youden or n_cal < min_calibration_n:
        noisy_judge_warning = True
        warnings.append(
            f"NOISY_JUDGE_WARNING: 裁判噪声过大，校正不如直接报告人工抽样分 "
            f"(Youden_J={youden:.4f}, threshold>{min_youden:.2f}; n_calibration={n_cal}, threshold>={min_calibration_n})。"
        )
    if m["n_human_pos"] < 15 or m["n_human_neg"] < 15:
        warnings.append(
            f"LOW_CLASS_COUNT: 人工正/负金标数量不足（pos={m['n_human_pos']}, neg={m['n_human_neg']}），sens/spec 方差极大。"
        )
    if q1 < 0.80:
        warnings.append(
            f"LOW_SENSITIVITY_LOWER_BOUND: 敏感度/抓出率 q1={q1:.3f} < 0.80，原始检出率仅作下限参考。"
        )
    if n_unknown > 0:
        warnings.append(f"UNKNOWN_JUDGE_RESPONSES: {n_unknown} 条裁判输出为空/超时/截断/平局，已显式记为 unknown 而非 clean/0。")
    if n_truncated > 0:
        warnings.append(f"TRUNCATED_JUDGE_RESPONSES: {n_truncated} 条裁判输入或输出存在截断标记。")
    if eval_model_changed:
        warnings.append("MODEL_CHANGED_RECALIBRATE: 被测模型版本已变更，旧校准系数失效，必须重新抽样人工核对。")
    if n_cal < 10:
        label_status = "一个模型的看法，未核对"
    else:
        label_status = "已核对"

    # Rogan-Gladen correction + Joint Bootstrap
    rg_block: dict[str, Any] | None = None
    p_obs: float | None = None
    eval_size: int | None = None
    if eval_predictions is not None and len(eval_predictions) > 0:
        p_obs = sum(eval_predictions) / len(eval_predictions)
        eval_size = len(eval_predictions)
    elif observed_rate is not None:
        p_obs = observed_rate
        eval_size = eval_n if eval_n is not None else 0

    if p_obs is not None:
        clipped, unclipped = rogan_gladen(p_obs, q1, q0)
        # Human direct rate & CI halfwidth on calibration set
        p_human = (m["n_human_pos"] / n_cal) if n_cal > 0 else 0.0
        human_hw = 1.959964 * math.sqrt(p_human * (1.0 - p_human) / n_cal) if n_cal > 0 else None

        boot_ests: list[float] = []
        if n_cal > 0 and youden > 0.0:
            rng = random.Random(seed)
            for _ in range(n_boot):
                # Resample calibration pairs
                b_tp = b_fp = b_tn = b_fn = 0
                for _ in range(n_cal):
                    bh, bj = paired_binary[rng.randrange(n_cal)]
                    if bh == 1 and bj == 1:
                        b_tp += 1
                    elif bh == 0 and bj == 1:
                        b_fp += 1
                    elif bh == 0 and bj == 0:
                        b_tn += 1
                    else:
                        b_fn += 1
                bq1 = b_tp / (b_tp + b_fn) if (b_tp + b_fn) > 0 else 0.0
                bq0 = b_tn / (b_tn + b_fp) if (b_tn + b_fp) > 0 else 0.0
                # Resample evaluation predictions
                if eval_predictions is not None and len(eval_predictions) > 0:
                    ne = len(eval_predictions)
                    bp_obs = sum(eval_predictions[rng.randrange(ne)] for _ in range(ne)) / ne
                elif eval_size and eval_size > 0:
                    bp_obs = sum(1 for _ in range(eval_size) if rng.random() < p_obs) / eval_size
                else:
                    bp_obs = p_obs
                bc, _ = rogan_gladen(bp_obs, bq1, bq0)
                if bc is not None:
                    boot_ests.append(bc)

        ci_lo = ci_hi = rg_hw = None
        prefer_human = False
        if boot_ests:
            boot_ests.sort()
            lo_i = max(0, min(len(boot_ests) - 1, int(math.floor(0.025 * len(boot_ests)))))
            hi_i = max(0, min(len(boot_ests) - 1, int(math.ceil(0.975 * len(boot_ests))) - 1))
            ci_lo = boot_ests[lo_i]
            ci_hi = boot_ests[hi_i]
            rg_hw = 0.5 * (ci_hi - ci_lo)
            if human_hw is not None and rg_hw > human_hw:
                prefer_human = True
                warnings.append(
                    f"CORRECTION_WIDER_THAN_HUMAN: 校正后 CI 半宽 (±{rg_hw:.3f}) 宽于纯人工直接估计 (±{human_hw:.3f})，建议直接报人工抽样分。"
                )

        rg_block = {
            "observed_rate": round(p_obs, 6),
            "eval_n": eval_size,
            "corrected_rate": round(clipped, 6) if clipped is not None else None,
            "corrected_rate_unclipped": round(unclipped, 6) if unclipped is not None else None,
            "joint_bootstrap_ci95": [round(ci_lo, 6), round(ci_hi, 6)] if ci_lo is not None else None,
            "joint_bootstrap_valid_draws": len(boot_ests),
            "corrected_ci95_halfwidth": round(rg_hw, 6) if rg_hw is not None else None,
            "human_direct_rate": round(p_human, 6),
            "human_direct_ci95_halfwidth": round(human_hw, 6) if human_hw is not None else None,
            "prefer_human_direct": prefer_human or noisy_judge_warning,
            "lower_bound_warning": q1 < 0.80,
        }

    # Per-group calibration breakdown (check ΔJ across groups!)
    group_breakdown: dict[str, Any] = {}
    if len(by_group) >= 2:
        js = []
        for g, pairs in sorted(by_group.items()):
            gm = _metrics_from_counts(
                sum(1 for h, j in pairs if h == 1 and j == 1),
                sum(1 for h, j in pairs if h == 0 and j == 1),
                sum(1 for h, j in pairs if h == 0 and j == 0),
                sum(1 for h, j in pairs if h == 1 and j == 0),
            )
            group_breakdown[g] = {
                "n": gm["n"],
                "sensitivity": round(gm["sensitivity"], 4),
                "specificity": round(gm["specificity"], 4),
                "youden_j": round(gm["youden_j"], 4),
            }
            js.append(gm["youden_j"])
        if max(js) - min(js) > 0.20:
            warnings.append(
                f"GROUP_CALIBRATION_DRIFT: 跨组 Youden J 差值高达 {max(js)-min(js):.3f}，严禁共用一套校正数。"
            )

    length_breakdown: dict[str, Any] = {}
    for bkt, pairs in sorted(by_length.items()):
        bm = _metrics_from_counts(
            sum(1 for h, j in pairs if h == 1 and j == 1),
            sum(1 for h, j in pairs if h == 0 and j == 1),
            sum(1 for h, j in pairs if h == 0 and j == 0),
            sum(1 for h, j in pairs if h == 1 and j == 0),
        )
        length_breakdown[bkt] = {
            "n": bm["n"],
            "sensitivity": round(bm["sensitivity"], 4),
            "specificity": round(bm["specificity"], 4),
        }

    return {
        "n_calibration": n_cal,
        "n_unknown": n_unknown,
        "n_truncated": n_truncated,
        "verification_tag": label_status,
        "confusion_matrix": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "sensitivity": round(q1, 6),
        "specificity": round(q0, 6),
        "fpr": round(m["fpr"], 6),
        "fnr": round(m["fnr"], 6),
        "precision": round(m["precision"], 6),
        "accuracy": round(m["accuracy"], 6),
        "youden_j": round(youden, 6),
        "cohens_kappa": round(m["cohens_kappa"], 6),
        "dual_order": {
            "n_dual_order": n_dual,
            "position_flip_count": pos_flips,
            "position_flip_rate": round(flip_rate, 6) if flip_rate is not None else None,
            "auto_tie_count": auto_ties,
            "order2_swapped": order2_swapped,
        },
        "rogan_gladen": rg_block,
        "group_breakdown": group_breakdown,
        "length_breakdown": length_breakdown,
        "noisy_judge_warning": noisy_judge_warning,
        "warnings": warnings,
    }


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="LLM judge calibration, dual-order flip rate, and Rogan-Gladen correction."
    )
    p.add_argument("--calibration", required=True, help="CSV/JSON/JSONL with human & judge (or judge_order1/2).")
    p.add_argument("--eval-predictions", default=None, help="Optional CSV/JSON/JSONL of large-scale judge preds.")
    p.add_argument("--observed-rate", type=float, default=None, help="Observed raw judge pass rate (if no eval file).")
    p.add_argument("--eval-n", type=int, default=None, help="Evaluation set sample size when using --observed-rate.")
    p.add_argument(
        "--order2-swapped",
        action="store_true",
        help="Flip A<->B labels in judge_order2 before checking dual-order consistency.",
    )
    p.add_argument("--n-boot", type=int, default=2000, help="Joint bootstrap iterations (default: 2000).")
    p.add_argument("--seed", type=int, default=20261226, help="Deterministic RNG seed.")
    p.add_argument("--min-calibration-n", type=int, default=50, help="Minimum calibration sample count (default: 50).")
    p.add_argument("--min-youden", type=float, default=0.20, help="Minimum Youden J (default: 0.20).")
    p.add_argument("--eval-model-changed", action="store_true", help="Flag that target model version changed.")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cal_records = _load_records(args.calibration)
    eval_preds: list[int] | None = None
    if args.eval_predictions:
        raw_eval = _load_records(args.eval_predictions)
        eval_preds = []
        for r in raw_eval:
            low = {k.lower(): v for k, v in r.items()}
            v = _parse_label(low.get("judge", low.get("pred", low.get("passed"))))
            if v is not None:
                eval_preds.append(v)

    res = calibrate_judge(
        calibration_records=cal_records,
        eval_predictions=eval_preds,
        observed_rate=args.observed_rate,
        eval_n=args.eval_n,
        order2_swapped=args.order2_swapped,
        n_boot=args.n_boot,
        seed=args.seed,
        min_calibration_n=args.min_calibration_n,
        min_youden=args.min_youden,
        eval_model_changed=args.eval_model_changed,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(
            f"Calibration n={res['n_calibration']} (unknown={res['n_unknown']}) | "
            f"CM={res['confusion_matrix']} | Tag={res['verification_tag']}"
        )
        print(
            f"Sensitivity (q1)={res['sensitivity']:.4f} | Specificity (q0)={res['specificity']:.4f} | "
            f"FPR={res['fpr']:.4f} | FNR={res['fnr']:.4f} | Youden J={res['youden_j']:.4f} | "
            f"Cohen's kappa={res['cohens_kappa']:.4f}"
        )
        if res["dual_order"]["n_dual_order"] > 0:
            do = res["dual_order"]
            print(
                f"Dual-order: n={do['n_dual_order']}, flips={do['position_flip_count']} "
                f"({do['position_flip_rate']:.1%}), auto_ties={do['auto_tie_count']}"
            )
        if res["rogan_gladen"]:
            rg = res["rogan_gladen"]
            print(
                f"Rogan-Gladen: observed={rg['observed_rate']:.4f} -> corrected={rg['corrected_rate']} "
                f"(unclipped={rg['corrected_rate_unclipped']}), joint_95%CI={rg['joint_bootstrap_ci95']}"
            )
        for w in res["warnings"]:
            print(f"WARNING: {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
