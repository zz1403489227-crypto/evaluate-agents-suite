#!/usr/bin/env python3
"""Pre-run experiment sizing, MDE, non-inferiority, and narrow-param power calculator.

Pure Python 3.12 standard library (zero required third-party dependencies).
Uses exact normal quantiles (Acklam rational approximation + Newton refinement)
and optional scipy cross-check only when explicitly absent-safe.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from typing import Any


def norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def norm_cdf(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def norm_ppf(p: float) -> float:
    """High-accuracy inverse standard normal CDF (|err| < 1e-14)."""
    if not (0.0 < p < 1.0):
        raise ValueError(f"p must be in (0, 1), got {p}")
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    elif p <= phigh:
        q = p - 0.5
        r = q * q
        x = (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
            * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    else:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    # Two Newton-Raphson refinements for machine precision
    for _ in range(2):
        err = norm_cdf(x) - p
        x -= err / max(norm_pdf(x), 1e-300)
    return x


def _estimate_default_discordant(p0: float, design_note: str = "moderate") -> float:
    """Estimate conservative paired flip rate d when user did not supply one.

    For binary outcomes with baseline pass rate p0, paired designs have
    d <= 2*p0*(1-p0). In practice across agent tasks with moderate correlation,
    d is roughly 0.35-0.70 of the independent variance sum 2*p0*(1-p0).
    """
    max_indep = 2.0 * p0 * (1.0 - p0)
    if design_note == "low_corr":
        return min(1.0, max_indep * 0.75)
    # For p0=0.90 -> 2*0.9*0.1=0.18; ~0.068-0.075 aligns with typical paired agent evals
    # For p0=0.50 -> 2*0.5*0.5=0.50; ~0.19 (close to 0.15-0.25 benchmark band)
    return max(0.01, min(1.0, max_indep * 0.38))


def _paired_variance_per_task(
    repeats: int,
    discordant_rate: float | None,
    sd_diff: float | None,
    sigma_het: float,
    p0: float,
) -> tuple[float, str]:
    """Return effective variance of per-task paired difference d_i = y_B,i - y_A,i."""
    if sd_diff is not None:
        base_var = sd_diff * sd_diff
        return base_var, "user_sd_diff"
    d = discordant_rate if discordant_rate is not None else _estimate_default_discordant(p0)
    src = "user_discordant_rate" if discordant_rate is not None else "estimated_from_p0_paired_corr"
    # Evan Miller formula: Var(d_i) = sigma_het^2 + sigma_within^2 / K
    var_per_task = (sigma_het * sigma_het) + (d / max(1, repeats))
    return var_per_task, src


def _unpaired_variance_per_arm(
    p0: float,
    effect: float,
    repeats: int,
    sd_diff: float | None,
    sigma_het: float,
    mode: str,
) -> float:
    """Return Var(p_A) + Var(p_B) per task unit (multiplied by N^{-1} for SE^2)."""
    if mode == "non-inferiority":
        p1 = max(0.0, min(1.0, p0 - effect))
    else:
        p1 = max(0.0, min(1.0, p0 + effect))
    var_bin = p0 * (1.0 - p0) + p1 * (1.0 - p1)
    if sd_diff is not None and sigma_het == 0.0:
        # Approximate independent sum when only sd_diff given
        return max(var_bin, (sd_diff * sd_diff) * 2.0)
    return (2.0 * sigma_het * sigma_het) + (var_bin / max(1, repeats))


def compute_mde_power(
    mode: str = "superiority",
    tasks: int | None = None,
    repeats: int = 1,
    p0: float = 0.50,
    delta: float | None = None,
    margin: float | None = None,
    discordant_rate: float | None = None,
    sd_diff: float | None = None,
    sigma_het: float = 0.0,
    design: str = "paired",
    alpha: float = 0.05,
    power: float = 0.80,
    num_candidates: int = 1,
    one_sided: bool = False,
    small_param_check: bool = False,
    touch_rate: float | None = None,
    local_effect: float = 0.20,
    grader_tpr: float | None = None,
    grader_fpr: float | None = None,
    old_fail_count: int | None = None,
    zero_events_n: int | None = None,
    bisect_commits: int | None = None,
    bisect_step_acc: float | None = None,
) -> dict[str, Any]:
    """Compute MDE, required tasks (paired vs unpaired), and optional feasibility checks."""
    if repeats < 1:
        raise ValueError("repeats must be >= 1")
    if not (0.0 < p0 < 1.0):
        raise ValueError("p0 must be in (0, 1)")
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must be in (0, 1)")
    if not (0.0 < power < 1.0):
        raise ValueError("power must be in (0, 1)")
    if num_candidates < 1:
        raise ValueError("num_candidates must be >= 1")
    if discordant_rate is not None and not (0.0 < discordant_rate <= 1.0):
        raise ValueError("discordant_rate must be in (0, 1]")
    if sd_diff is not None and sd_diff <= 0.0:
        raise ValueError("sd_diff must be > 0")
    if sigma_het < 0.0:
        raise ValueError("sigma_het must be >= 0")

    # Multiple-comparison adjustment (Bonferroni & Holm schedule)
    alpha_bonferroni = alpha / num_candidates
    holm_schedule = [round(alpha / (num_candidates - i), 6) for i in range(num_candidates)]
    alpha_effective = alpha_bonferroni if num_candidates > 1 else alpha

    # Note on non-inferiority alpha convention:
    # Testing the lower bound of a 95% two-sided CI against -margin corresponds to
    # two-sided alpha=0.05 (z_{alpha/2} = 1.96), which matches paired_stats.py and
    # reproduces the classic 90% / -3pp non-inferiority benchmark (~1,774 unpaired vs ~600 paired).
    # Passing --one-sided switches to z_alpha (e.g., 1.645 for alpha=0.05).
    z_alpha = norm_ppf(1.0 - alpha_effective) if one_sided else norm_ppf(1.0 - alpha_effective / 2.0)
    z_beta = norm_ppf(power)
    mult = z_alpha + z_beta

    target_gap = margin if mode == "non-inferiority" else delta
    if mode == "non-inferiority" and target_gap is None and margin is None and delta is not None:
        target_gap = delta
    if target_gap is not None and target_gap <= 0.0:
        raise ValueError("delta/margin must be > 0")

    paired_var, paired_var_src = _paired_variance_per_task(
        repeats=repeats,
        discordant_rate=discordant_rate,
        sd_diff=sd_diff,
        sigma_het=sigma_het,
        p0=p0,
    )
    paired_sd_eff = math.sqrt(paired_var)

    # For unpaired variance, use target_gap if known, else 0.0 for balanced baseline
    unpaired_var = _unpaired_variance_per_arm(
        p0=p0,
        effect=target_gap if target_gap is not None else 0.0,
        repeats=repeats,
        sd_diff=sd_diff,
        sigma_het=sigma_het,
        mode=mode,
    )
    unpaired_sd_eff = math.sqrt(unpaired_var)

    result: dict[str, Any] = {
        "mode": mode,
        "design": design,
        "repeats_per_task": repeats,
        "baseline_p0": p0,
        "alpha": alpha,
        "alpha_effective": alpha_effective,
        "one_sided": one_sided,
        "power": power,
        "num_candidates": num_candidates,
        "bonferroni_alpha": alpha_bonferroni,
        "holm_thresholds": holm_schedule,
        "z_multiplier": round(mult, 6),
        "discordant_rate_used": (
            discordant_rate
            if discordant_rate is not None
            else (None if sd_diff is not None else round(_estimate_default_discordant(p0), 6))
        ),
        "paired_variance_source": paired_var_src,
        "paired_effective_sd_per_task": round(paired_sd_eff, 6),
        "unpaired_effective_sd_per_arm": round(unpaired_sd_eff, 6),
        "sigma_het": sigma_het,
        "warnings": [],
    }

    if tasks is not None:
        if tasks < 2:
            raise ValueError("tasks must be >= 2")
        mde_paired = mult * paired_sd_eff / math.sqrt(tasks)
        mde_unpaired = mult * unpaired_sd_eff / math.sqrt(tasks)
        result["tasks"] = tasks
        result["total_runs_per_arm"] = tasks * repeats
        result["mde"] = round(mde_paired if design == "paired" else mde_unpaired, 6)
        result["mde_paired"] = round(mde_paired, 6)
        result["mde_unpaired"] = round(mde_unpaired, 6)

    if target_gap is not None:
        key_name = "margin" if mode == "non-inferiority" else "delta"
        result[key_name] = target_gap
        req_paired = math.ceil((mult * paired_sd_eff / target_gap) ** 2)
        req_unpaired = math.ceil((mult * unpaired_sd_eff / target_gap) ** 2)
        result["required_tasks_paired"] = req_paired
        result["required_tasks_unpaired_per_arm"] = req_unpaired
        result["required_tasks"] = req_paired if design == "paired" else req_unpaired
        result["required_total_runs_per_arm"] = result["required_tasks"] * repeats
        result["paired_savings_ratio"] = round(req_unpaired / max(1, req_paired), 3)
        # Rule-of-thumb cross check: 8 * sd_d^2 / margin^2
        result["approx_8_sd2_over_gap2"] = math.ceil(8.0 * paired_var / (target_gap * target_gap))
        # Also report null-pass probability if current tasks supplied
        if tasks is not None:
            se_cur = (paired_sd_eff if design == "paired" else unpaired_sd_eff) / math.sqrt(tasks)
            if mode == "non-inferiority":
                # P(CI_lo > -margin | true diff = 0) = P(Z > z_alpha - margin/se_cur)
                p_pass_null = 1.0 - norm_cdf(z_alpha - target_gap / max(se_cur, 1e-12))
                result["null_pass_probability"] = round(p_pass_null, 6)
                if p_pass_null < 0.50:
                    result["warnings"].append(
                        f"LOW_POWER_BLOCKER: 若新版与旧版一样好，当前 {tasks} 题通过非劣效检验的概率仅 {p_pass_null:.1%}（<50%）。"
                    )
            else:
                # Power to detect delta = target_gap
                p_detect = 1.0 - norm_cdf(z_alpha - target_gap / max(se_cur, 1e-12))
                result["achieved_power"] = round(p_detect, 6)
                if p_detect < power:
                    result["warnings"].append(
                        f"UNDERPOWERED: 当前 {tasks} 题检出 {target_gap:.1%} 差异的功效仅 {p_detect:.1%}（目标 {power:.0%}），需至少 {result['required_tasks']} 题。"
                    )

    if num_candidates > 1:
        result["warnings"].append(
            f"MULTIPLE_COMPARISONS: 已对 M={num_candidates} 个候选应用 Bonferroni 校正（alpha_eff={alpha_effective:.5f}）；"
            "最终胜出者仍建议留出独立确认集复跑防赢家诅咒。"
        )

    # Small parameter narrow-gap check (e.g., 39% -> 39.1% only 0.2% runs diverge)
    if small_param_check or touch_rate is not None:
        if touch_rate is None:
            raise ValueError("--small-param-check requires --touch-rate <f>")
        if not (0.0 <= touch_rate <= 1.0):
            raise ValueError("touch_rate must be in [0, 1]")
        if not (0.0 < local_effect <= 1.0):
            raise ValueError("local_effect must be in (0, 1]")
        abs_ceiling = touch_rate  # Even if 100% of touched runs flipped 0->1
        realistic_upper = touch_rate * local_effect
        active_sd = paired_sd_eff if design == "paired" else unpaired_sd_eff
        req_ceiling = (
            math.ceil((mult * active_sd / abs_ceiling) ** 2) if abs_ceiling > 0 else None
        )
        req_realistic = (
            math.ceil((mult * active_sd / realistic_upper) ** 2) if realistic_upper > 0 else None
        )
        if touch_rate == 0.0:
            verdict = "ZERO_TOUCH_NO_OP"
            msg = "旧轨迹落入新旧参数分歧窄缝的比例为 0%，改前改后完全等价，禁止跑成功率对比。"
        elif touch_rate < 0.05 or (tasks is not None and req_ceiling is not None and tasks < req_ceiling):
            verdict = "UNMEASURABLE_BY_OVERALL_PASS_RATE"
            msg = (
                f"仅 {touch_rate:.2%} 运行走不同分支；即使分歧运行 100% 全部翻盘，总体理论最大影响上限也仅 "
                f"{abs_ceiling:.4f}（按局部效应 {local_effect:.0%} 折算仅 {realistic_upper:.4f}）。"
                "现有规模测不出，建议免跑成功率或改用分叉/中间量。"
            )
        else:
            verdict = "POTENTIALLY_MEASURABLE"
            msg = (
                f"有 {touch_rate:.2%} 运行落入分歧区间，局部效应 {local_effect:.0%} 对应总体影响 {realistic_upper:.4f}，"
                f"预计需约 {req_realistic} 题。"
            )
        result["small_param_check"] = {
            "touch_rate": touch_rate,
            "local_effect_assumption": local_effect,
            "theoretical_max_impact": round(abs_ceiling, 6),
            "realistic_impact_upper_bound": round(realistic_upper, 6),
            "required_tasks_for_theoretical_max": req_ceiling,
            "required_tasks_for_realistic_upper": req_realistic,
            "verdict": verdict,
            "recommendation": msg,
        }
        if verdict != "POTENTIALLY_MEASURABLE":
            result["warnings"].append(f"SMALL_PARAM_WARNING: {msg}")

    # Optional: noisy grader dilution effect
    if grader_tpr is not None or grader_fpr is not None:
        tpr = 1.0 if grader_tpr is None else grader_tpr
        fpr = 0.0 if grader_fpr is None else grader_fpr
        if tpr <= fpr:
            result["grader_dilution"] = {
                "error": "TPR must exceed FPR; otherwise grader signal is zero or inverted."
            }
            result["warnings"].append("GRADER_NO_SIGNAL: TPR <= FPR，判分器无法传递信号。")
        else:
            shrink = tpr - fpr
            inflation = (1.0 / shrink) ** 2
            obs_a = p0 * tpr + (1.0 - p0) * fpr
            p_b = p0 + (target_gap if target_gap is not None else 0.05)
            p_b = max(0.0, min(1.0, p_b))
            obs_b = p_b * tpr + (1.0 - p_b) * fpr
            result["grader_dilution"] = {
                "tpr": tpr,
                "fpr": fpr,
                "signal_retention": round(shrink, 6),
                "shrinkage_factor": round(1.0 / shrink, 4),
                "sample_size_inflation_factor": round(inflation, 4),
                "obs_pA": round(obs_a, 6),
                "obs_pB": round(obs_b, 6),
                "true_diff": round(p_b - p0, 6),
                "obs_diff": round(obs_b - obs_a, 6),
            }

    # Optional: paired winnability pre-check (Sethi 2026)
    if old_fail_count is not None:
        can_reach_005 = old_fail_count >= 6
        result["paired_winnability"] = {
            "old_fail_count": old_fail_count,
            "min_wins_for_sign_test_p_lt_005": 6,
            "best_possible_p_if_all_flipped": round(2.0 * (0.5 ** max(old_fail_count, 0)), 6),
            "feasible": can_reach_005,
        }
        if not can_reach_005:
            result["warnings"].append(
                f"CEILING_BLOCKER: 旧版仅错 {old_fail_count} 题（<6），即便新版全赢也无法达到双侧符号检验 6:0 (p=0.03125)，请先换难题。"
            )

    # Optional: Rule of Three for 0 observed safety incidents
    if zero_events_n is not None and zero_events_n > 0:
        result["zero_events_upper_bound"] = {
            "n": zero_events_n,
            "rule_of_three_95_upper": round(min(1.0, 3.0 / zero_events_n), 6),
            "exact_binomial_95_upper": round(1.0 - (0.05 ** (1.0 / zero_events_n)), 6),
        }

    # Optional: git bisect success probability
    if bisect_commits is not None and bisect_step_acc is not None:
        steps = math.ceil(math.log2(max(2, bisect_commits)))
        prob_ok = bisect_step_acc ** steps
        result["bisect_warning"] = {
            "commits": bisect_commits,
            "steps_needed": steps,
            "step_accuracy": bisect_step_acc,
            "end_to_end_accuracy": round(prob_ok, 6),
            "ok": prob_ok >= 0.90,
        }
        if prob_ok < 0.90:
            result["warnings"].append(
                f"BISECT_WARNING: {bisect_commits} 个提交需 {steps} 步判定，单步准确率 {bisect_step_acc:.1%} 下全链路找对概率仅 {prob_ok:.1%}。"
            )

    return result


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Pre-run MDE, power, non-inferiority, and narrow-parameter feasibility calculator."
    )
    p.add_argument("--mode", choices=("superiority", "non-inferiority"), default="superiority")
    p.add_argument("--design", choices=("paired", "unpaired"), default="paired")
    p.add_argument("--tasks", "-N", type=int, default=None, help="Number of independent tasks (N).")
    p.add_argument("--repeats", "-K", type=int, default=1, help="Repeats per task (K, default: 1).")
    p.add_argument("--baseline", "--p0", dest="p0", type=float, default=0.50, help="Baseline pass rate p0.")
    p.add_argument("--delta", type=float, default=None, help="Target effect size delta (superiority).")
    p.add_argument("--margin", type=float, default=None, help="Non-inferiority margin (e.g., 0.03).")
    p.add_argument(
        "--discordant-rate",
        "-d",
        type=float,
        default=None,
        help="Paired flip rate P(A != B) per repeat.",
    )
    p.add_argument(
        "--sd-diff",
        type=float,
        default=None,
        help="Direct std dev of per-task paired difference d_i = y_B,i - y_A,i.",
    )
    p.add_argument(
        "--sigma-het",
        type=float,
        default=0.0,
        help="Cross-task true effect heterogeneity std dev (Evan Miller formula).",
    )
    p.add_argument("--alpha", type=float, default=0.05, help="Significance level (default: 0.05).")
    p.add_argument("--power", type=float, default=0.80, help="Statistical power (default: 0.80).")
    p.add_argument(
        "--num-candidates",
        "-M",
        type=int,
        default=1,
        help="Number of candidates compared (Bonferroni/Holm adjustment).",
    )
    p.add_argument(
        "--one-sided",
        action="store_true",
        help="Use one-sided z_alpha instead of two-sided z_{alpha/2}.",
    )
    p.add_argument(
        "--small-param-check",
        action="store_true",
        help="Check theoretical impact ceiling for narrow parameter tweaks.",
    )
    p.add_argument(
        "--touch-rate",
        type=float,
        default=None,
        help="Fraction of historical runs entering the old/new parameter divergence gap.",
    )
    p.add_argument(
        "--local-effect",
        type=float,
        default=0.20,
        help="Assumed pass-rate lift inside touched runs (default: 0.20).",
    )
    p.add_argument("--grader-tpr", type=float, default=None, help="Grader recall (TPR) for dilution check.")
    p.add_argument("--grader-fpr", type=float, default=None, help="Grader false positive rate (FPR).")
    p.add_argument("--old-fail-count", type=int, default=None, help="Number of tasks baseline failed.")
    p.add_argument("--zero-events-n", type=int, default=None, help="N runs with 0 safety events (Rule of Three).")
    p.add_argument("--bisect-commits", type=int, default=None, help="Total commits for git bisect check.")
    p.add_argument("--bisect-step-acc", type=float, default=None, help="Per-step bisect decision accuracy.")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    res = compute_mde_power(
        mode=args.mode,
        tasks=args.tasks,
        repeats=args.repeats,
        p0=args.p0,
        delta=args.delta,
        margin=args.margin,
        discordant_rate=args.discordant_rate,
        sd_diff=args.sd_diff,
        sigma_het=args.sigma_het,
        design=args.design,
        alpha=args.alpha,
        power=args.power,
        num_candidates=args.num_candidates,
        one_sided=args.one_sided,
        small_param_check=args.small_param_check,
        touch_rate=args.touch_rate,
        local_effect=args.local_effect,
        grader_tpr=args.grader_tpr,
        grader_fpr=args.grader_fpr,
        old_fail_count=args.old_fail_count,
        zero_events_n=args.zero_events_n,
        bisect_commits=args.bisect_commits,
        bisect_step_acc=args.bisect_step_acc,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"Mode: {res['mode']} | Design: {res['design']} | p0={res['baseline_p0']:.3f} | K={res['repeats_per_task']}")
        print(
            f"alpha={res['alpha']} (effective={res['alpha_effective']:.5f}, M={res['num_candidates']}, "
            f"one_sided={res['one_sided']}) | power={res['power']:.2f} | z_mult={res['z_multiplier']:.4f}"
        )
        print(
            f"Paired effective SD/task={res['paired_effective_sd_per_task']:.4f} ({res['paired_variance_source']}) | "
            f"Unpaired effective SD/arm={res['unpaired_effective_sd_per_arm']:.4f}"
        )
        if "mde" in res:
            print(
                f"MDE @ N={res['tasks']}×K={res['repeats_per_task']}: {res['mde']:.4f} "
                f"(paired={res['mde_paired']:.4f}, unpaired={res['mde_unpaired']:.4f})"
            )
        if "required_tasks" in res:
            gap_key = "margin" if res["mode"] == "non-inferiority" else "delta"
            print(
                f"Required tasks for {gap_key}={res[gap_key]:.4f}: "
                f"paired={res['required_tasks_paired']} | unpaired/arm={res['required_tasks_unpaired_per_arm']} "
                f"(paired saves {res['paired_savings_ratio']:.2f}x)"
            )
        if "null_pass_probability" in res:
            print(f"Null pass probability (true diff=0): {res['null_pass_probability']:.1%}")
        if "achieved_power" in res:
            print(f"Achieved power at N={res['tasks']}: {res['achieved_power']:.1%}")
        if "small_param_check" in res:
            sp = res["small_param_check"]
            print(f"[SMALL_PARAM_CHECK] {sp['verdict']}: {sp['recommendation']}")
        if "grader_dilution" in res and "sample_size_inflation_factor" in res["grader_dilution"]:
            gd = res["grader_dilution"]
            print(
                f"[GRADER_DILUTION] true_diff={gd['true_diff']:.4f} -> obs_diff={gd['obs_diff']:.4f} "
                f"(shrinkage={gd['shrinkage_factor']:.2f}x, sample inflation={gd['sample_size_inflation_factor']:.2f}x)"
            )
        if "zero_events_upper_bound" in res:
            zb = res["zero_events_upper_bound"]
            print(
                f"[RULE_OF_THREE] 0/{zb['n']} -> 95% upper bound ≈ {zb['rule_of_three_95_upper']:.4f} "
                f"(exact={zb['exact_binomial_95_upper']:.4f})"
            )
        for w in res["warnings"]:
            print(f"WARNING: {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
