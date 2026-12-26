# 子代理提示词与数据格式规范

## 术语表种子子代理提示词

派发单个轻量低思考子代理，读取 `games/<slug>/work/term_candidates.json` 并写出 `games/<slug>/glossary.json`：

```text
读取 <abs_path>/games/<slug>/work/term_candidates.json，分析角色列表、变量、高频专有名词与抽样台词，生成紧凑合法的简体中文本地化术语与风格配置文件并写入 <abs_path>/games/<slug>/glossary.json。

JSON 结构要求：
- "style_guide"：5 至 8 条简洁中文规范，明确题材基调、现代自然口语化表达、全角中文标点（，。！？……“”（））、内心独白括号保留规则，以及占位符与标签原样保留要求。
- "characters"：角色变量或原名到统一中文译名的映射。
- "terms"：高频专有名词、地名、组织、昵称与关键 UI 术语的统一中文译名映射。

整个 JSON 控制在 150 行以内以利于多代理缓存复用。写入完成后仅回复 OK，仅在出错时说明原因。
```

## 批量翻译子代理提示词

每个翻译子代理固定承载 2 至 3 个分片（约 700 至 1,050 句），使用低思考档位模型执行：

```text
你是专业简体中文视觉小说本地化译者。

1. 在同一轮内并行读取术语表与分配给你的全部分片文件：
   - <abs_path>/games/<slug>/glossary.json
   - <abs_path>/games/<slug>/work/chunks/<chunk_a>.tsv
   - <abs_path>/games/<slug>/work/chunks/<chunk_b>.tsv
   - <abs_path>/games/<slug>/work/chunks/<chunk_c>.tsv
2. 严格遵循 glossary.json 中的风格基调、角色译名与术语表，在下一轮内并行写出对应的译文文件（Overwrite=true）：
   - <abs_path>/games/<slug>/work/translated/<chunk_a>.tsv
   - <abs_path>/games/<slug>/work/translated/<chunk_b>.tsv
   - <abs_path>/games/<slug>/work/translated/<chunk_c>.tsv

输出格式约束：
- 每行固定为两列制表符分隔：<id>\t<中文译文>，不重复输出说话人或原文。
- 按原顺序覆盖输入文件中的每一个 id，不遗漏、不合并、不改号。
- 原样保留全部变量占位符（[var]、%(var)s、%%）与 Ren'Py 文本标签（{i}、{/i}、{b}、{color=...}、{w}、{nw} 等），确保括号成对闭合。
- 换行保持转义形式 \n，译文内部不出现原始换行符或制表符。
- 统一使用全角中文标点（，。！？……“”（））。
- 若遇到 glossary.json 未收录的高频新专有名词，在对应译文 TSV 文件末尾追加行：NEW_TERM\t<原文>\t<译文>。

全部文件写入成功后仅回复 OK；仅在发生阻塞或异常时报告具体错误。
```

## TSV 与术语汇总数据结构

- 输入分片（`work/chunks/chunk_XXXX.tsv`）：三列 `id\tspeaker\ttext`，首行为表头。
- 输出译文（`work/translated/chunk_XXXX.tsv`）：两列 `id\ttranslated_text`，可选末尾附带 `NEW_TERM\tsrc\tzh`。
- 术语冲突汇总（`work/proposed_terms.json`）：由 `tools/merge_and_check.py` 自动从全部译文分片汇总生成，包含 `all`（全部上报术语列表）与 `conflicts`（存在多个不同译文的冲突项）。
