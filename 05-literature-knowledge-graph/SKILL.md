---
name: 05-literature-knowledge-graph
description: 将多篇科研原文索引为有来源证明的实体和关系，核验跨论文概念与独立样本的边界，执行带证据的图查询并导出 JSON 或 GraphML。用于文献知识图谱构建、对齐和关系核验。
---

# 构建可验证、可查询的论文图谱

先读 `/input/case.json` 和 `/input/task.md`，确定 `case_id`、问题、实体关系类型、实际文件和输出格式。索引和草稿放 `/app/work`；实际交付放 `/app/output`。平台通常在 `/skills/weekly-skill` 挂载 Skill。

## 1. 确定两篇独立来源和真实位置

- 汇总包优先读取 `corpus-manifest.json`。分别登记两篇真实 DOI、作者、版本、许可和来源哈希。根级 DOI、标题和作者归属第一篇。由各论文材料或汇总记录的显式 `source_id` 确认第二篇。合并同篇的 JSON、Markdown、XML 等表现形态。以 `secondary-publisher.xml` 核对线性化的公式或段落内容。
- 原始位置保留 `source_id` 加实际 JATS `paragraph_id`。无原 PDF 的案例使用 JATS 段落 ID。用 `--source SOURCE_ID=PATH` 指定独立论文；有 `material.json` 显式来源段落时，加 `--aggregate` 交叉校对。按实际材料路径和清单 ID 替换下面的占位值。
- 索引完成后查看 `issues`、两篇各自的锚点数，并从每篇抽查至少一个已知段落和自己的元数据。定位失败时试原始 XML 或人工选段并引用实际段落 ID。缺图像、附件或底层数据时标记缺口。从可用原文完成其余范围。

```sh
python3 /skills/weekly-skill/scripts/index_sources.py \
  --manifest /input/corpus-manifest.json \
  --source FIRST_ID=/input/primary-material.json \
  --source SECOND_ID=/input/secondary-material.json \
  --aggregate /input/material.json --output /app/work/anchors.json
```

## 2. 先在篇内构建，再对齐跨篇概念

- 针对用户查询先列需要的研究对象、方法、可比较条件、度量与结果。逐篇构建节点和定向关系。每个实质节点和边需要该论文短引、`source_id`、原始 `paragraph_id`。关系条目保留受试对象、条件、结论方向、单位、比较基准、测量时间和限定语。直接观察、文献转述、假说和冲突分开标记。共现用作查找线索。
- 每个对象标明 `scope.kind`。跨篇可共用方法/材料概念由权威标识、明确别名关系或一致定义支持；实际样本、材料批次、执行实例、数据划分和测量结果绑定论文自己的 `scope.source_id`。对齐记录给两篇短引和理由；汇总相同词形后仍检查上下文是否同义。逐篇保留带条件和证据的结果，确保同名样本和不同实验条件仍可分别查询。
- 同一个证据只挂在它真实支持的对象和关系上。每条具体实验关系填写 `context_source_id`。跨篇结果有分歧时保留两条依据，报告条件或方法可比性的限度。新论文补入时沿用已核对节点 ID，并记录新别名、合并候选或冲突。按 [字段与可执行示例](references/schema.md) 写工作图 `graph.json`、关系约束 `rules.json` 和任务查询 `queries.json`。

## 3. 真正执行查询，再交付

为题意写至少三个具体查询。用 `node` 查跨篇定义或别名，`edge` 查来自指定研究、满足具体条件的定向结果，或 `path` 展示证据连接链。以实际查询问题为准；返回结果子图以及其节点、边、来源和短引。零匹配描述索引和筛选范围；别名歧义保留候选，确认失败时列出缺失依据。路径用于说明图关系的连接，解释数据时单独核对证据方向、阶段和条件。

```sh
python3 /skills/weekly-skill/scripts/query_graph.py \
  --graph /app/work/graph.json --paragraphs /app/work/anchors.json \
  --rules /app/work/rules.json --queries /app/work/queries.json --minimum-queries 3 \
  --report /app/work/query-report.json --export-json /app/work/verified-graph.json
```

核对 `source_coverage` 中两篇的节点和边，实际执行次数、至少三个命中或有范围的无命中、节点端点、对齐记录和证据偏移。题目要求时附加 `--graphml /app/output/graph.graphml`。其他格式从核验后的数据导出，保留源位置和关系条件。需要 Office 产物时同时真实渲染 PDF 或 PNG。把实际文件放进 `/app/output`，并映射到 `case.json` 原始 `output_contract`。用 `scripts/result_contract.py --case /input/case.json --values /app/work/values.json --output /app/output/result.json` 校验并写入。每个最终文件可附一个 `--artifact FILE`；遇特殊契约时按原契约用 `--require KEY` 显式检查。值内保留实际运行状态、不确定项、来源和变更记录。部分结果写清受影响的论文、子图和查询。

核心依赖 Python 3.9+ 标准库。机器约束负责定位、端点类型、来源和作用域；关键关系和概念等价由执行 Agent 结合原文判断。参见 [本地双篇、四查询验证](references/schema.md#复跑样例)。

