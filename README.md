# renpy-l10n

面向 Ren'Py 7 / 8 视觉小说游戏的通用中文本地化工具链与多代理工作流，产出 macOS、Windows、Linux 全平台通用的独立汉化补丁。

## 背景

多数 Ren'Py 游戏的脚本打包在数 GB 的 `.rpa` 归档中，直接解包重打不仅耗时且容易破坏游戏逻辑，版本更新时还需返工。本项目利用 Ren'Py 原生多语言框架，在不修改原版资源包的前提下完成全自动文本提取、去重、低成本并行翻译、静态防崩校验与真实引擎编译验收，最终仅输出几十 MB 的独立外挂补丁。

## 架构流程

```mermaid
flowchart LR
    A["Ren'Py 游戏包 (.app / PC)"] --> B["extract_game.py\n内存 AST 提取与去重"]
    B --> C["term_candidates.json\n静态角色与术语候选"]
    B --> D["chunker.py\nTM 增量过滤与分片"]
    C --> E["轻量代理\n生成 glossary.json"]
    E --> F["并行低思考翻译代理\nTSV 批量翻译 + NEW_TERM"]
    D --> F
    F --> G["merge_and_check.py\n回填 .rpy + 占位符/标签校验"]
    G --> H["package_and_verify.py\n注入字体 + Ren'Py compile/lint"]
    H --> I["dist/ 独立跨平台补丁"]
```

## 核心特性

- **一端翻译，全平台通用**：产出的 `game/` 外挂补丁可直接用于 macOS、Windows 与 Linux，无需修改或重打包原版 `.rpa`。
- **增量翻译与断点续传**：内置翻译记忆库（`tm.json`），游戏发布小版本更新时自动复用已有译文，仅翻译新增台词；中断后可从精确分片续跑。
- **极致成本优化**：Python 确定性提取剥离 Ren'Py 模板代码并自动去重（含回放场景重复台词）；子代理采用共享术语表前缀 + 紧凑两列 TSV 并行读写，充分命中隐式上下文缓存。
- **三层零主会话膨胀术语管理**：静态提取角色与变量 → 前置生成紧凑术语表 → 译文末尾附带 `NEW_TERM` 上报并由脚本自动汇总冲突至 `proposed_terms.json`。
- **真实引擎编译验收**：内置占位符/标签/括号静态校验，并在交付前调用游戏自带 Ren'Py 引擎执行 `compile` 与 `lint`，确保运行零报错。
- **开箱即用的中文字体**：自动获取开源思源黑体（Noto Sans CJK SC Regular）并配置样式覆盖，彻底避免方块乱码。

## 环境要求

- Python 3.8+（无第三方 Python 依赖，纯标准库实现）
- 目标 Ren'Py 游戏本体（需包含游戏自带的 Ren'Py 运行时，用于提取 AST 与编译验收）

## 快速开始

### 1. 提取文本与术语候选

```bash
python3 tools/extract_game.py --app <游戏路径(.app或PC目录)> --game <game-slug> --source-lang auto
```

### 2. 生成分片计划

```bash
python3 tools/chunker.py --game <game-slug> --chunk-size 350 --chunks-per-agent 3
```

### 3. 术语表生成与并行翻译

将 `games/<game-slug>/work/term_candidates.json` 交给轻量模型生成 `games/<game-slug>/glossary.json`，随后按 `work/chunk_plan.json` 批量翻译 `work/chunks/chunk_*.tsv` 并输出两列译文至 `work/translated/chunk_*.tsv`。

若使用支持 Agent Skills 的编程助手（如 Antigravity），仓库已内置完整操作手册 Skill [SKILL.md](.agents/skills/renpy-l10n/SKILL.md)，可直接由 Agent 全自动编排执行。

### 4. 合并与静态校验

```bash
python3 tools/merge_and_check.py --game <game-slug> --lang zh_cn
```

若 `games/<game-slug>/work/errors.tsv` 非空，修复对应行并放入 `work/translated/repair_*.tsv` 后重跑合并。

### 5. 打包通用补丁并执行真机编译验收

```bash
python3 tools/package_and_verify.py --app <游戏路径(.app或PC目录)> --game <game-slug> --lang zh_cn
```

验收通过后，独立补丁位于 `games/<game-slug>/dist/`，将其中的 `game/` 目录复制到对应平台游戏目录即可生效。

> [!NOTE]
> 补丁采用独立语言槽位 `zh_cn`，完整保留原版游戏自带的所有语言且不修改 `.rpa` 资源包，首次启动默认进入精翻中文。由于各游戏内置设置菜单的语言按钮通常为硬编码，若在游戏设置中手动切换至其他语言，菜单中可能不会出现切回 `zh_cn` 的按钮（如需恢复，可通过重设游戏语言偏好或使用 `Shift+O` 控制台执行 `renpy.change_language("zh_cn")`）。

## 目录结构

```text
renpy-l10n/
├── .agents/skills/renpy-l10n/   # Agent 操作手册 Skill（含子代理提示词规范）
├── tools/
│   ├── extract_game.py          # 内存 AST 提取、去重与术语候选扫描
│   ├── chunker.py               # 场景顺序分片、TM 复用与断点续传
│   ├── merge_and_check.py       # 回填 .rpy、占位符/标签校验与术语冲突汇总
│   └── package_and_verify.py    # 字体注入、独立补丁打包与 Ren'Py compile/lint
├── fonts/                       # 运行时自动下载缓存开源中文字体（不入库）
├── games/                       # 按游戏隔离的本地工作区与产出补丁（不入库）
├── README.md
└── LICENSE
```

## 许可证

本项目基于 [MIT License](LICENSE) 开源。
