#!/usr/bin/env python3
"""
Merge translated TSV chunks back into Ren'Py tl/<lang>/*.rpy files,
update Translation Memory (tm.json), aggregate newly reported terms,
and run strict deterministic validation (placeholders, tags, brackets, escapes).
"""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path


def unescape_tsv(s: str) -> str:
    # Unescape in single pass so \\n becomes literal \n properly
    out = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == "\\" and i + 1 < n:
            nxt = s[i + 1]
            if nxt == "n":
                out.append("\n")
            elif nxt == "t":
                out.append("\t")
            elif nxt == "r":
                out.append("\r")
            elif nxt == "\\":
                out.append("\\")
            else:
                out.append("\\" + nxt)
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def renpy_quote(s: str) -> str:
    """Escape a Python unicode string as a valid double-quoted Ren'Py string literal."""
    s = s.replace("\\", "\\\\")
    s = s.replace('"', '\\"')
    s = s.replace("\n", "\\n")
    s = s.replace("\r", "")
    return '"' + s + '"'


# Validation regexes
VAR_BRACKET_RE = re.compile(r"(?<!\[)\[[^\[\]]+\](?!\])")
VAR_PCT_RE = re.compile(r"%\([^)]+\)[#0\- +]?(?:\d+)?(?:\.\d+)?[hlL]?[diouxXeEfFgGcrs]")
TAG_RE = re.compile(r"(?<!\{)\{[^{}]+\}(?!\})")


def check_balanced_delimiters(text: str, open_ch: str, close_ch: str) -> bool:
    """Check balanced [ ] or { } ignoring Ren'Py escaped doubles [[ or {{."""
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == open_ch:
            if i + 1 < n and text[i + 1] == open_ch:
                i += 2
                continue
            depth += 1
        elif ch == close_ch:
            if i + 1 < n and text[i + 1] == close_ch:
                i += 2
                continue
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


def validate_translation(src: str, dst: str) -> list:
    errors = []
    if not dst or not dst.strip():
        errors.append("empty_translation")
        return errors

    if not check_balanced_delimiters(dst, "[", "]"):
        errors.append("unbalanced_brackets")
    if not check_balanced_delimiters(dst, "{", "}"):
        errors.append("unbalanced_braces")

    # Check [var] placeholders
    src_vars = sorted(VAR_BRACKET_RE.findall(src))
    dst_vars = sorted(VAR_BRACKET_RE.findall(dst))
    if src_vars != dst_vars:
        errors.append(f"bracket_vars_mismatch: expected {src_vars}, got {dst_vars}")

    # Check %(var)s placeholders
    src_pct = sorted(VAR_PCT_RE.findall(src))
    dst_pct = sorted(VAR_PCT_RE.findall(dst))
    if src_pct != dst_pct:
        errors.append(f"pct_vars_mismatch: expected {src_pct}, got {dst_pct}")

    # Check Ren'Py text tags {i}, {/i}, {color=...}, {w}, etc.
    src_tags = sorted(TAG_RE.findall(src))
    dst_tags = sorted(TAG_RE.findall(dst))
    if src_tags != dst_tags:
        errors.append(f"tags_mismatch: expected {src_tags}, got {dst_tags}")

    # Check single % if %(var)s is used (Ren'Py formats strings with % when %(var)s is present)
    if src_pct:
        stripped = VAR_PCT_RE.sub("", dst).replace("%%", "")
        if "%" in stripped:
            errors.append("unescaped_percent_with_format_var")

    return errors


def load_translations(translated_dir: Path):
    """Load translations from chunk_*.tsv and repair_*.tsv (repairs override chunks)."""
    trans = {}
    proposed_terms = defaultdict(set)

    files = sorted(translated_dir.glob("chunk_*.tsv")) + sorted(translated_dir.glob("repair_*.tsv"))
    for p in files:
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#") or line.startswith("id\t"):
                continue
            if line.startswith("NEW_TERM\t"):
                parts = line.split("\t")
                if len(parts) >= 3:
                    proposed_terms[parts[1].strip()].add(parts[2].strip())
                continue
            parts = line.split("\t", 1)
            if len(parts) == 2 and parts[0].strip().isdigit():
                uid = int(parts[0].strip())
                trans[uid] = unescape_tsv(parts[1])

    return trans, {k: sorted(v) for k, v in proposed_terms.items()}


def main():
    parser = argparse.ArgumentParser(description="Merge, validate, and generate Ren'Py tl/<lang>/*.rpy files.")
    parser.add_argument("--game", required=True, help="Game slug under games/<slug>/")
    parser.add_argument("--lang", default="chinese", help="Target Ren'Py language name (default: chinese)")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    game_dir = repo_root / "games" / args.game
    work_dir = game_dir / "work"
    translated_dir = work_dir / "translated"
    out_tl_dir = work_dir / "generated_tl" / args.lang
    out_tl_dir.mkdir(parents=True, exist_ok=True)

    manifest = json.loads((work_dir / "items.json").read_text(encoding="utf-8"))
    tm_path = game_dir / "tm.json"
    tm = json.loads(tm_path.read_text(encoding="utf-8")) if tm_path.exists() else {}

    trans_by_uid, proposed_terms = load_translations(translated_dir)

    uid_to_item = {it["id"]: it for it in manifest["unique_items"]}
    resolved = {}
    errors_list = []
    missing_ids = []

    for it in manifest["unique_items"]:
        uid = it["id"]
        src = it["source"]
        if it.get("auto_copy"):
            resolved[uid] = src
            continue

        if uid in trans_by_uid:
            dst = trans_by_uid[uid]
        elif src in tm:
            dst = tm[src]
        else:
            missing_ids.append(uid)
            continue

        errs = validate_translation(src, dst)
        if errs:
            errors_list.append({
                "id": uid,
                "speaker": it["speaker"],
                "file": it["file"],
                "source": src,
                "translated": dst,
                "errors": errs,
            })
        else:
            resolved[uid] = dst
            tm[src] = dst

    # Save updated TM
    tm_path.write_text(json.dumps(tm, ensure_ascii=False, indent=2), encoding="utf-8")

    # Save proposed terms & detect conflicts
    term_conflicts = {k: v for k, v in proposed_terms.items() if len(v) > 1}
    (work_dir / "proposed_terms.json").write_text(
        json.dumps({"all": proposed_terms, "conflicts": term_conflicts}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Save errors TSV for micro-repair if any
    err_tsv = work_dir / "errors.tsv"
    if errors_list:
        lines = ["id\tspeaker\terrors\tsource\tbad_translation"]
        for e in errors_list:
            esc = lambda s: s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")
            lines.append(
                f"{e['id']}\t{esc(e['speaker'])}\t{'; '.join(e['errors'])}\t{esc(e['source'])}\t{esc(e['translated'])}"
            )
        err_tsv.write_text("\n".join(lines) + "\n", encoding="utf-8")
    elif err_tsv.exists():
        err_tsv.unlink()

    # Generate Ren'Py .rpy files per source script
    for old_rpy in out_tl_dir.glob("*.rpy"):
        old_rpy.unlink()

    by_file = defaultdict(list)
    for d in manifest["dialogue_refs"]:
        by_file[d["file"]].append(d)

    generated_files = []
    for rel_file, blocks in sorted(by_file.items()):
        # rel_file e.g. "d2.rpy" or "sub/ch1.rpy"
        out_path = out_tl_dir / rel_file
        out_path.parent.mkdir(parents=True, exist_ok=True)

        out_lines = [
            f"# Auto-generated by Ren'Py L10n Toolkit ({args.lang})",
            f"# Source: game/{rel_file}",
            "",
        ]
        for b in blocks:
            if not b.get("says"):
                continue
            ident = b["identifier"]
            out_lines.append(f"translate {args.lang} {ident}:")
            out_lines.append("")
            for s in b["says"]:
                uid = s["uid"]
                dst = resolved.get(uid, s["source_what"])
                quoted = renpy_quote(dst)
                # Reconstruct exact Ren'Py Say statement preserving who/attributes/with/interact
                tmpl = s["code_template"]
                say_line = tmpl.replace('"___L10N_WHAT___"', quoted)
                if say_line == tmpl:
                    # Fallback if template used single quotes or raw marker
                    say_line = tmpl.replace("___L10N_WHAT___", quoted[1:-1])
                out_lines.append(f"    {say_line}")
            out_lines.append("")

        out_path.write_text("\n".join(out_lines), encoding="utf-8")
        generated_files.append(str(out_path.relative_to(out_tl_dir)))

    # Generate UI strings file (zz_ui_strings.rpy so it loads last and overrides built-in strings)
    if manifest["ui_refs"]:
        ui_path = out_tl_dir / "zz_ui_strings.rpy"
        ui_lines = [
            f"# Auto-generated UI & Menu string translations ({args.lang})",
            "",
            f"translate {args.lang} strings:",
            "",
        ]
        seen_old = set()
        for u in manifest["ui_refs"]:
            old_s = u["old"]
            if old_s in seen_old:
                continue
            seen_old.add(old_s)
            dst = resolved.get(u["uid"], u["source"])
            ui_lines.append(f"    old {renpy_quote(old_s)}")
            ui_lines.append(f"    new {renpy_quote(dst)}")
            ui_lines.append("")
        ui_path.write_text("\n".join(ui_lines), encoding="utf-8")
        generated_files.append("zz_ui_strings.rpy")

    report = {
        "total_unique": len(manifest["unique_items"]),
        "resolved_count": len(resolved),
        "missing_count": len(missing_ids),
        "validation_error_count": len(errors_list),
        "proposed_terms_count": len(proposed_terms),
        "term_conflicts_count": len(term_conflicts),
        "generated_rpy_files": len(generated_files),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
