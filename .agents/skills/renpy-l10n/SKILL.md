---
name: renpy-l10n
description: Ren'Py 游戏多代理中文本地化流水线操作手册；当需要提取、批量翻译、校验或打包 Ren'Py 视觉小说跨平台中文补丁时必须使用。
---

本流水线面向 Ren'Py 7 与 Ren'Py 8 视觉小说项目，通过引擎原生多语言框架产出 macOS、Windows、Linux 通用的独立汉化补丁，全流程保留原版资源包完整，支持后续游戏版本增量翻译。

主会话仅负责编排工具脚本与派发子代理，不直接读取剧本全文或大段译文。所有脚本位于仓库 `tools/` 目录，按命令说明直接执行或通过 `--help` 查看参数，仅在需要修改逻辑时读取脚本源码。

## 阶段 1：准备运行环境与提取文本

- 若输入为压缩包，将其解压至 `.staging/<slug>/` 临时目录；macOS 下的 `.app` 需先清理隔离属性以确保内置引擎可执行。

- 执行文本与术语候选提取：

    ```bash
    python3 tools/extract_game.py --app <游戏路径> --game <slug> --source-lang auto
    ```

- 提取脚本直接调用游戏内置 Ren'Py 引擎读取内存 AST，自动跳过对 `.rpa` 媒体资源的解包，并在 `games/<slug>/work/` 下生成 `items.json` 与 `term_candidates.json`。

- 根据命令输出的 JSON 摘要确认源语言、总句数、去重后待翻条数与是否已存在内置 `tl/chinese`；默认采用独立语言槽位 `zh_cn` 以避免与原包内置翻译发生标识符冲突。

## 阶段 2：生成术语表与风格基调

- 派发单个轻量低思考子代理读取 `games/<slug>/work/term_candidates.json`，按 [translator-prompt.md](./references/translator-prompt.md) 中的术语表模板生成 `games/<slug>/glossary.json`。
- 术语表需控制在紧凑体积内，包含风格基调、角色译名映射与高频专有名词映射，供后续所有翻译子代理共享前缀以提升隐式缓存命中率。

## 阶段 3：分片与并行批量翻译

- 执行分片脚本生成待翻译 TSV 分片与派发计划（自动命中 `games/<slug>/tm.json` 翻译记忆库并支持断点续传）：

    ```bash
    python3 tools/chunker.py --game <slug> --chunk-size 350 --chunks-per-agent 3
    ```

- 按 `games/<slug>/work/chunk_plan.json` 分波次并行派发轻量低思考翻译子代理（每波建议 8 至 10 个，单子代理处理 3 个分片约 1,000 句），子代理提示词与输出格式遵循 [translator-prompt.md](./references/translator-prompt.md)。

- 翻译子代理在单轮内并行读取术语表与全部输入分片，在下一轮内并行写入全部译文 TSV；遇到术语表之外的高频新专有名词时，直接以 `NEW_TERM\t<原文>\t<译文>` 追加到译文 TSV 末尾。

- 翻译子代理完成写入后仅回复 `OK`，仅在遇到阻塞或无法处理的异常时报告具体错误，避免多余轮次与主会话上下文膨胀。

## 阶段 4：合并、静态校验与冲突处理

- 执行合并与静态校验脚本：

    ```bash
    python3 tools/merge_and_check.py --game <slug> --lang zh_cn
    ```

- 脚本自动回填译文至 `games/<slug>/work/generated_tl/zh_cn/`，更新 `games/<slug>/tm.json`，校验所有占位符、富文本标签与括号平衡，并将校验失败行写入 `work/errors.tsv`、将子代理上报的新术语与冲突项汇总至 `work/proposed_terms.json`。

- 若 `work/errors.tsv` 非空，仅针对报错行派发微型修复子代理输出至 `work/translated/repair_*.tsv` 并重新运行合并脚本，直至缺失数与校验错误数均为 0。

- 若 `work/proposed_terms.json` 中的 `conflicts` 非空，派发单个轻量代理裁定统一译名后更新 `glossary.json` 并修订受影响条目。

## 阶段 5：打包独立补丁与真机编译验收

- 执行打包与引擎验收脚本（首次运行若缺少思源黑体将自动下载至 `fonts/`）：

    ```bash
    python3 tools/package_and_verify.py --app <游戏路径> --game <slug> --lang zh_cn
    ```

- 脚本在 `games/<slug>/dist/` 生成含中文字体、默认中文引导脚本与安装说明的通用补丁，并自动注入临时游戏目录调用真实 Ren'Py 引擎执行 `compile` 与 `lint`。

- 确认 `compile_exit_code`、`lint_exit_code` 均为 0 且 `tl_lint_issues` 为空后，可将 `dist/` 打包为独立 zip 交付，并清理 `.staging/` 临时目录释放磁盘空间。
