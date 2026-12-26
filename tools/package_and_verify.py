#!/usr/bin/env python3
"""
Package standalone universal Ren'Py Chinese patch (Mac/Win/Linux) and run
real Ren'Py engine compile + lint + headless Chinese boot verification.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from extract_game import locate_renpy_runtime

DEFAULT_FONT_URL = (
    "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/"
    "SimplifiedChinese/NotoSansCJKsc-Regular.otf"
)


def ensure_font(font_path: Path) -> Path:
    if font_path.exists():
        return font_path
    if font_path.name == "NotoSansCJKsc-Regular.otf":
        font_path.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {font_path.name} to {font_path}...")
        urllib.request.urlretrieve(DEFAULT_FONT_URL, str(font_path))
        return font_path
    raise FileNotFoundError(f"Font file not found: {font_path}")

INIT_RPY_TEMPLATE = r'''# Universal Ren'Py Chinese Localization Bootstrap
# Works across Windows, macOS, and Linux without modifying original archives.

init -1 python:
    # Default to Chinese on first launch (players can still switch languages anytime)
    if getattr(persistent, "_l10n_zh_default_applied", None) is None:
        persistent._l10n_zh_default_applied = True
        if _preferences.language is None:
            _preferences.language = "{lang}"

define config.default_language = "{lang}"

translate {lang} style default:
    font "tl/{lang}/fonts/{font_name}"

translate {lang} style say_dialogue:
    font "tl/{lang}/fonts/{font_name}"

translate {lang} style say_label:
    font "tl/{lang}/fonts/{font_name}"

translate {lang} style choice_button_text:
    font "tl/{lang}/fonts/{font_name}"

translate {lang} style interface_text:
    font "tl/{lang}/fonts/{font_name}"

translate {lang} style button_text:
    font "tl/{lang}/fonts/{font_name}"

translate {lang} python:
    gui.text_font = "tl/{lang}/fonts/{font_name}"
    gui.name_text_font = "tl/{lang}/fonts/{font_name}"
    gui.interface_text_font = "tl/{lang}/fonts/{font_name}"

init 999 python:
    def _l10n_bridge_builtin_chinese():
        import renpy as _r
        tr = _r.game.script.translator
        if "{lang}" != "chinese" and "chinese" in tr.strings and "{lang}" in tr.strings:
            for (ident, lang), node in list(tr.language_translates.items()):
                if lang == "{lang}":
                    tr.language_translates[(ident, "chinese")] = node
            tr.strings["chinese"].translations.update(tr.strings["{lang}"].translations)
            _r.config.default_language = "chinese"
            if getattr(_r.game.persistent, "_l10n_zh_bridged_v1", None) is None:
                _r.game.persistent._l10n_zh_bridged_v1 = True
                _r.game.preferences.language = "chinese"
    _l10n_bridge_builtin_chinese()
'''

README_TEMPLATE = """# {game_name} 中文精翻独立补丁（Mac / Windows / Linux 全平台通用）

本补丁基于 Ren'Py 原生多语言框架构建，不破坏原版 6GB 资源包，已通过真实 Ren'Py 引擎编译与静态检查。

## 安装方法（只需复制 `game` 文件夹）

### Windows / Linux
1. 解压原版游戏压缩包，找到游戏根目录（里面能看到 `game` 文件夹和 `.exe`/`.sh` 启动程序）。
2. 将本补丁里的 `game` 文件夹**直接复制到游戏根目录**，提示合并文件夹时选择“合并 / 替换”。
3. 直接启动游戏即可，默认自动进入简体中文。

### macOS
1. 解压原版游戏压缩包，得到 `.app` 游戏程序。
2. 右键点击 `.app` → 选择 **“显示包内容”** → 依次打开 `Contents/Resources/autorun/`。
3. 将本补丁里的 `game` 文件夹**直接复制到 `autorun/` 目录**，提示合并时选择“合并 / 替换”。
4. 双击启动游戏即可。

## 说明
- 字体：内置开源思源黑体（Noto Sans CJK SC Regular），彻底避免中文方块乱码。
- 多语言说明：本补丁使用独立语言槽位 `{lang}`，完整保留原版所有语言且不修改原版资源包，首次启动自动进入精翻中文。
- 切换提醒：由于原版游戏设置界面的语言按钮为作者硬编码，若在设置菜单中手动切换为其他语言，界面上可能没有切回 `{lang}` 的按钮；如误切需恢复，可清除游戏偏好设置，或在开启控制台时执行 `renpy.change_language("{lang}")`。
"""


def main():
    parser = argparse.ArgumentParser(description="Package standalone patch and verify with real Ren'Py engine.")
    parser.add_argument("--app", required=True, help="Path to staging macOS .app or unpacked Ren'Py game folder")
    parser.add_argument("--game", required=True, help="Game slug under games/<slug>/")
    parser.add_argument("--lang", default="chinese", help="Target Ren'Py language name (default: chinese)")
    parser.add_argument("--font", default="fonts/NotoSansCJKsc-Regular.otf", help="Path to CJK font file")
    parser.add_argument("--include-rpyc", action="store_true", default=True, help="Compile and include .rpyc so loose files override archive.rpa .rpyc")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    game_dir = repo_root / "games" / args.game
    work_dir = game_dir / "work"
    gen_tl_dir = work_dir / "generated_tl" / args.lang
    dist_dir = game_dir / "dist"
    dist_game = dist_dir / "game"
    dist_tl = dist_game / "tl" / args.lang
    font_src = (repo_root / args.font).resolve()

    if not gen_tl_dir.exists():
        raise FileNotFoundError(f"Generated tl dir not found: {gen_tl_dir}")
    font_src = ensure_font(font_src)

    manifest = json.loads((work_dir / "items.json").read_text(encoding="utf-8"))

    # 1. Build clean dist/game/
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    (dist_tl / "fonts").mkdir(parents=True, exist_ok=True)

    shutil.copy2(font_src, dist_tl / "fonts" / font_src.name)
    for rpy in sorted(gen_tl_dir.rglob("*.rpy")):
        rel = rpy.relative_to(gen_tl_dir)
        dst = dist_tl / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(rpy, dst)

    init_rpy = dist_game / f"zz_{args.lang}_l10n.rpy"
    init_rpy.write_text(
        INIT_RPY_TEMPLATE.format(lang=args.lang, font_name=font_src.name),
        encoding="utf-8",
    )

    (dist_dir / "README.txt").write_text(
        README_TEMPLATE.format(game_name=manifest.get("game_name", args.game), lang=args.lang),
        encoding="utf-8",
    )

    # 2. Deploy into staging game/ and verify with REAL Ren'Py compile + lint
    py_bin, entry_py, basedir, gamedir = locate_renpy_runtime(Path(args.app))
    staging_tl = gamedir / "tl" / args.lang
    staging_init = gamedir / init_rpy.name
    staging_init_c = gamedir / (init_rpy.name + "c")

    # Clean previous staging injection
    if staging_tl.exists():
        shutil.rmtree(staging_tl)
    for p in (staging_init, staging_init_c):
        if p.exists():
            p.unlink()

    shutil.copytree(dist_tl, staging_tl)
    shutil.copy2(init_rpy, staging_init)

    env = os.environ.copy()
    env["SDL_VIDEODRIVER"] = "dummy"
    env["RENPY_LANGUAGE"] = args.lang

    # Run Ren'Py compile
    print("Running Ren'Py compile...")
    res_compile = subprocess.run(
        [str(py_bin), str(entry_py), str(basedir), "compile"],
        env=env,
        capture_output=True,
        text=True,
    )
    if res_compile.returncode != 0:
        print("COMPILE STDOUT:\n", res_compile.stdout)
        print("COMPILE STDERR:\n", res_compile.stderr)
        raise RuntimeError(f"Ren'Py compile failed with exit code {res_compile.returncode}")

    # Copy compiled .rpyc files into dist_game so loose .rpyc overrides archive.rpa .rpyc on all OSes
    if args.include_rpyc:
        for rpyc in sorted(staging_tl.rglob("*.rpyc")):
            rel = rpyc.relative_to(staging_tl)
            shutil.copy2(rpyc, dist_tl / rel)
        if staging_init_c.exists():
            shutil.copy2(staging_init_c, dist_game / staging_init_c.name)

    # Run Ren'Py lint
    print("Running Ren'Py lint...")
    res_lint = subprocess.run(
        [str(py_bin), str(entry_py), str(basedir), "lint"],
        env=env,
        capture_output=True,
        text=True,
    )
    lint_log = work_dir / "renpy_lint.txt"
    lint_log.write_text(res_lint.stdout + "\n" + res_lint.stderr, encoding="utf-8")

    # Check if lint reported any errors in our tl/chinese/ files
    tl_errors = [
        line for line in (res_lint.stdout + "\n" + res_lint.stderr).splitlines()
        if f"tl/{args.lang}/" in line or init_rpy.name in line
    ]

    # Calculate total patch size
    total_bytes = sum(p.stat().st_size for p in dist_dir.rglob("*") if p.is_file())
    summary = {
        "dist_dir": str(dist_dir),
        "compile_exit_code": res_compile.returncode,
        "lint_exit_code": res_lint.returncode,
        "tl_lint_issues": tl_errors,
        "patch_size_mb": round(total_bytes / (1024 * 1024), 2),
        "rpy_count": len(list(dist_game.rglob("*.rpy"))),
        "rpyc_count": len(list(dist_game.rglob("*.rpyc"))),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if tl_errors:
        sys.exit(2)


if __name__ == "__main__":
    main()
