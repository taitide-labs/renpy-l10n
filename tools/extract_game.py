#!/usr/bin/env python3
"""
Universal Ren'Py Localization Extractor (Ren'Py 7 & 8 compatible).

Extracts all translatable dialogue blocks, UI strings, character definitions,
and terminology candidates directly from Ren'Py's in-memory AST/translator
without needing to unpack multi-GB .rpa archives.
"""

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

HOOK_FILENAME = "_zzz_l10n_extract_hook.rpy"

RENPY_HOOK_TEMPLATE = r'''
init 9999 python:
    def _l10n_run_extract():
        import io
        import json
        import os
        import renpy as _renpy

        out_path = os.environ.get("L10N_EXTRACT_OUT")
        source_lang = os.environ.get("L10N_SOURCE_LANG", "auto")
        if not out_path:
            return

        translator = _renpy.game.script.translator

        # Discover available languages in translator
        avail_langs = sorted([l for l in translator.strings.keys() if l is not None])
        if source_lang == "auto":
            if "english" in avail_langs:
                effective_source = "english"
            else:
                effective_source = None
        elif source_lang in ("None", "none", ""):
            effective_source = None
        else:
            effective_source = source_lang

        # 1. Extract Character definitions from renpy.store
        characters = {}
        for name, val in list(_renpy.store.__dict__.items()):
            if name.startswith("_"):
                continue
            cls_name = type(val).__name__
            if cls_name in ("ADVCharacter", "NVLCharacter", "Character"):
                disp = getattr(val, "name", None)
                if isinstance(disp, (str, unicode if str is bytes else str)):
                    characters[name] = disp

        # 2. Extract all dialogue translates in file order
        dialogues = []
        seen_ids = set()

        def _extract_say_nodes(tl_node):
            if tl_node is None:
                return []
            if isinstance(tl_node, _renpy.ast.TranslateSay):
                return [tl_node]
            if hasattr(tl_node, "block") and tl_node.block:
                return [n for n in tl_node.block if isinstance(n, _renpy.ast.Say)]
            return []

        for filename, items in sorted(translator.file_translates.items()):
            # Normalize filename relative to game/
            rel_file = filename.replace("\\", "/")
            if "/game/" in rel_file:
                rel_file = rel_file.split("/game/", 1)[1]
            elif rel_file.startswith("game/"):
                rel_file = rel_file[5:]
            # Skip tl/ files themselves
            if rel_file.startswith("tl/"):
                continue

            for label, t in items:
                ident = t.identifier.replace(".", "_")
                if ident in seen_ids:
                    continue
                seen_ids.add(ident)

                base_says = _extract_say_nodes(t)
                if not base_says:
                    continue

                src_tl = None
                if effective_source is not None:
                    src_tl = translator.language_translates.get((ident, effective_source), None)
                src_says = _extract_say_nodes(src_tl) if src_tl is not None else base_says

                # Handle 1-to-1 or multi-say blocks
                if not src_says:
                    src_says = base_says
                if len(src_says) == len(base_says):
                    pairs = list(zip(base_says, src_says))
                else:
                    # Fallback: use src_says directly
                    pairs = [(src_says[i], src_says[i]) for i in range(len(src_says))]

                say_entries = []
                for idx_in_block, (b_say, s_say) in enumerate(pairs):
                    who_expr = b_say.who or ""
                    # Capture exact Ren'Py Say statement prefix/suffix (with, interact, attributes, etc.)
                    # get_code(what_filter) lets us reconstruct the exact Say line with new text!
                    say_code_template = b_say.get_code(lambda w: "___L10N_WHAT___")
                    say_entries.append({
                        "idx": idx_in_block,
                        "who": who_expr,
                        "who_name": characters.get(who_expr, who_expr),
                        "base_what": b_say.what,
                        "source_what": s_say.what,
                        "line": b_say.linenumber,
                        "code_template": say_code_template,
                    })

                dialogues.append({
                    "identifier": ident,
                    "file": rel_file,
                    "label": label or "",
                    "says": say_entries,
                })

        # 3. Extract translatable UI strings
        # Collect from base language strings, english strings, chinese strings, and Menu/Screen AST if needed
        ui_strings = []
        seen_old = set()

        # Gather strings from source_lang (e.g. english) first if available, else chinese, else None
        lang_order = []
        if effective_source is not None and effective_source in translator.strings:
            lang_order.append(effective_source)
        for l in avail_langs:
            if l not in lang_order:
                lang_order.append(l)

        # Map old -> source_text
        en_map = {}
        if effective_source is not None and effective_source in translator.strings:
            en_map = dict(translator.strings[effective_source].translations)

        # Also collect all Menu choices & strings from existing language tables
        all_old_keys = []
        for l in lang_order:
            st = translator.strings.get(l)
            if not st:
                continue
            for old_s, new_s in st.translations.items():
                if old_s not in seen_old:
                    seen_old.add(old_s)
                    all_old_keys.append(old_s)

        # Also scan all AST Menu items in case some choices weren't in string tables
        for stmt in _renpy.game.script.all_stmts:
            if isinstance(stmt, _renpy.ast.Menu):
                for caption, condition, block in stmt.items:
                    if caption and caption not in seen_old:
                        seen_old.add(caption)
                        all_old_keys.append(caption)

        # Exclude common Ren'Py engine strings if they are already in common? Keep all game-relevant ones.
        common_keys = set()
        if None in translator.strings:
            common_keys = set(translator.strings[None].translations.keys())

        for old_s in all_old_keys:
            if not old_s or not old_s.strip():
                continue
            src_s = en_map.get(old_s, old_s)
            is_common = old_s in common_keys
            ui_strings.append({
                "old": old_s,
                "source": src_s,
                "is_common": is_common,
            })

        payload = {
            "renpy_version": list(_renpy.version_tuple),
            "game_name": getattr(_renpy.config, "name", ""),
            "game_version": getattr(_renpy.config, "version", ""),
            "available_languages": avail_langs,
            "effective_source_lang": effective_source,
            "characters": characters,
            "dialogues": dialogues,
            "ui_strings": ui_strings,
        }

        with io.open(out_path, "w", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False, indent=2))

        os._exit(0)

    _l10n_run_extract()
'''


def locate_renpy_runtime(app_path: Path):
    """Locate (python_bin, entry_py, basedir, gamedir) for macOS .app or PC Ren'Py folder."""
    app_path = app_path.resolve()
    if app_path.suffix == ".app" and (app_path / "Contents" / "Resources" / "autorun").is_dir():
        basedir = app_path / "Contents" / "Resources" / "autorun"
        py_bin = app_path / "Contents" / "MacOS" / "python"
    else:
        basedir = app_path
        # Look for lib/py*/python
        candidates = list(basedir.glob("lib/py*/python"))
        py_bin = candidates[0] if candidates else None

    if not py_bin or not py_bin.exists():
        raise FileNotFoundError(f"Could not find bundled Ren'Py python binary under {app_path}")

    # Find main entry .py in basedir
    py_entries = [p for p in basedir.glob("*.py") if p.is_file()]
    if not py_entries:
        raise FileNotFoundError(f"Could not find entry .py script in {basedir}")
    entry_py = py_entries[0]
    gamedir = basedir / "game"
    return py_bin, entry_py, basedir, gamedir


def extract_term_candidates(raw: dict) -> dict:
    """Statically extract characters, variables, high-freq proper nouns, and sample lines (0 tokens)."""
    characters = raw.get("characters", {})
    var_counter = Counter()
    proper_noun_counter = Counter()
    sample_lines = []

    var_re = re.compile(r"\[[^\]]+\]|%\([^)]+\)[sdfr]")
    # Capitalized words/phrases not at start of sentence (heuristic for proper nouns)
    cap_re = re.compile(r"(?<=[a-z,;]\s)([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)")
    stop_caps = {
        "The", "And", "But", "For", "You", "Your", "She", "Her", "His", "Him",
        "They", "Them", "Their", "That", "This", "There", "Here", "What",
        "When", "Where", "Why", "How", "Who", "Yes", "Yeah", "Nope", "Well",
        "Just", "Now", "Then", "Still", "Even", "Also", "Wait", "Look",
        "Come", "Let", "Don", "Can", "Won", "Isn", "Aren", "Didn", "Doesn",
        "Really", "Maybe", "Sure", "Okay", "Please", "Thanks", "Sorry",
        "God", "Hey", "Oh", "Ah", "Uh", "Hmm", "Wow", "Whoa", "Damn", "Shit",
        "Fuck", "Hell", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
        "Saturday", "Sunday", "Morning", "Evening", "Night", "Today", "Tomorrow",
    }

    all_texts = []
    for d in raw.get("dialogues", []):
        for s in d["says"]:
            txt = s["source_what"]
            all_texts.append((d["file"], s["who_name"], txt))
            for m in var_re.findall(txt):
                var_counter[m] += 1
            for m in cap_re.findall(txt):
                if m not in stop_caps:
                    proper_noun_counter[m] += 1

    # Pick ~30 diverse sample lines across early/mid/late chapters for tone/style analysis
    if all_texts:
        step = max(1, len(all_texts) // 30)
        for i in range(0, len(all_texts), step):
            if len(sample_lines) >= 30:
                break
            f, who, txt = all_texts[i]
            if len(txt) >= 20:
                sample_lines.append({"file": f, "speaker": who, "text": txt})

    return {
        "game_name": raw.get("game_name", ""),
        "game_version": raw.get("game_version", ""),
        "characters": characters,
        "variables": [{"var": k, "count": v} for k, v in var_counter.most_common(40)],
        "frequent_proper_nouns": [
            {"term": k, "count": v}
            for k, v in proper_noun_counter.most_common(80)
            if v >= 4
        ],
        "sample_lines": sample_lines,
    }


def build_items_manifest(raw: dict) -> dict:
    """
    Build deduplicated translatable items manifest.
    Each unique (kind, speaker_hint, source_text) or unique source_text gets a compact integer ID.
    For dialogue, we deduplicate exact identical (who_name, source_what) pairs, OR exact short strings;
    for UI strings, we deduplicate exact source text.
    """
    unique_items = []
    key_to_uid = {}

    dialogue_refs = []
    for d in raw.get("dialogues", []):
        say_refs = []
        for s in d["says"]:
            src = s["source_what"]
            who = s["who_name"]
            # Skip purely empty or punctuation-only? Keep everything non-empty,
            # mark trivial items (no letters) as auto_copy so we don't pay tokens for "..." or "!"
            has_letters = bool(re.search(r"[A-Za-z\u0400-\u04FF]", re.sub(r"\{[^}]*\}|\[[^\]]*\]|%\([^)]+\)[sdfr]", "", src)))
            # Dedup key: identical (who, src) so speaker tone is preserved
            dedup_key = ("D", who, src)
            if dedup_key not in key_to_uid:
                uid = len(unique_items) + 1
                key_to_uid[dedup_key] = uid
                unique_items.append({
                    "id": uid,
                    "kind": "dialogue",
                    "file": d["file"],
                    "speaker": who,
                    "source": src,
                    "auto_copy": not has_letters,
                })
            else:
                uid = key_to_uid[dedup_key]

            say_refs.append({
                "idx": s["idx"],
                "uid": uid,
                "who": s["who"],
                "line": s["line"],
                "code_template": s["code_template"],
                "source_what": src,
            })

        dialogue_refs.append({
            "identifier": d["identifier"],
            "file": d["file"],
            "label": d["label"],
            "says": say_refs,
        })

    ui_refs = []
    for u in raw.get("ui_strings", []):
        old_s = u["old"]
        src_s = u["source"]
        has_letters = bool(re.search(r"[A-Za-z\u0400-\u04FF]", re.sub(r"\{[^}]*\}|\[[^\]]*\]|%\([^)]+\)[sdfr]", "", src_s)))
        dedup_key = ("U", "", src_s)
        if dedup_key not in key_to_uid:
            uid = len(unique_items) + 1
            key_to_uid[dedup_key] = uid
            unique_items.append({
                "id": uid,
                "kind": "ui",
                "file": "_ui_strings",
                "speaker": "UI",
                "source": src_s,
                "auto_copy": not has_letters,
            })
        else:
            uid = key_to_uid[dedup_key]
        ui_refs.append({
            "old": old_s,
            "source": src_s,
            "uid": uid,
            "is_common": u.get("is_common", False),
        })

    return {
        "renpy_version": raw.get("renpy_version"),
        "game_name": raw.get("game_name"),
        "game_version": raw.get("game_version"),
        "effective_source_lang": raw.get("effective_source_lang"),
        "available_languages": raw.get("available_languages", []),
        "unique_items": unique_items,
        "dialogue_refs": dialogue_refs,
        "ui_refs": ui_refs,
    }


def main():
    parser = argparse.ArgumentParser(description="Extract Ren'Py game text & terminology candidates.")
    parser.add_argument("--app", required=True, help="Path to macOS .app or unpacked Ren'Py game folder")
    parser.add_argument("--game", required=True, help="Game slug under games/<slug>/")
    parser.add_argument("--source-lang", default="auto", help="Source language ('auto', 'english', 'None')")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    game_dir = repo_root / "games" / args.game
    work_dir = game_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)

    py_bin, entry_py, basedir, gamedir = locate_renpy_runtime(Path(args.app))

    # Clear macOS quarantine if on Darwin
    if sys.platform == "darwin" and Path(args.app).suffix == ".app":
        subprocess.run(["xattr", "-cr", str(args.app)], check=False)

    hook_path = gamedir / HOOK_FILENAME
    hook_rpyc = gamedir / (HOOK_FILENAME + "c")
    raw_out = work_dir / "raw_ast.json"

    try:
        hook_path.write_text(RENPY_HOOK_TEMPLATE, encoding="utf-8")
        env = os.environ.copy()
        env["SDL_VIDEODRIVER"] = "dummy"
        env["L10N_EXTRACT_OUT"] = str(raw_out.resolve())
        env["L10N_SOURCE_LANG"] = args.source_lang

        cmd = [str(py_bin), str(entry_py), str(basedir), "quit"]
        res = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if res.returncode != 0 or not raw_out.exists():
            print("STDOUT:", res.stdout, file=sys.stderr)
            print("STDERR:", res.stderr, file=sys.stderr)
            raise RuntimeError(f"Ren'Py extraction failed (exit {res.returncode})")
    finally:
        for p in (hook_path, hook_rpyc):
            if p.exists():
                p.unlink()

    raw = json.loads(raw_out.read_text(encoding="utf-8"))
    terms = extract_term_candidates(raw)
    manifest = build_items_manifest(raw)

    (work_dir / "term_candidates.json").write_text(
        json.dumps(terms, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (work_dir / "items.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    total_say = sum(len(d["says"]) for d in manifest["dialogue_refs"])
    unique_total = len(manifest["unique_items"])
    to_translate = sum(1 for x in manifest["unique_items"] if not x["auto_copy"])
    total_chars = sum(len(x["source"]) for x in manifest["unique_items"] if not x["auto_copy"])
    est_tokens = int(total_chars / 3.8)

    summary = {
        "game_name": manifest["game_name"],
        "game_version": manifest["game_version"],
        "renpy_version": manifest["renpy_version"],
        "effective_source_lang": manifest["effective_source_lang"],
        "total_dialogue_blocks": len(manifest["dialogue_refs"]),
        "total_say_lines": total_say,
        "total_ui_strings": len(manifest["ui_refs"]),
        "unique_items_total": unique_total,
        "items_needing_translation": to_translate,
        "auto_copied_trivial_items": unique_total - to_translate,
        "characters_found": len(terms["characters"]),
        "estimated_source_tokens": est_tokens,
        "estimated_helium_low_cost_usd": round((est_tokens / 1e6) * (1.5 + 7.5) * 1.25, 2),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
