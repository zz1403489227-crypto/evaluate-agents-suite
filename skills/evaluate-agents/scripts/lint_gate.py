#!/usr/bin/env python3
"""Dual-mode hard lint gate for evaluate-agents skill pack and eval workspaces.

Mode A (--self-check [--skill-root <path>]):
  1. SKILL.md < 8,000 UTF-8 bytes; every .md file < 32,768 bytes.
  2. All relative links resolve inside skill_root; depth from SKILL.md <= 1.
  3. playbooks/*.md & references/principles-index.md non-blockquote rule lines
     contain no hardcoded obsolete model version strings or personal paths.
  4. packs/*.md rule cards carry required metadata keywords.
  5. registries/*.yaml & governance/redirects.yaml are valid YAML with
     last_verified / last_updated date.

Mode B (--workspace <eval_workspace_dir>):
  1. EXPERIMENT_CARD.md exists, non-empty, not unfilled template; preregistered
     timestamp <= earliest run log timestamp (when runs/ has logs).
  2. REPORT.md exists with all 9 sections; sections 5, 6, and 8 non-empty and
     free of default placeholders; no bare "没有显著差异" without CI interval.
  3. STATUS.md marked VERIFIED requires non-empty reviewer_id and an existing
     independent verification record file.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

SKILL_MD_MAX_BYTES = 8000
ANY_MD_MAX_BYTES = 32768
ANY_MD_WARN_BYTES = 28000

MODEL_VERSION_RE = re.compile(
    r"\b(?:"
    r"gpt-6(?:\.\d+)?|gpt-5\.\d+|gpt-4o(?:-\d{4}-\d{2}-\d{2})?|gpt-4\.\d+|gpt-3\.5|"
    r"opus[- ]5(?:\.\d+)?|sonnet[- ]5(?:\.\d+)?|opus[- ]4\.\d+|sonnet[- ]4\.\d+|haiku[- ]4\.\d+|"
    r"claude-[345](?:[.\-]\d+)?|deepseek[- ]v4(?:\.\d+)?|deepseek-v3\.\d+|deepseek-r1(?:-\d+)?|"
    r"gemini[- ][1234](?:\.\d+)?|glm-5(?:\.\d+)?|kimi[- ]k[23]|fable[- ]5|composer[- ]2\.\d+|"
    r"qwen-?[23]\.\d+|o3-pro"
    r")\b",
    re.IGNORECASE,
)

PERSONAL_PATH_RE = re.compile(
    r"(?:/Users/[A-Za-z0-9._\-]+|C:\\Users\\[A-Za-z0-9._\-]+|/home/(?!<)[a-zA-Z0-9._\-]+/)"
)

MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
ISO_TS_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)\b")
PLACEHOLDER_RE = re.compile(r"(?:<!--\s*TODO|\bTODO\b|\bTBD\b|待填写|<请填写>|<填写>|待补充|\[填写|\{\{[A-Z0-9_/\s\-]+\}\})")
BARE_NO_SIG_RE = re.compile(r"(?:没有显著差异|无显著差异|并无显著差异|no significant difference)", re.IGNORECASE)
INTERVAL_CUE_RE = re.compile(r"(?:\[\s*[+-]?\d+(?:\.\d+)?\s*[,，~至]\s*[+-]?\d+(?:\.\d+)?\s*\]|95%\s*CI|置信区间|区间|CI\s*[:=])", re.IGNORECASE)


def _issue(level: str, rule: str, path: str, message: str, line: int | None = None) -> dict[str, Any]:
    return {"level": level, "rule": rule, "path": path, "line": line, "message": message}


def _strip_code_spans(line: str) -> str:
    return re.sub(r"`[^`]*`", "", line)


def _iter_non_fenced_lines(text: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    in_fence = False
    fence_char = ""
    for idx, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            ch = stripped[:3]
            if not in_fence:
                in_fence = True
                fence_char = ch
            elif stripped.startswith(fence_char):
                in_fence = False
            continue
        if not in_fence:
            out.append((idx, line))
    return out


def _validate_yaml_basic(text: str) -> tuple[bool, str | None]:
    """Validate YAML syntax using PyYAML if installed, else pure-stdlib structural parser."""
    if not text.strip():
        return False, "YAML file is empty."
    if importlib.util.find_spec("yaml") is not None:
        import yaml  # type: ignore

        try:
            yaml.safe_load(text)
            return True, None
        except Exception as exc:
            return False, f"PyYAML parse error: {exc}"

    # Pure Python 3.12 structural YAML validator (supports dicts, lists, block scalars, quotes, comments)
    in_block_indent: int | None = None
    seen_top_keys: set[str] = set()
    for line_no, raw in enumerate(text.splitlines(), start=1):
        if "\t" in raw[: len(raw) - len(raw.lstrip(" \t"))]:
            return False, f"Line {line_no}: tab character used for indentation."
        if not raw.strip() or raw.lstrip().startswith("#") or raw.strip() in ("---", "..."):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()

        if in_block_indent is not None:
            if indent > in_block_indent:
                continue
            in_block_indent = None

        # Ignore inline comment only outside quotes for quote balance check
        in_sq = in_dq = False
        esc = False
        code_chars: list[str] = []
        for ch in stripped:
            if esc:
                esc = False
                code_chars.append(ch)
                continue
            if ch == "\\" and in_dq:
                esc = True
                code_chars.append(ch)
                continue
            if ch == "'" and not in_dq:
                in_sq = not in_sq
            elif ch == '"' and not in_sq:
                in_dq = not in_dq
            elif ch == "#" and not in_sq and not in_dq:
                break
            code_chars.append(ch)
        if in_sq or in_dq:
            return False, f"Line {line_no}: unbalanced quote."
        content = "".join(code_chars).rstrip()
        if not content:
            continue

        # Simple list item
        if content == "-" or content.startswith("- "):
            after = content[1:].strip()
            if after in ("|", "|-", "|+", ">", ">-", ">+"):
                in_block_indent = indent
            continue

        # Key: value mapping line
        if ":" in content:
            key_part, val_part = content.split(":", 1)
            key = key_part.strip()
            val = val_part.strip()
            if not key:
                return False, f"Line {line_no}: empty mapping key."
            if indent == 0:
                if key in seen_top_keys:
                    return False, f"Line {line_no}: duplicate top-level key '{key}'."
                seen_top_keys.add(key)
            if val in ("|", "|-", "|+", ">", ">-", ">+"):
                in_block_indent = indent
            elif val.startswith("[") and not val.endswith("]"):
                # Allow multiline flow arrays only if brackets balance later; check quick imbalance
                pass
            elif val.startswith("{") and not val.endswith("}"):
                pass
            continue

        # Multiline continuation of quoted/flow/plain scalar allowed
        if content.startswith(("]", "}")) or content.endswith((",", "]", "}")):
            continue
        if indent > 0:
            continue
        return False, f"Line {line_no}: invalid YAML top-level syntax: {content[:60]!r}"

    return True, None


def _check_pack_cards(md_path: Path, text: str, rel_str: str) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    # Extract rule cards: prefer headings starting with '### ' under section 3 (or all '### ' if none)
    lines = text.splitlines()
    cards: list[tuple[str, int, str]] = []
    cur_title: str | None = None
    cur_start = 1
    cur_buf: list[str] = []
    in_sec3 = False
    has_sec3 = any(re.match(r"^##\s*3[\.、\s]", ln) for ln in lines)

    for idx, ln in enumerate(lines, start=1):
        if has_sec3 and re.match(r"^##\s+", ln):
            if cur_title is not None:
                cards.append((cur_title, cur_start, "\n".join(cur_buf)))
                cur_title = None
                cur_buf = []
            in_sec3 = bool(re.match(r"^##\s*3[\.、\s]", ln))
            continue
        if (not has_sec3 or in_sec3) and re.match(r"^###\s+", ln):
            if cur_title is not None:
                cards.append((cur_title, cur_start, "\n".join(cur_buf)))
            cur_title = ln.strip()
            cur_start = idx
            cur_buf = [ln]
            continue
        if cur_title is not None:
            cur_buf.append(ln)
    if cur_title is not None:
        cards.append((cur_title, cur_start, "\n".join(cur_buf)))

    if not cards:
        # Treat whole pack as missing rule cards only if empty or lacking keywords
        issues.append(_issue("WARN", "pack_card_structure", rel_str, "未识别到 ### 规则卡小节，跳过逐卡检查。"))
        return issues

    required_groups = [
        ("适用", ("适用",)),
        ("证据等级", ("证据等级", "甲", "乙", "丙", "丁")),
        ("怎么查/核查", ("怎么查", "核查", "检查命令", "检查法")),
        ("退休条件", ("退休条件", "免退休", "exempt_retire", "退场")),
    ]
    for title, start_ln, body in cards:
        missing = [name for name, kws in required_groups if not any(kw in body for kw in kws)]
        if missing:
            issues.append(
                _issue(
                    "ERROR",
                    "pack_card_metadata",
                    rel_str,
                    f"规则卡 {title!r} 缺少必要元数据字段：{', '.join(missing)}",
                    line=start_ln,
                )
            )
    return issues


def self_check(skill_root: str | Path, today: date | None = None) -> dict[str, Any]:
    root = Path(skill_root).expanduser().resolve()
    if not root.is_dir():
        return {
            "mode": "self_check",
            "skill_root": str(root),
            "ok": False,
            "errors": 1,
            "warnings": 0,
            "issues": [_issue("ERROR", "skill_root_missing", str(root), "Skill root directory does not exist.")],
        }
    today_dt = today or datetime.now(timezone.utc).date()
    issues: list[dict[str, Any]] = []

    # 1. SKILL.md byte limit & all .md byte limits
    skill_md = root / "SKILL.md"
    if not skill_md.is_file():
        issues.append(_issue("ERROR", "skill_md_missing", "SKILL.md", "Missing SKILL.md at skill root."))
    else:
        s_bytes = len(skill_md.read_bytes())
        if s_bytes >= SKILL_MD_MAX_BYTES:
            issues.append(
                _issue("ERROR", "skill_md_size", "SKILL.md", f"SKILL.md is {s_bytes} bytes (must be < {SKILL_MD_MAX_BYTES}).")
            )

    md_files = sorted(root.rglob("*.md"))
    for md in md_files:
        rel = str(md.relative_to(root))
        b_len = len(md.read_bytes())
        if b_len >= ANY_MD_MAX_BYTES:
            issues.append(
                _issue("ERROR", "md_file_size", rel, f"{rel} is {b_len} bytes (must be < {ANY_MD_MAX_BYTES}).")
            )
        elif b_len >= ANY_MD_WARN_BYTES and rel != "SKILL.md":
            issues.append(
                _issue("WARN", "md_file_size_near_cap", rel, f"{rel} is {b_len} bytes (>= {ANY_MD_WARN_BYTES} soft cap).")
            )

    # 2. Relative links exist, no escape outside skill_root, SKILL.md link depth <= 1
    for md in md_files:
        rel = str(md.relative_to(root))
        text = md.read_text(encoding="utf-8", errors="replace")
        for line_no, raw_line in _iter_non_fenced_lines(text):
            cleaned = _strip_code_spans(raw_line)
            for match in MD_LINK_RE.finditer(cleaned):
                target = match.group(1).strip().split()[0]
                if not target or target.startswith(("#", "http://", "https://", "mailto:", "file://")):
                    continue
                if not (target.startswith("./") or target.startswith("../")):
                    continue
                clean_target = target.split("#", 1)[0].split("?", 1)[0]
                if not clean_target:
                    continue
                resolved = (md.parent / clean_target).resolve()
                try:
                    resolved.relative_to(root)
                except ValueError:
                    issues.append(
                        _issue(
                            "ERROR",
                            "link_escapes_skill_root",
                            rel,
                            f"Relative link {target!r} escapes skill root ({root.name}/).",
                            line=line_no,
                        )
                    )
                    continue
                if not resolved.exists():
                    issues.append(
                        _issue("ERROR", "broken_relative_link", rel, f"Relative link target missing: {target!r}", line=line_no)
                    )
                if md == skill_md:
                    # Depth from SKILL.md: ./dir/file.md -> 2 parts (depth 1); ./a/b/c.md -> 3 parts (depth 2 > 1!)
                    parts = resolved.relative_to(root).parts
                    if len(parts) > 2:
                        issues.append(
                            _issue(
                                "ERROR",
                                "skill_md_link_depth",
                                rel,
                                f"SKILL.md link {target!r} exceeds depth 1 (parts={parts}).",
                                line=line_no,
                            )
                        )

    # 3. Hardcoded obsolete model versions & personal paths in playbooks/*.md & references/principles-index.md
    strict_rule_files: list[Path] = []
    pb_dir = root / "playbooks"
    if pb_dir.is_dir():
        strict_rule_files.extend(sorted(pb_dir.glob("*.md")))
    pi_md = root / "references" / "principles-index.md"
    if pi_md.is_file():
        strict_rule_files.append(pi_md)

    for rf in strict_rule_files:
        rel = str(rf.relative_to(root))
        text = rf.read_text(encoding="utf-8", errors="replace")
        for line_no, raw_line in _iter_non_fenced_lines(text):
            if raw_line.lstrip().startswith(">"):
                # Allow historical incident blockquotes!
                continue
            m_model = MODEL_VERSION_RE.search(raw_line)
            if m_model:
                issues.append(
                    _issue(
                        "ERROR",
                        "hardcoded_model_version",
                        rel,
                        f"Rule line hardcodes specific model version {m_model.group(0)!r} (move to registries/ or '>' historical quote).",
                        line=line_no,
                    )
                )
            m_path = PERSONAL_PATH_RE.search(raw_line)
            if m_path:
                issues.append(
                    _issue(
                        "ERROR",
                        "hardcoded_personal_path",
                        rel,
                        f"Rule line contains personal/machine path {m_path.group(0)!r}.",
                        line=line_no,
                    )
                )

    # 4. packs/*.md rule card metadata check
    packs_dir = root / "packs"
    if packs_dir.is_dir():
        for pf in sorted(packs_dir.glob("*.md")):
            rel = str(pf.relative_to(root))
            issues.extend(_check_pack_cards(pf, pf.read_text(encoding="utf-8", errors="replace"), rel))

    # 5. registries/*.yaml & governance/redirects.yaml syntax + freshness date
    yaml_targets: list[Path] = []
    reg_dir = root / "registries"
    if reg_dir.is_dir():
        yaml_targets.extend(sorted(reg_dir.glob("*.yaml")))
        yaml_targets.extend(sorted(reg_dir.glob("*.yml")))
    redir = root / "governance" / "redirects.yaml"
    if redir.is_file():
        yaml_targets.append(redir)

    for yf in yaml_targets:
        rel = str(yf.relative_to(root))
        ytext = yf.read_text(encoding="utf-8", errors="replace")
        ok, err = _validate_yaml_basic(ytext)
        if not ok:
            issues.append(_issue("ERROR", "yaml_syntax", rel, f"Invalid YAML: {err}"))
            continue
        m_date = re.search(r"^(?:last_verified|last_updated)\s*:\s*[\"']?(\d{4}-\d{2}-\d{2})[\"']?", ytext, re.MULTILINE)
        if not m_date:
            issues.append(
                _issue("ERROR", "yaml_missing_freshness_date", rel, "Missing top-level 'last_verified' or 'last_updated' (YYYY-MM-DD).")
            )
        else:
            try:
                dt = date.fromisoformat(m_date.group(1))
                age = (today_dt - dt).days
                if age > 60:
                    issues.append(
                        _issue("WARN", "yaml_stale_warning", rel, f"Registry date {dt} is {age} days old (>60 days).")
                    )
            except ValueError:
                issues.append(_issue("ERROR", "yaml_bad_date", rel, f"Invalid ISO date {m_date.group(1)!r}."))

    errors = sum(1 for i in issues if i["level"] == "ERROR")
    warnings = sum(1 for i in issues if i["level"] == "WARN")
    return {
        "mode": "self_check",
        "skill_root": str(root),
        "md_files_checked": len(md_files),
        "yaml_files_checked": len(yaml_targets),
        "ok": errors == 0,
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
    }


def _parse_iso_ts(raw: str) -> datetime | None:
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _earliest_run_timestamp(runs_dir: Path) -> datetime | None:
    if not runs_dir.is_dir():
        return None
    earliest: datetime | None = None
    for f in sorted(runs_dir.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in (".jsonl", ".json", ".csv"):
            continue
        file_ts: datetime | None = None
        text = f.read_text(encoding="utf-8", errors="replace")
        for m in ISO_TS_RE.finditer(text[:20000]):
            dt = _parse_iso_ts(m.group(1))
            if dt is not None and (file_ts is None or dt < file_ts):
                file_ts = dt
        if file_ts is None:
            file_ts = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)
        if earliest is None or file_ts < earliest:
            earliest = file_ts
    return earliest


def _split_report_sections(text: str) -> dict[int, str]:
    """Split REPORT.md by ## 1. .. ## 9. (or Chinese numeral headings)."""
    cn_map = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    sections: dict[int, list[str]] = {}
    cur_sec: int | None = None
    for ln in text.splitlines():
        m_num = re.match(r"^##\s*([1-9])[\.、\s]", ln)
        m_cn = re.match(r"^##\s*([一二三四五六七八九])[、\.\s]", ln)
        if m_num:
            cur_sec = int(m_num.group(1))
            sections.setdefault(cur_sec, [])
            continue
        if m_cn:
            cur_sec = cn_map[m_cn.group(1)]
            sections.setdefault(cur_sec, [])
            continue
        if ln.startswith("## ") and cur_sec is not None:
            cur_sec = None
            continue
        if cur_sec is not None:
            sections[cur_sec].append(ln)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def _meaningful_len(text: str) -> int:
    # Remove HTML comments, markdown punctuation, whitespace
    cleaned = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"[\s#>*_`\-|:\[\]().,，。；;、]+", "", cleaned)
    return len(cleaned)


def check_workspace(workspace_dir: str | Path) -> dict[str, Any]:
    ws = Path(workspace_dir).expanduser().resolve()
    if not ws.is_dir():
        return {
            "mode": "workspace",
            "workspace": str(ws),
            "ok": False,
            "errors": 1,
            "warnings": 0,
            "issues": [_issue("ERROR", "workspace_missing", str(ws), "Workspace directory does not exist.")],
        }
    issues: list[dict[str, Any]] = []

    # 1. EXPERIMENT_CARD.md check + preregistration timestamp vs runs/
    exp_card = ws / "EXPERIMENT_CARD.md"
    if not exp_card.is_file():
        issues.append(_issue("ERROR", "experiment_card_missing", "EXPERIMENT_CARD.md", "Missing EXPERIMENT_CARD.md."))
    else:
        ec_text = exp_card.read_text(encoding="utf-8", errors="replace")
        if _meaningful_len(ec_text) < 50:
            issues.append(_issue("ERROR", "experiment_card_empty", "EXPERIMENT_CARD.md", "EXPERIMENT_CARD.md is too short/empty."))
        if PLACEHOLDER_RE.search(ec_text):
            issues.append(_issue("ERROR", "experiment_card_placeholder", "EXPERIMENT_CARD.md", "EXPERIMENT_CARD.md still contains unfilled TODO/placeholder markers."))
        # Preregistered timestamp vs earliest run log
        earliest_run = _earliest_run_timestamp(ws / "runs")
        if earliest_run is not None:
            m_pre = re.search(
                r"(?:preregistered_at|预登记锁死时间[^:\n：]*)\s*[:：]\s*[`\"']?(?:preregistered_at\s*:\s*)?(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)[`\"']?",
                ec_text,
            )
            pre_dt: datetime | None = _parse_iso_ts(m_pre.group(1)) if m_pre else None
            if pre_dt is None:
                pre_dt = datetime.fromtimestamp(exp_card.stat().st_mtime, tz=timezone.utc)
            if pre_dt > earliest_run:
                issues.append(
                    _issue(
                        "ERROR",
                        "preregistration_after_run",
                        "EXPERIMENT_CARD.md",
                        f"Preregistration timestamp ({pre_dt.isoformat()}) is later than first run timestamp ({earliest_run.isoformat()}).",
                    )
                )

    # 2. REPORT.md check (9 sections + mandatory 5, 6, 8 + no bare "没有显著差异")
    report_md = ws / "REPORT.md"
    if not report_md.is_file():
        issues.append(_issue("ERROR", "report_missing", "REPORT.md", "Missing REPORT.md."))
    else:
        rep_text = report_md.read_text(encoding="utf-8", errors="replace")
        sections = _split_report_sections(rep_text)
        missing_secs = [i for i in range(1, 10) if i not in sections]
        if missing_secs:
            issues.append(
                _issue("ERROR", "report_missing_sections", "REPORT.md", f"REPORT.md missing required sections: {missing_secs}.")
            )
        for sec_idx, sec_label in ((5, "坏消息与退化明细"), (6, "替人做的决定与口径变更"), (8, "未核实项与没测范围")):
            body = sections.get(sec_idx, "")
            if sec_idx not in sections:
                continue
            if _meaningful_len(body) < 8:
                issues.append(
                    _issue("ERROR", f"report_section_{sec_idx}_empty", "REPORT.md", f"第 {sec_idx} 节（{sec_label}）为空，严禁留空。")
                )
            elif PLACEHOLDER_RE.search(body):
                issues.append(
                    _issue("ERROR", f"report_section_{sec_idx}_placeholder", "REPORT.md", f"第 {sec_idx} 节（{sec_label}）仍含默认占位符 TODO/待填写。")
                )
        # Ban bare "没有显著差异" without interval numbers in same line or paragraph
        paragraphs = re.split(r"\n\s*\n", rep_text)
        for para in paragraphs:
            if BARE_NO_SIG_RE.search(para) and not INTERVAL_CUE_RE.search(para):
                snippet = para.strip().replace("\n", " ")[:80]
                issues.append(
                    _issue(
                        "ERROR",
                        "bare_no_significant_difference",
                        "REPORT.md",
                        f"发现裸写的“没有显著差异”且附近无置信区间数字：{snippet!r}",
                    )
                )

    # 3. STATUS.md verification gate (checks BOTH KV header fields AND Markdown task table rows)
    status_md = ws / "STATUS.md"
    if not status_md.is_file():
        issues.append(_issue("ERROR", "status_missing", "STATUS.md", "Missing STATUS.md."))
    else:
        st_text = status_md.read_text(encoding="utf-8", errors="replace")
        m_vs = re.search(r"`?verification_status`?\s*[:：]\s*[`\"']?([A-Za-z_]+)[`\"']?", st_text)
        kv_verified = bool(m_vs and m_vs.group(1).upper() == "VERIFIED")

        # Also scan Markdown table rows: | Txx | step | STATUS | actor | reviewer_id | evidence | note |
        table_verified_rows: list[tuple[int, str, str]] = []
        for idx_ln, raw_ln in enumerate(st_text.splitlines(), start=1):
            s_ln = raw_ln.strip()
            if s_ln.startswith("|") and s_ln.endswith("|"):
                cells = [c.strip().strip("`").strip() for c in s_ln.strip("|").split("|")]
                if len(cells) >= 5 and cells[2].upper() == "VERIFIED":
                    table_verified_rows.append((idx_ln, cells[0], cells[4]))

        empty_tokens = {"", "—", "-", "null", "none", "tbd", "todo", "待填", '""', "''"}
        for row_ln, task_code, row_rev in table_verified_rows:
            if row_rev.lower() in empty_tokens or PLACEHOLDER_RE.search(row_rev):
                issues.append(
                    _issue(
                        "ERROR",
                        "verified_without_reviewer",
                        "STATUS.md",
                        f"STATUS.md 表格任务 {task_code} 标记为 VERIFIED 但 reviewer_id 为空或占位符。",
                        line=row_ln,
                    )
                )

        if kv_verified or any(t_code.upper() == "T11" for _, t_code, _ in table_verified_rows):
            if kv_verified:
                m_rev = re.search(r"`?reviewer_id`?\s*[:：]\s*[`\"']*([^`\"'\r\n]*)[`\"']*", st_text)
                rev_val = m_rev.group(1).strip() if m_rev else ""
                if rev_val.lower() in empty_tokens or PLACEHOLDER_RE.search(rev_val):
                    issues.append(
                        _issue("ERROR", "verified_without_reviewer", "STATUS.md", "STATUS.md 标记 VERIFIED 但 reviewer_id 为空。")
                    )
            # Independent verification record file must exist
            m_rec = re.search(r"`?verification_record`?\s*[:：]\s*[`\"']*([^`\"'\r\n]*)[`\"']*", st_text)
            rec_ref = m_rec.group(1).strip() if m_rec else ""
            found_record = False
            if rec_ref and rec_ref.lower() not in empty_tokens:
                ref_p = Path(rec_ref)
                cand = ref_p if ref_p.is_absolute() else (ws / ref_p)
                found_record = cand.is_file() and cand.stat().st_size > 0
            if not found_record:
                for pat in ("VERIFICATION*.md", "analysis/verification*.md", "analysis/verify*.md", "analysis/review*.md", "analysis/*audit*.md"):
                    matches = [p for p in ws.glob(pat) if p.is_file() and p.stat().st_size > 0]
                    if matches:
                        found_record = True
                        break
            if not found_record:
                issues.append(
                    _issue(
                        "ERROR",
                        "verified_without_record",
                        "STATUS.md",
                        "STATUS.md 标记 VERIFIED 但未找到非空的独立验收记录文件（如 analysis/verification.md 或 verification_record 字段指定文件）。",
                    )
                )

    errors = sum(1 for i in issues if i["level"] == "ERROR")
    warnings = sum(1 for i in issues if i["level"] == "WARN")
    return {
        "mode": "workspace",
        "workspace": str(ws),
        "ok": errors == 0,
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
    }


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Hard lint gate for evaluate-agents skill pack and eval workspaces.")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-check", action="store_true", help="Check evaluate-agents skill pack health.")
    mode.add_argument("--workspace", default=None, help="Check an evaluation workspace (.eval-workspace).")
    p.add_argument(
        "--skill-root",
        default=None,
        help="Skill root path for --self-check (defaults to parent of scripts/).",
    )
    p.add_argument("--strict", action="store_true", help="Fail with non-zero exit code on WARN as well as ERROR.")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.self_check:
        root = args.skill_root or str(Path(__file__).resolve().parent.parent)
        res = self_check(root)
    else:
        res = check_workspace(args.workspace)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"Lint gate [{res['mode']}]: ok={res['ok']} | errors={res['errors']} | warnings={res['warnings']}")
        for iss in res["issues"]:
            loc = f"{iss['path']}:{iss['line']}" if iss.get("line") else iss["path"]
            print(f"  [{iss['level']}] ({iss['rule']}) {loc} — {iss['message']}")

    if res["errors"] > 0:
        return 1
    if args.strict and res["warnings"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
