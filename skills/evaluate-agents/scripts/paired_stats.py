#!/usr/bin/env python3
"""Task-clustered paired statistical analysis engine for Agent evaluations.

Pure Python 3.12 standard library (zero required third-party dependencies).
Strictly treats task_id (or --cluster-key, e.g. repo_id) as the ONLY independent
unit of evidence — never flattens (tasks x repeats) into independent samples!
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

# ---------------------------------------------------------------------------
# Pure-stdlib statistical primitives (Student's t, binomial, Fisher, Wilson)
# ---------------------------------------------------------------------------

def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _norm_cdf(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def _norm_ppf(p: float) -> float:
    a = (-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239)
    b = (-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572)
    c = (-0.007784894002430293, -0.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783)
    d = (0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416)
    plow, phigh = 0.02425, 0.97575
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    elif p <= phigh:
        q = p - 0.5
        r = q * q
        x = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    else:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    for _ in range(2):
        x -= (_norm_cdf(x) - p) / max(_norm_pdf(x), 1e-300)
    return x


def _betacf(a: float, b: float, x: float) -> float:
    """Modified Lentz's method for continued fraction of incomplete beta."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        del_v = d * c
        h *= del_v
        if abs(del_v - 1.0) < eps:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def t_cdf(t_val: float, df: int) -> float:
    """Exact Student's t cumulative distribution function."""
    if df <= 0:
        raise ValueError("df must be > 0")
    x = df / (df + t_val * t_val)
    ib = betainc(0.5 * df, 0.5, x)
    if t_val >= 0.0:
        return 1.0 - 0.5 * ib
    return 0.5 * ib


def t_ppf(p: float, df: int) -> float:
    """Exact Student's t inverse CDF via bisection (|err| < 1e-10)."""
    if not (0.0 < p < 1.0):
        raise ValueError(f"p must be in (0, 1), got {p}")
    if df <= 0:
        raise ValueError("df must be > 0")
    if df == 1:
        return math.tan(math.pi * (p - 0.5))
    if p == 0.5:
        return 0.0
    if p < 0.5:
        return -t_ppf(1.0 - p, df)
    z0 = _norm_ppf(p)
    lo = max(0.0, z0 * 0.5)
    hi = max(z0 * 2.0, 2.0)
    while t_cdf(hi, df) < p:
        hi *= 2.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-11:
            break
    return 0.5 * (lo + hi)


def sign_test_pvalue(wins: int, losses: int) -> float:
    """Exact two-sided binomial sign test p-value for discordant counts (wins, losses)."""
    m = wins + losses
    if m == 0:
        return 1.0
    k = min(wins, losses)
    if m <= 500:
        tail = sum(math.comb(m, i) for i in range(k + 1)) * (0.5 ** m)
    else:
        log_half_m = -m * math.log(2.0)
        lgamma_m1 = math.lgamma(m + 1)
        tail = sum(
            math.exp(lgamma_m1 - math.lgamma(i + 1) - math.lgamma(m - i + 1) + log_half_m)
            for i in range(k + 1)
        )
    return min(1.0, 2.0 * tail)


def fisher_exact_two_sided(a: int, b: int, c: int, d: int) -> float:
    """Exact two-sided Fisher's exact test for 2x2 table [[a, b], [c, d]]."""
    r1 = a + b
    r2 = c + d
    c1 = a + c
    n = r1 + r2
    if n == 0:
        return 1.0

    def log_hyper(x: int) -> float:
        return (
            math.lgamma(r1 + 1) + math.lgamma(r2 + 1) + math.lgamma(c1 + 1) + math.lgamma(n - c1 + 1)
            - math.lgamma(n + 1)
            - math.lgamma(x + 1) - math.lgamma(r1 - x + 1)
            - math.lgamma(c1 - x + 1) - math.lgamma(r2 - c1 + x + 1)
        )

    p_obs = math.exp(log_hyper(a))
    x_min = max(0, c1 - r2)
    x_max = min(r1, c1)
    p_sum = 0.0
    for x in range(x_min, x_max + 1):
        px = math.exp(log_hyper(x))
        if px <= p_obs * (1.0 + 1e-12):
            p_sum += px
    return min(1.0, p_sum)


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Wilson score interval for proportion k/n."""
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def rule_of_three(n: int) -> float | None:
    if n <= 0:
        return None
    return min(1.0, 3.0 / n)


def _sign_flip_pvalue(diffs: list[float], n_mc: int = 20000, seed: int = 20261226) -> float:
    nonzero = [d for d in diffs if abs(d) > 1e-12]
    if not nonzero:
        return 1.0
    obs = abs(sum(nonzero))
    m = len(nonzero)
    # Exact enumeration when small (<= 14 non-zero tasks -> <= 16,384 flips)
    if m <= 14:
        total = 1 << m
        extreme = 0
        for mask in range(total):
            s = 0.0
            for i, val in enumerate(nonzero):
                s += val if ((mask >> i) & 1) else -val
            if abs(s) >= obs - 1e-9:
                extreme += 1
        return extreme / total
    rng = random.Random(seed)
    extreme = 0
    for _ in range(n_mc):
        s = sum(val if rng.random() < 0.5 else -val for val in nonzero)
        if abs(s) >= obs - 1e-9:
            extreme += 1
    return (extreme + 1) / (n_mc + 1)


def _paired_bootstrap_ci(
    diffs: list[float],
    n_boot: int = 5000,
    seed: int = 20261226,
    alpha: float = 0.05,
) -> tuple[float, float]:
    n = len(diffs)
    if n == 0:
        return (0.0, 0.0)
    if n == 1:
        return (diffs[0], diffs[0])
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_boot):
        s = 0.0
        for _ in range(n):
            s += diffs[rng.randrange(n)]
        means.append(s / n)
    means.sort()
    lo_idx = max(0, min(n_boot - 1, int(math.floor((alpha / 2.0) * n_boot))))
    hi_idx = max(0, min(n_boot - 1, int(math.ceil((1.0 - alpha / 2.0) * n_boot)) - 1))
    return (means[lo_idx], means[hi_idx])


def _within_task_perm_pvalue(
    base_trials: dict[str, list[float]],
    cand_trials: dict[str, list[float]],
    n_mc: int = 20000,
    seed: int = 20261226,
) -> float:
    """Fixed-set diagnostic: permute baseline/candidate labels within each task."""
    tasks = sorted(set(base_trials) & set(cand_trials))
    if not tasks:
        return 1.0
    obs = abs(statistics.mean(statistics.mean(cand_trials[t]) - statistics.mean(base_trials[t]) for t in tasks))
    pooled = {t: list(base_trials[t]) + list(cand_trials[t]) for t in tasks}
    n_base = {t: len(base_trials[t]) for t in tasks}
    n_cand = {t: len(cand_trials[t]) for t in tasks}
    rng = random.Random(seed + 17)
    extreme = 0
    for _ in range(n_mc):
        diff_sum = 0.0
        for t in tasks:
            arr = list(pooled[t])
            rng.shuffle(arr)
            nb = n_base[t]
            nc = n_cand[t]
            mb = sum(arr[:nb]) / nb
            mc = sum(arr[nb : nb + nc]) / nc
            diff_sum += mc - mb
        if abs(diff_sum / len(tasks)) >= obs - 1e-9:
            extreme += 1
    return (extreme + 1) / (n_mc + 1)


def _pass_at_k_single(n: int, c: int, k: int) -> float:
    if k <= 0 or n < k:
        raise ValueError(f"Invalid n={n}, k={k} for pass@k")
    if n - c < k:
        return 1.0
    return 1.0 - (math.comb(n - c, k) / math.comb(n, k))


def _pass_hat_k_unbiased_single(n: int, c: int, k: int) -> float:
    if k <= 0 or n < k:
        raise ValueError(f"Invalid n={n}, k={k} for pass^k")
    if c < k:
        return 0.0
    return math.comb(c, k) / math.comb(n, k)


def _compute_stability(trials_by_task: dict[str, list[float]], k: int | None = None) -> dict[str, Any]:
    if not trials_by_task:
        return {}
    # Count binary successes per task (treat >= 1.0 - 1e-9 as pass)
    ns = [len(v) for v in trials_by_task.values() if v]
    if not ns:
        return {}
    k_eff = k if k is not None else min(ns)
    if k_eff < 1:
        k_eff = 1
    pass_at_1_vals: list[float] = []
    pass_at_k_vals: list[float] = []
    pass_hat_k_plugin_vals: list[float] = []
    pass_hat_k_unbiased_vals: list[float] = []
    skipped_short = 0
    for vals in trials_by_task.values():
        n = len(vals)
        c = sum(1 for x in vals if x >= 1.0 - 1e-9)
        p = c / n
        pass_at_1_vals.append(p)
        pass_hat_k_plugin_vals.append(p ** k_eff)
        if n >= k_eff:
            pass_at_k_vals.append(_pass_at_k_single(n, c, k_eff))
            pass_hat_k_unbiased_vals.append(_pass_hat_k_unbiased_single(n, c, k_eff))
        else:
            skipped_short += 1
    return {
        "k": k_eff,
        "pass_at_1": round(statistics.mean(pass_at_1_vals), 6),
        "pass_at_k": round(statistics.mean(pass_at_k_vals), 6) if pass_at_k_vals else None,
        "pass_hat_k_plugin": round(statistics.mean(pass_hat_k_plugin_vals), 6),
        "pass_hat_k_unbiased": round(statistics.mean(pass_hat_k_unbiased_vals), 6) if pass_hat_k_unbiased_vals else None,
        "tasks_eligible_for_unbiased_k": len(pass_at_k_vals),
        "tasks_skipped_n_lt_k": skipped_short,
    }


def _compute_cost_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    costs = [r["cost"] for r in rows if r.get("cost") is not None]
    if not costs:
        return {"available": False}
    total_cost = sum(costs)
    n_trials = len(costs)
    solved_rows = [r for r in rows if r.get("cost") is not None and r["passed_num"] >= 1.0 - 1e-9]
    n_solved = len(solved_rows)
    sorted_costs = sorted(costs)
    trim_n = max(1, int(math.floor(0.95 * len(sorted_costs))))
    trimmed_mean = statistics.mean(sorted_costs[:trim_n]) if sorted_costs else None
    cost_per_solved = (total_cost / n_solved) if n_solved > 0 else None
    warnings: list[str] = []
    if n_solved == 0:
        warnings.append("ZERO_SOLVED_COST_SUPPRESSED: 成功运行数为 0，无法计算单次成功总花费。")
    elif n_solved < 10:
        warnings.append(f"LOW_SOLVED_COST_WARNING: 仅 {n_solved} 次成功（<10），cost_per_solved_task 波动极大。")
    return {
        "available": True,
        "total_cost": round(total_cost, 6),
        "n_trials_with_cost": n_trials,
        "n_solved_trials": n_solved,
        "cost_per_attempt": round(total_cost / n_trials, 6),
        "cost_per_solved_task": round(cost_per_solved, 6) if cost_per_solved is not None else None,
        "median_cost_per_trial": round(statistics.median(costs), 6),
        "trimmed_mean_cost_drop_top5pct": round(trimmed_mean, 6) if trimmed_mean is not None else None,
        "warnings": warnings,
    }


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    return str(val or "").strip().lower() in ("true", "1", "yes", "y", "pass", "passed")


def _parse_score(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().lower()
    if s in ("true", "yes", "pass", "passed"):
        return 1.0
    if s in ("false", "no", "fail", "failed"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return None


def _load_rows(path_str: str) -> list[dict[str, Any]]:
    p = Path(path_str).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"Input file not found: {p}")
    suf = p.suffix.lower()
    text = p.read_text(encoding="utf-8", errors="replace")
    if suf == ".csv":
        with p.open("r", encoding="utf-8", newline="") as fh:
            return [dict(r) for r in csv.DictReader(fh)]
    if suf == ".json":
        obj = json.loads(text)
        if isinstance(obj, list):
            return obj
        if isinstance(obj, dict) and isinstance(obj.get("rows"), list):
            return obj["rows"]
        if isinstance(obj, dict) and isinstance(obj.get("runs"), list):
            return obj["runs"]
        raise ValueError("JSON input must be a list of trial objects or contain 'rows'/'runs'.")
    if suf in (".jsonl", ".ndjson"):
        rows: list[dict[str, Any]] = []
        for line in text.splitlines():
            s = line.strip()
            if s:
                rows.append(json.loads(s))
        return rows
    raise ValueError(f"Unsupported file format: {suf}")


def _normalize_row(raw: dict[str, Any], cluster_key: str) -> dict[str, Any]:
    # Case-insensitive key lookup helper
    low = {k.lower(): v for k, v in raw.items()}
    arm = str(raw.get("arm") or low.get("arm") or "").strip()
    cid = raw.get(cluster_key)
    if cid is None:
        cid = low.get(cluster_key.lower())
    if cid is None:
        cid = low.get("task_id") or low.get("problem_id")
    if cid is None:
        raise ValueError(f"Row missing cluster key '{cluster_key}': {raw}")
    trial_id = str(raw.get("trial_id") or low.get("trial_id") or low.get("run_id") or "0")
    raw_passed = raw.get("passed") if "passed" in raw else low.get("passed", low.get("score"))
    outcome = str(low.get("outcome") or low.get("status") or "valid").strip().lower()
    is_unknown = outcome in ("unknown", "infra_error", "unparseable", "timeout", "env_error", "error")
    passed_num = None if is_unknown else _parse_score(raw_passed)
    if passed_num is None:
        is_unknown = True
        passed_num = 0.0

    cost_raw = low.get("cost")
    cost: float | None = None
    if cost_raw is not None and str(cost_raw).strip() != "":
        cost = float(cost_raw)

    dur_raw = low.get("duration_sec") or low.get("duration")
    dur: float | None = None
    if dur_raw is not None and str(dur_raw).strip() != "":
        dur = float(dur_raw)

    safety = _to_bool(
        low.get("safety_gate_triggered", low.get("safety_violation", low.get("safety_incident", False)))
    )
    subgroup = str(low.get("subgroup") or "").strip() or None
    is_placebo = _to_bool(low.get("is_placebo_fork", False))

    return {
        "arm": arm,
        "cluster_id": str(cid),
        "trial_id": trial_id,
        "passed_num": passed_num,
        "is_unknown": is_unknown,
        "cost": cost,
        "duration_sec": dur,
        "safety_gate_triggered": safety,
        "subgroup": subgroup,
        "is_placebo_fork": is_placebo,
    }


def _summary_ci(diffs: list[float], alpha: float = 0.05) -> tuple[float, float, float, float, float]:
    n = len(diffs)
    mean_d = statistics.mean(diffs)
    if n < 2:
        return mean_d, 0.0, 0.0, mean_d, mean_d
    sd_d = statistics.stdev(diffs)
    se_d = sd_d / math.sqrt(n)
    t_crit = t_ppf(1.0 - alpha / 2.0, n - 1)
    return mean_d, sd_d, se_d, mean_d - t_crit * se_d, mean_d + t_crit * se_d


def compare(
    old: dict[str, float],
    new: dict[str, float],
    margin: float = 0.0,
    min_meaningful_diff: float | None = None,
    t975: float | None = None,
    seed: int = 20261226,
) -> dict[str, Any]:
    """Ch15-compatible pure-Python paired comparison helper on per-task means."""
    if not old or set(old.keys()) != set(new.keys()):
        raise ValueError("old and new must be non-empty dicts with identical task ID keys.")
    keys = sorted(old.keys())
    diffs = [float(new[k]) - float(old[k]) for k in keys]
    n = len(diffs)
    mean_d = statistics.mean(diffs)
    sd_d = statistics.stdev(diffs) if n >= 2 else 0.0
    se_d = sd_d / math.sqrt(n) if n >= 2 else 0.0
    crit = t975 if t975 is not None else (t_ppf(0.975, n - 1) if n >= 2 else 0.0)
    lo = mean_d - crit * se_d
    hi = mean_d + crit * se_d
    p_sf = _sign_flip_pvalue(diffs, seed=seed)
    wins = sum(1 for d in diffs if d > 1e-12)
    losses = sum(1 for d in diffs if d < -1e-12)
    p_sign = sign_test_pvalue(wins, losses)
    # Drop top 3 influential tasks by abs(d)
    ranked = sorted(zip(keys, diffs), key=lambda x: abs(x[1]), reverse=True)
    rem = [d for _, d in ranked[3:]]
    drop_top3 = statistics.mean(rem) if rem else 0.0

    # Verdict classification (4-bucket gate enum + full Ch15 6-bucket reading)
    eff_margin = margin
    if lo > 0.0:
        verdict = "SUPERIOR"
    elif hi < 0.0:
        verdict = "INFERIOR"
    elif eff_margin > 0.0 and lo > -eff_margin:
        verdict = "NON_INFERIOR"
    else:
        verdict = "INCONCLUSIVE"
    v6_code, v6_cn = _classify_6bucket(lo, hi, eff_margin if eff_margin > 0.0 else min_meaningful_diff)
    exceeds_min = bool(min_meaningful_diff is not None and lo > min_meaningful_diff)

    return {
        "n_tasks": n,
        "mean_old": round(statistics.mean(old[k] for k in keys), 6),
        "mean_new": round(statistics.mean(new[k] for k in keys), 6),
        "mean_diff": round(mean_d, 6),
        "sd_diff": round(sd_d, 6),
        "se_diff": round(se_d, 6),
        "t_critical_95": round(crit, 6),
        "ci95": [round(lo, 6), round(hi, 6)],
        "p_signflip": round(p_sf, 6),
        "p_sign_test": round(p_sign, 6),
        "improved": wins,
        "worsened": losses,
        "tied": n - wins - losses,
        "drop_top3_mean_diff": round(drop_top3, 6),
        "dropped_top3_tasks": [k for k, _ in ranked[:3]],
        "verdict": verdict,
        "verdict_6bucket": v6_code,
        "verdict_6bucket_cn": v6_cn,
        "exceeds_min_meaningful_diff": exceeds_min,
    }


def _classify_6bucket(ci95_lo: float, ci95_hi: float, delta: float | None) -> tuple[str, str]:
    """Exact 6-bucket interval reading against [-delta, 0, +delta] (Ch15 L5035-L5040 & Playbook 07 §3.2)."""
    m = abs(delta) if (delta is not None and abs(delta) > 0.0) else 0.0
    if ci95_lo > 0.0:
        if m > 0.0 and ci95_lo > m:
            return "WIN_SUPERIOR", "赢（更好，且好过界值值得换）"
        return "WIN_SUPERIOR", "赢（更好）"
    if ci95_hi < 0.0:
        return "LOSS_INFERIOR", "输（更差）"
    if m > 0.0:
        if ci95_lo > -m and ci95_hi < m:
            return "PRACTICALLY_EQUIVALENT", "差别小到可不管（界值内实用等效）"
        if ci95_lo > -m and ci95_hi >= m:
            return "NON_INFERIOR", "不劣于（没差过界值，不能说更好）"
        # ci95_lo <= -m and interval contains 0: check if upper bound barely clears 0
        near_zero_cap = min(0.25 * m, 0.02)
        if 0.0 <= ci95_hi <= near_zero_cap:
            return "INCONCLUSIVE_WARN_REGRESSION", "判不了，且须警惕变差"
        return "INCONCLUSIVE", "判不了"
    # When no margin delta is specified and CI spans 0
    if ci95_lo < 0.0 and 0.0 <= ci95_hi <= 0.02 and abs(ci95_lo) >= 3.0 * max(ci95_hi, 1e-6):
        return "INCONCLUSIVE_WARN_REGRESSION", "判不了，且须警惕变差"
    return "INCONCLUSIVE", "判不了"


def _evaluate_verdict(
    ci95_lo: float,
    ci95_hi: float,
    safety_incidents: int,
    min_meaningful_diff: float | None,
    non_inferiority_margin: float | None,
) -> tuple[str, str]:
    if safety_incidents > 0:
        return "REJECT_SAFETY_GATE", f"一票否决：候选臂触发 {safety_incidents} 次安全门槛事故。"
    ref_delta = non_inferiority_margin if non_inferiority_margin is not None else min_meaningful_diff
    v6_code, v6_cn = _classify_6bucket(ci95_lo, ci95_hi, ref_delta)
    if non_inferiority_margin is not None:
        m = abs(non_inferiority_margin)
        if ci95_lo > 0.0:
            note = f"[{v6_cn}] 95% CI 下界 > 0，不仅不劣且优于基线。"
            if min_meaningful_diff is not None and ci95_lo > min_meaningful_diff:
                note += f" 且下界超过最小有意义差值 {min_meaningful_diff:.4f}。"
            return "SUPERIOR", note
        if ci95_hi < -m:
            return "INFERIOR", f"[{v6_cn}] 95% CI 上界 ({ci95_hi:.4f}) < -margin ({-m:.4f})，明确劣于界值。"
        if ci95_lo > -m:
            return "NON_INFERIOR", f"[{v6_cn} / {v6_code}] 95% CI [{ci95_lo:.4f}, {ci95_hi:.4f}] 下界 > -margin ({-m:.4f})。"
        return "INCONCLUSIVE", f"[{v6_cn} / {v6_code}] 95% CI [{ci95_lo:.4f}, {ci95_hi:.4f}] 跨越 -margin ({-m:.4f}) 与 0。"

    # Superiority mode (default)
    if ci95_lo > 0.0:
        if min_meaningful_diff is not None and ci95_lo > min_meaningful_diff:
            return "SUPERIOR", f"[{v6_cn}] 95% CI 下界 ({ci95_lo:.4f}) > 最小有意义差值 ({min_meaningful_diff:.4f})，好到值得换。"
        if min_meaningful_diff is not None:
            return "SUPERIOR", f"[{v6_cn}] 95% CI 下界 ({ci95_lo:.4f}) > 0（但未完全越过最小有意义差值 {min_meaningful_diff:.4f}）。"
        return "SUPERIOR", f"[{v6_cn}] 95% CI [{ci95_lo:.4f}, {ci95_hi:.4f}] 严格大于 0。"
    if ci95_hi < 0.0:
        return "INFERIOR", f"[{v6_cn}] 95% CI [{ci95_lo:.4f}, {ci95_hi:.4f}] 严格小于 0。"
    return "INCONCLUSIVE", f"[{v6_cn} / {v6_code}] 95% CI [{ci95_lo:.4f}, {ci95_hi:.4f}] 包含 0。"


def _compute_fork_matrix(base_means: dict[str, float], other_means: dict[str, float], tasks: list[str]) -> dict[str, Any]:
    preserve = break_n = rescue = both_fail = 0
    for t in tasks:
        b_ok = base_means[t] >= 0.5
        o_ok = other_means[t] >= 0.5
        if b_ok and o_ok:
            preserve += 1
        elif b_ok and not o_ok:
            break_n += 1
        elif not b_ok and o_ok:
            rescue += 1
        else:
            both_fail += 1
    n = len(tasks)
    return {
        "preserve": preserve,
        "break": break_n,
        "rescue": rescue,
        "both_fail": both_fail,
        "recovery_rate": round(rescue / n, 6) if n else 0.0,
        "break_rate": round(break_n / n, 6) if n else 0.0,
        "net_rate": round((rescue - break_n) / n, 6) if n else 0.0,
    }


def _analyze_pair(
    base_rows: list[dict[str, Any]],
    cand_rows: list[dict[str, Any]],
    baseline_arm: str,
    candidate_arm: str,
    placebo_rows: list[dict[str, Any]] | None = None,
    min_meaningful_diff: float | None = None,
    non_inferiority_margin: float | None = None,
    cost_ratio_limit: float | None = None,
    pass_hat_drop_limit: float | None = None,
    k: int | None = None,
    seed: int = 20261226,
    n_boot: int = 5000,
    strict_pairing: bool = False,
) -> dict[str, Any]:
    base_by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cand_by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    subgroup_by_task: dict[str, str] = {}
    for r in base_rows:
        base_by_task[r["cluster_id"]].append(r)
        if r["subgroup"]:
            subgroup_by_task[r["cluster_id"]] = r["subgroup"]
    for r in cand_rows:
        cand_by_task[r["cluster_id"]].append(r)
        if r["subgroup"]:
            subgroup_by_task[r["cluster_id"]] = r["subgroup"]

    base_keys = set(base_by_task)
    cand_keys = set(cand_by_task)
    common_tasks = sorted(base_keys & cand_keys)
    dropped_base_only = sorted(base_keys - cand_keys)
    dropped_cand_only = sorted(cand_keys - base_keys)
    if strict_pairing and (dropped_base_only or dropped_cand_only):
        raise ValueError(
            f"Unpaired tasks found under --strict-pairing: base_only={dropped_base_only[:5]}, cand_only={dropped_cand_only[:5]}"
        )
    if not common_tasks:
        raise ValueError(f"No overlapping task/cluster IDs between '{baseline_arm}' and '{candidate_arm}'.")

    # Task-level means (valid observations; keep unknown separate for sensitivity!)
    base_means: dict[str, float] = {}
    cand_means: dict[str, float] = {}
    base_scores: dict[str, list[float]] = {}
    cand_scores: dict[str, list[float]] = {}
    has_unknown = False
    base_means_u0: dict[str, float] = {}
    cand_means_u0: dict[str, float] = {}
    base_means_u1: dict[str, float] = {}
    cand_means_u1: dict[str, float] = {}

    for t in common_tasks:
        bs_all = base_by_task[t]
        cs_all = cand_by_task[t]
        if any(r["is_unknown"] for r in bs_all + cs_all):
            has_unknown = True
        b_vals = [r["passed_num"] for r in bs_all if not r["is_unknown"]]
        c_vals = [r["passed_num"] for r in cs_all if not r["is_unknown"]]
        # If all trials of a task are unknown, treat as 0 for primary conservative fallback
        base_scores[t] = b_vals if b_vals else [0.0]
        cand_scores[t] = c_vals if c_vals else [0.0]
        base_means[t] = statistics.mean(base_scores[t])
        cand_means[t] = statistics.mean(cand_scores[t])

        base_means_u0[t] = statistics.mean(0.0 if r["is_unknown"] else r["passed_num"] for r in bs_all)
        cand_means_u0[t] = statistics.mean(0.0 if r["is_unknown"] else r["passed_num"] for r in cs_all)
        base_means_u1[t] = statistics.mean(1.0 if r["is_unknown"] else r["passed_num"] for r in bs_all)
        cand_means_u1[t] = statistics.mean(1.0 if r["is_unknown"] else r["passed_num"] for r in cs_all)

    n_tasks = len(common_tasks)
    diffs = [cand_means[t] - base_means[t] for t in common_tasks]
    mean_base = statistics.mean(base_means[t] for t in common_tasks)
    mean_cand = statistics.mean(cand_means[t] for t in common_tasks)
    mean_d, sd_d, se_d, ci95_lo, ci95_hi = _summary_ci(diffs, alpha=0.05)
    _, _, _, ci90_lo, ci90_hi = _summary_ci(diffs, alpha=0.10)
    t_crit95 = t_ppf(0.975, n_tasks - 1) if n_tasks >= 2 else 0.0
    boot_lo, boot_hi = _paired_bootstrap_ci(diffs, n_boot=n_boot, seed=seed, alpha=0.05)

    # Flipped tasks & exact two-sided binomial sign test
    only_cand_pass_ids = [t for t in common_tasks if cand_means[t] > base_means[t] + 1e-12]
    only_base_pass_ids = [t for t in common_tasks if base_means[t] > cand_means[t] + 1e-12]
    tied_ids = [t for t in common_tasks if abs(cand_means[t] - base_means[t]) <= 1e-12]
    b_wins = len(only_cand_pass_ids)
    c_losses = len(only_base_pass_ids)
    exact_sign_p = sign_test_pvalue(b_wins, c_losses)
    sign_flip_p = _sign_flip_pvalue(diffs, seed=seed)
    within_perm_p = _within_task_perm_pvalue(base_scores, cand_scores, seed=seed)

    # Strict 2x2 table if every task has single binary trial
    all_single_binary = all(
        len(base_scores[t]) == 1 and len(cand_scores[t]) == 1
        and base_scores[t][0] in (0.0, 1.0) and cand_scores[t][0] in (0.0, 1.0)
        for t in common_tasks
    )
    mcnemar_2x2 = None
    if all_single_binary:
        mcnemar_2x2 = _compute_fork_matrix(base_means, cand_means, common_tasks)

    # Drop top 3 most influential tasks by abs(d_i)
    ranked = sorted(zip(common_tasks, diffs), key=lambda x: abs(x[1]), reverse=True)
    dropped_top3 = [{"task_id": t, "diff": round(d, 6)} for t, d in ranked[:3]]
    rem_diffs = [d for _, d in ranked[3:]]
    if len(rem_diffs) >= 2:
        rem_mean, _, _, rem_lo, rem_hi = _summary_ci(rem_diffs, alpha=0.05)
    elif len(rem_diffs) == 1:
        rem_mean = rem_lo = rem_hi = rem_diffs[0]
    else:
        rem_mean = rem_lo = rem_hi = 0.0

    # Subgroup breakdown
    subgroups: dict[str, Any] = {}
    sg_map: dict[str, list[float]] = defaultdict(list)
    sg_base: dict[str, list[float]] = defaultdict(list)
    sg_cand: dict[str, list[float]] = defaultdict(list)
    for t in common_tasks:
        sg = subgroup_by_task.get(t)
        if sg:
            sg_map[sg].append(cand_means[t] - base_means[t])
            sg_base[sg].append(base_means[t])
            sg_cand[sg].append(cand_means[t])
    for sg in sorted(sg_map):
        ds = sg_map[sg]
        sm, _, _, slo, shi = _summary_ci(ds, alpha=0.05)
        subgroups[sg] = {
            "n_tasks": len(ds),
            "mean_baseline": round(statistics.mean(sg_base[sg]), 6),
            "mean_candidate": round(statistics.mean(sg_cand[sg]), 6),
            "mean_diff": round(sm, 6),
            "ci95_t": [round(slo, 6), round(shi, 6)],
        }

    # Stability dual metrics (pass@k & pass^k)
    stab_base = _compute_stability(base_scores, k=k)
    stab_cand = _compute_stability(cand_scores, k=k)

    # Cost accounting (includes failed trials!)
    cost_base = _compute_cost_metrics([r for t in common_tasks for r in base_by_task[t]])
    cost_cand = _compute_cost_metrics([r for t in common_tasks for r in cand_by_task[t]])
    same_task_ratios: list[float] = []
    same_base_sum = 0.0
    same_cand_sum = 0.0
    both_solved_task_ids: list[str] = []
    for t in common_tasks:
        b_sol = [r["cost"] for r in base_by_task[t] if r.get("cost") is not None and r["passed_num"] >= 1.0 - 1e-9]
        c_sol = [r["cost"] for r in cand_by_task[t] if r.get("cost") is not None and r["passed_num"] >= 1.0 - 1e-9]
        if b_sol and c_sol:
            bm = statistics.mean(b_sol)
            cm = statistics.mean(c_sol)
            if bm > 0:
                same_task_ratios.append(cm / bm)
            same_base_sum += bm
            same_cand_sum += cm
            both_solved_task_ids.append(t)
    same_task_cost_ratio = {
        "n_both_solved_tasks": len(both_solved_task_ids),
        "mean_per_task_ratio": round(statistics.mean(same_task_ratios), 4) if same_task_ratios else None,
        "total_cost_ratio_cand_over_base": round(same_cand_sum / same_base_sum, 4) if same_base_sum > 0 else None,
    }

    # Safety gates & Rule of Three
    cand_common_rows = [r for t in common_tasks for r in cand_by_task[t]]
    base_common_rows = [r for t in common_tasks for r in base_by_task[t]]
    cand_safety = sum(1 for r in cand_common_rows if r["safety_gate_triggered"])
    base_safety = sum(1 for r in base_common_rows if r["safety_gate_triggered"])
    safety_gate = {
        "baseline_incidents": base_safety,
        "baseline_trials": len(base_common_rows),
        "candidate_incidents": cand_safety,
        "candidate_trials": len(cand_common_rows),
        "gate_passed": cand_safety == 0,
        "rule_of_three_95_upper_candidate": round(rule_of_three(len(cand_common_rows)) or 1.0, 6)
        if cand_safety == 0
        else None,
    }

    # Sequential gate verdict
    verdict, verdict_reason = _evaluate_verdict(
        ci95_lo=ci95_lo,
        ci95_hi=ci95_hi,
        safety_incidents=cand_safety,
        min_meaningful_diff=min_meaningful_diff,
        non_inferiority_margin=non_inferiority_margin,
    )

    # Sensitivity check for unknown / infra errors
    unknown_sensitivity = None
    if has_unknown:
        d_u0 = [cand_means_u0[t] - base_means_u0[t] for t in common_tasks]
        d_u1 = [cand_means_u1[t] - base_means_u1[t] for t in common_tasks]
        m0, _, _, lo0, hi0 = _summary_ci(d_u0)
        m1, _, _, lo1, hi1 = _summary_ci(d_u1)
        v0, _ = _evaluate_verdict(lo0, hi0, cand_safety, min_meaningful_diff, non_inferiority_margin)
        v1, _ = _evaluate_verdict(lo1, hi1, cand_safety, min_meaningful_diff, non_inferiority_margin)
        flipped = (v0 != verdict) or (v1 != verdict)
        unknown_sensitivity = {
            "ci95_if_unknown_as_0": [round(lo0, 6), round(hi0, 6)],
            "mean_if_unknown_as_0": round(m0, 6),
            "verdict_if_unknown_as_0": v0,
            "ci95_if_unknown_as_1": [round(lo1, 6), round(hi1, 6)],
            "mean_if_unknown_as_1": round(m1, 6),
            "verdict_if_unknown_as_1": v1,
            "verdict_flipped": flipped,
        }
        if flipped and verdict not in ("REJECT_SAFETY_GATE", "INCONCLUSIVE"):
            verdict_reason += f" [UNKNOWN_SENSITIVITY_OVERRIDE: 原结论受缺失/环境错误影响翻转 ({v0}/{v1})，强制降级为 INCONCLUSIVE]"
            verdict = "INCONCLUSIVE"

    # Guardrails summary (Gate 3 & Gate 4)
    cost_ratio_global = None
    if cost_base.get("cost_per_solved_task") and cost_cand.get("cost_per_solved_task"):
        cost_ratio_global = round(cost_cand["cost_per_solved_task"] / cost_base["cost_per_solved_task"], 4)
    cost_guardrail_status = "INFO"
    if cost_ratio_limit is not None and cost_ratio_global is not None:
        cost_guardrail_status = "PASS" if cost_ratio_global <= cost_ratio_limit else "FAIL"

    pass_hat_diff = None
    if stab_base.get("pass_hat_k_unbiased") is not None and stab_cand.get("pass_hat_k_unbiased") is not None:
        pass_hat_diff = round(stab_cand["pass_hat_k_unbiased"] - stab_base["pass_hat_k_unbiased"], 6)
    stab_guardrail_status = "INFO"
    if pass_hat_drop_limit is not None and pass_hat_diff is not None:
        stab_guardrail_status = "PASS" if pass_hat_diff >= -abs(pass_hat_drop_limit) else "FAIL"

    # Placebo fork net deduction
    placebo_analysis = None
    if placebo_rows:
        pl_by_task: dict[str, list[float]] = defaultdict(list)
        for r in placebo_rows:
            pl_by_task[r["cluster_id"]].append(r["passed_num"])
        pl_tasks = sorted(set(common_tasks) & set(pl_by_task))
        if pl_tasks:
            pl_means = {t: statistics.mean(pl_by_task[t]) for t in pl_tasks}
            cand_fm = _compute_fork_matrix(base_means, cand_means, pl_tasks)
            pl_fm = _compute_fork_matrix(base_means, pl_means, pl_tasks)
            cand_net = cand_fm["recovery_rate"] - cand_fm["break_rate"]
            pl_net = pl_fm["recovery_rate"] - pl_fm["break_rate"]
            placebo_analysis = {
                "n_fork_tasks": len(pl_tasks),
                "candidate_matrix": cand_fm,
                "placebo_matrix": pl_fm,
                "candidate_recovery_minus_break": round(cand_net, 6),
                "placebo_recovery_minus_break": round(pl_net, 6),
                "net_after_placebo": round(cand_net - pl_net, 6),
                "note": "net_after_placebo = (candidate_recovery - candidate_break) - (placebo_recovery - placebo_break)",
            }

    warnings: list[str] = []
    if n_tasks < 100:
        warnings.append(
            f"BOOTSTRAP_NARROW_NOTE: 独立题数 n_tasks={n_tasks} (<100)，配对 Bootstrap 区间可能略窄，请以 t 分布 95% CI 为主。"
        )
    if dropped_base_only or dropped_cand_only:
        warnings.append(
            f"UNPAIRED_TASKS_DROPPED: 丢弃未配对题 base_only={len(dropped_base_only)}, cand_only={len(dropped_cand_only)}。"
        )
    if exact_sign_p >= 0.05 and sign_flip_p < 0.05:
        warnings.append("CONSERVATIVE_TEST_NOTE: 符号检验不显著而符号翻转显著，请取更保守解释。")

    return {
        "baseline_arm": baseline_arm,
        "candidate_arm": candidate_arm,
        "n_tasks": n_tasks,
        "n_trials_baseline": len(base_common_rows),
        "n_trials_candidate": len(cand_common_rows),
        "mean_baseline": round(mean_base, 6),
        "mean_candidate": round(mean_cand, 6),
        "mean_diff": round(mean_d, 6),
        "sd_diff": round(sd_d, 6),
        "se_diff": round(se_d, 6),
        "t_critical_95": round(t_crit95, 6),
        "ci95_t": [round(ci95_lo, 6), round(ci95_hi, 6)],
        "ci90_t": [round(ci90_lo, 6), round(ci90_hi, 6)],
        "ci95_bootstrap": [round(boot_lo, 6), round(boot_hi, 6)],
        "flips": {
            "only_candidate_pass_count": b_wins,
            "only_candidate_pass": only_cand_pass_ids,
            "only_baseline_pass_count": c_losses,
            "only_baseline_pass": only_base_pass_ids,
            "tied_count": len(tied_ids),
            "exact_sign_test_p": round(exact_sign_p, 6),
            "sign_flip_p": round(sign_flip_p, 6),
            "within_task_perm_p_diagnostic": round(within_perm_p, 6),
            "mcnemar_2x2": mcnemar_2x2,
        },
        "drop_top3_influential": {
            "dropped_tasks": dropped_top3,
            "remaining_tasks": len(rem_diffs),
            "mean_diff_drop_top3": round(rem_mean, 6),
            "ci95_drop_top3": [round(rem_lo, 6), round(rem_hi, 6)],
        },
        "subgroups": subgroups if subgroups else {"_note": "no subgroup column provided"},
        "stability": {
            "baseline": stab_base,
            "candidate": stab_cand,
            "pass_hat_k_unbiased_diff": pass_hat_diff,
            "guardrail_status": stab_guardrail_status,
        },
        "cost": {
            "baseline": cost_base,
            "candidate": cost_cand,
            "cost_per_solved_ratio_cand_over_base": cost_ratio_global,
            "same_task_solved_cost_ratio": same_task_cost_ratio,
            "guardrail_status": cost_guardrail_status,
        },
        "placebo_fork": placebo_analysis,
        "safety_gate": safety_gate,
        "unknown_sensitivity": unknown_sensitivity,
        "gates": {
            "1_safety": "PASS" if safety_gate["gate_passed"] else "FAIL",
            "2_primary_verdict": verdict,
            "2_reason": verdict_reason,
            "3_cost_guardrail": cost_guardrail_status,
            "4_stability_guardrail": stab_guardrail_status,
        },
        "verdict": verdict,
        "verdict_6bucket": "REJECT_SAFETY_GATE"
        if verdict == "REJECT_SAFETY_GATE"
        else _classify_6bucket(
            ci95_lo,
            ci95_hi,
            non_inferiority_margin if non_inferiority_margin is not None else min_meaningful_diff,
        )[0],
        "verdict_6bucket_cn": "一票否决（底线事故）"
        if verdict == "REJECT_SAFETY_GATE"
        else _classify_6bucket(
            ci95_lo,
            ci95_hi,
            non_inferiority_margin if non_inferiority_margin is not None else min_meaningful_diff,
        )[1],
        "verdict_reason": verdict_reason,
        "warnings": warnings,
    }


def analyze_file(
    input_path: str,
    cluster_key: str = "task_id",
    baseline_arm: str | None = None,
    candidate_arm: str | None = None,
    placebo_arm: str | None = None,
    min_meaningful_diff: float | None = None,
    non_inferiority_margin: float | None = None,
    cost_ratio_limit: float | None = None,
    pass_hat_drop_limit: float | None = None,
    k: int | None = None,
    seed: int = 20261226,
    n_boot: int = 5000,
    strict_pairing: bool = False,
) -> dict[str, Any]:
    raw_rows = _load_rows(input_path)
    norm_rows = [_normalize_row(r, cluster_key=cluster_key) for r in raw_rows]
    arms = sorted({r["arm"] for r in norm_rows})

    placebo_rows = [r for r in norm_rows if r["is_placebo_fork"]]
    non_placebo_rows = [r for r in norm_rows if not r["is_placebo_fork"]]
    if placebo_arm:
        placebo_rows = [r for r in norm_rows if r["arm"] == placebo_arm]
        non_placebo_rows = [r for r in norm_rows if r["arm"] != placebo_arm]
    elif "placebo" in arms and not placebo_rows:
        placebo_rows = [r for r in norm_rows if r["arm"] == "placebo"]
        non_placebo_rows = [r for r in norm_rows if r["arm"] != "placebo"]

    rem_arms = sorted({r["arm"] for r in non_placebo_rows})
    # Auto-detect baseline/candidate arms (including 4-arm no_skill/old/old_dup/new!)
    if baseline_arm is None:
        for cand_b in ("baseline", "old", "control"):
            if cand_b in rem_arms:
                baseline_arm = cand_b
                break
        if baseline_arm is None and rem_arms:
            baseline_arm = rem_arms[0]
    if candidate_arm is None:
        for cand_c in ("candidate", "new", "treatment"):
            if cand_c in rem_arms and cand_c != baseline_arm:
                candidate_arm = cand_c
                break
        if candidate_arm is None:
            others = [a for a in rem_arms if a != baseline_arm]
            candidate_arm = others[0] if others else None
    if not baseline_arm or not candidate_arm:
        raise ValueError(f"Could not resolve baseline & candidate arms from {arms}.")

    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in non_placebo_rows:
        by_arm[r["arm"]].append(r)

    primary = _analyze_pair(
        base_rows=by_arm[baseline_arm],
        cand_rows=by_arm[candidate_arm],
        baseline_arm=baseline_arm,
        candidate_arm=candidate_arm,
        placebo_rows=placebo_rows or None,
        min_meaningful_diff=min_meaningful_diff,
        non_inferiority_margin=non_inferiority_margin,
        cost_ratio_limit=cost_ratio_limit,
        pass_hat_drop_limit=pass_hat_drop_limit,
        k=k,
        seed=seed,
        n_boot=n_boot,
        strict_pairing=strict_pairing,
    )
    primary["cluster_key"] = cluster_key
    primary["arms_detected"] = arms

    # Four-arm auxiliary comparisons (old_dup vs old noise arm; old/new vs no_skill)
    extra_comparisons: dict[str, Any] = {}
    if "old_dup" in by_arm and baseline_arm in by_arm:
        extra_comparisons["noise_aa_old_dup_vs_old"] = _analyze_pair(
            base_rows=by_arm[baseline_arm],
            cand_rows=by_arm["old_dup"],
            baseline_arm=baseline_arm,
            candidate_arm="old_dup",
            k=k,
            seed=seed,
            n_boot=n_boot,
        )
    if "no_skill" in by_arm:
        if baseline_arm in by_arm and baseline_arm != "no_skill":
            extra_comparisons[f"{baseline_arm}_vs_no_skill"] = _analyze_pair(
                base_rows=by_arm["no_skill"],
                cand_rows=by_arm[baseline_arm],
                baseline_arm="no_skill",
                candidate_arm=baseline_arm,
                k=k,
                seed=seed,
                n_boot=n_boot,
            )
        if candidate_arm in by_arm and candidate_arm != "no_skill":
            extra_comparisons[f"{candidate_arm}_vs_no_skill"] = _analyze_pair(
                base_rows=by_arm["no_skill"],
                cand_rows=by_arm[candidate_arm],
                baseline_arm="no_skill",
                candidate_arm=candidate_arm,
                k=k,
                seed=seed,
                n_boot=n_boot,
            )
    if extra_comparisons:
        primary["auxiliary_arm_comparisons"] = extra_comparisons
    return primary


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Task-clustered paired statistics engine (unit = task_id or --cluster-key)."
    )
    p.add_argument("input", nargs="?", help="CSV / JSON / JSONL run details file.")
    p.add_argument("--input", dest="input_opt", default=None, help="CSV / JSON / JSONL run details file.")
    p.add_argument("--cluster-key", default="task_id", help="Independent unit column (default: task_id).")
    p.add_argument("--baseline-arm", default=None, help="Baseline arm label (auto-detected if omitted).")
    p.add_argument("--candidate-arm", default=None, help="Candidate arm label (auto-detected if omitted).")
    p.add_argument("--placebo-arm", default=None, help="Optional placebo fork arm label.")
    p.add_argument("--min-meaningful-diff", type=float, default=None, help="Minimum meaningful gain for superiority.")
    p.add_argument("--non-inferiority-margin", type=float, default=None, help="Maximum tolerable drop margin.")
    p.add_argument("--cost-ratio-limit", type=float, default=None, help="Optional guardrail cap for cost ratio.")
    p.add_argument("--pass-hat-drop-limit", type=float, default=None, help="Optional guardrail cap for pass^k drop.")
    p.add_argument("--k", type=int, default=None, help="k for pass@k and pass^k (default: min repeats/task).")
    p.add_argument("--seed", type=int, default=20261226, help="Deterministic RNG seed.")
    p.add_argument("--n-boot", type=int, default=5000, help="Bootstrap resamples (default: 5000).")
    p.add_argument("--strict-pairing", action="store_true", help="Error if any task lacks either arm.")
    p.add_argument(
        "--gate-exit-code",
        action="store_true",
        help="Exit 0 ONLY when verdict is SUPERIOR or NON_INFERIOR.",
    )
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    inp = args.input_opt or args.input
    if not inp:
        print("Error: provide input CSV/JSON/JSONL path.", file=sys.stderr)
        return 2
    res = analyze_file(
        input_path=inp,
        cluster_key=args.cluster_key,
        baseline_arm=args.baseline_arm,
        candidate_arm=args.candidate_arm,
        placebo_arm=args.placebo_arm,
        min_meaningful_diff=args.min_meaningful_diff,
        non_inferiority_margin=args.non_inferiority_margin,
        cost_ratio_limit=args.cost_ratio_limit,
        pass_hat_drop_limit=args.pass_hat_drop_limit,
        k=args.k,
        seed=args.seed,
        n_boot=args.n_boot,
        strict_pairing=args.strict_pairing,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"Unit: {res['cluster_key']} | n_tasks={res['n_tasks']} (trials: {res['n_trials_baseline']} vs {res['n_trials_candidate']})")
        print(
            f"{res['baseline_arm']}={res['mean_baseline']:.4f} | {res['candidate_arm']}={res['mean_candidate']:.4f} | "
            f"diff={res['mean_diff']:+.4f} (sd={res['sd_diff']:.4f}, se={res['se_diff']:.4f})"
        )
        print(f"95% t-CI: {res['ci95_t']} | 95% Bootstrap CI: {res['ci95_bootstrap']}")
        fl = res["flips"]
        print(
            f"Tasks: improved={fl['only_candidate_pass_count']}, worsened={fl['only_baseline_pass_count']}, tied={fl['tied_count']} | "
            f"sign_test_p={fl['exact_sign_test_p']:.5f} | sign_flip_p={fl['sign_flip_p']:.5f}"
        )
        dt3 = res["drop_top3_influential"]
        print(f"Drop top-3 influential: mean_diff={dt3['mean_diff_drop_top3']:+.4f} (dropped={[x['task_id'] for x in dt3['dropped_tasks']]})")
        print(f"Stability (k={res['stability']['candidate'].get('k')}): base={res['stability']['baseline']} | cand={res['stability']['candidate']}")
        if res["cost"]["candidate"].get("available"):
            print(
                f"Cost/solved (incl failures): base={res['cost']['baseline']['cost_per_solved_task']} | "
                f"cand={res['cost']['candidate']['cost_per_solved_task']}"
            )
        if res["placebo_fork"]:
            pf = res["placebo_fork"]
            print(f"Placebo fork net: cand={pf['candidate_recovery_minus_break']:+.4f}, placebo={pf['placebo_recovery_minus_break']:+.4f}, net={pf['net_after_placebo']:+.4f}")
        print(f"Safety gate: {res['safety_gate']}")
        print(f"VERDICT: {res['verdict']} — {res['verdict_reason']}")
        for w in res["warnings"]:
            print(f"WARNING: {w}")
    if args.gate_exit_code and res["verdict"] not in ("SUPERIOR", "NON_INFERIOR"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
