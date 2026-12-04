# 图谱字段、查询接口与示范

## 数据工作格式

`index_sources.py` 输出 `sources`、`paragraphs` 与 `issues`。每篇有独立 `source_id`、可得的题名、作者、许可、版本和哈希。每个锚点在 `(source_id, paragraph_id)` 下唯一。清单元数据和各篇解析结果分开核对。汇总正文索引只采有显式 `source_id` 的段落，优先保留论文原件的位置和文本。

| 行类型 | 字段 |
| --- | --- |
| `graph.json` 顶层 | 原始 `case_id`、`nodes`、`edges`、`alignments`。可从索引导出真实 `sources` |
| 节点 | `id`、`label`、`type`、`aliases`、`scope`、`evidence`。跨篇概念 scope 为 `{"kind":"concept"}`。某论文的具体实体 scope 为 `{"kind":"instance","source_id":"A"}` |
| 边 | `id`、定向的 `subject / predicate / object`、`evidence`、`evidence_strength`、`conditions`。具体研究边填写 `context_source_id`，较长限定在结构化字段保留。`subject/object` 指已有节点 |
| 权衡依据 | `alignments` 记录 `decision / reason / evidence`，附相关节点或术语。`merge_concept` 用目标 `node_id` 和 `identity_basis`（`explicit_alias`、`shared_identifier` 或 `consistent_definition` 之一）。`keep_separate` 或 `unresolved` 附原因并保留候选来源 |
| 证据 | `source_id`、真实 `paragraph_id`、连续原文 `quote`。若短引重复，标明实际 `start`，或用更充分的引文 |
| 数值与限定 | 可用 `value_spans` 逐个定位到证据数组的 `evidence_index`（从 0 开始）和连续 `text`，保持精确数值、单位、符号和量纲；图查询会保留原边字段 |

证据强度允许 `direct`、`attributed`、`hypothesis`、`conflicting`。名词和大小写相同可帮助检索，判断概念等价时须保留定义、权威标识或明确同义关系。常见边与方向可按任务改用合适受控词表。

| 示例关系 | 方向 |
| --- | --- |
| `uses` | 研究或任务 → 方法、数据集、设备或概念 |
| `tests` | 研究或方法 → 被测试样本、数据集或假设 |
| `reports` | 主体或研究 → 实际观察或数值记录 |
| `compares_with` | 观察或主体 → 明确指定的参照 |
| `supports`、`contradicts` | 源内证据或检验结果 → 论断；保留比较条件与来源独立性 |

`rules.json` 可按实际类型规定方向与证据条件。以下是合成示范的一条约束。

```json
{
  "uses": {
    "subject_types": ["study"],
    "object_types": ["method"],
    "single_source": true,
    "direct_only": true
  }
}
```

## 查询

`queries.json` 是对象数组。每项有唯一 `id`、`kind`，可附原始 `question`。节点选择器支持 `id`、`label`（含别名的完整词形匹配）、`type`、`source_id`、`min_sources`。全部过滤条件同时成立。

```json
[
  {"id":"shared","kind":"node","selector":{"label":"RC","min_sources":2}},
  {"id":"reported-A","kind":"edge","predicate":"reports","subject":{"label":"Strip X","source_id":"A"},"condition":"diffuse fixture","source_id":"A"},
  {"id":"study-path","kind":"path","start":{"id":"study-A"},"steps":[{"predicate":"uses","source_id":"A"},{"predicate":"uses","direction":"in","source_id":"B","to":{"id":"study-B"}}]}
]
```

边查询支持 `subject/object` 选择器、`predicate`、证据 `source_id`、完整 `condition`。路径的每一步有谓词，支持 `direction`（`out` 或 `in`）、所在 `source_id` 与目标选择器 `to`。执行简单路径并返回实际命中边、端点和各自证据。`no_match` 描述当前查询范围下无图结果，可结合来源覆盖和材料缺口判断。少量明确条件的查询便于直接核对，宽泛多跳查询可先定起点和谓词再执行。

GraphML 可选输出 ID、标签、关系与完整证据 JSON 数据字段。可通过 XML 解析器核对节点、边和证据，也可由相应图工具查看。如某篇只得到部分段落，结合 `source_coverage` 说明受影响的结果。

## 复跑样例

从 Skill 目录运行以下命令。脚本生成中性合成的两篇资料，一篇 JSON，一篇 JATS，另有汇总索引和清单。载入示范语义标注并执行查询，工作目录内生成 GraphML、结构化图谱、查询报告和合成契约的 `result.json`。

```sh
python3 examples/verify_demo.py --work /tmp/literature-graph-demo
```

实际本地运行得 2 个来源、4 个独立段落、7 个节点、6 条边。四次查询分别命中 1、1、1、0，用于核对跨篇概念、由概念相连的路径、正确条件的独立样本读数、无对应条件的读数。重复导出 GraphML 字节一致，XML 复读节点和边计数一致。将跨篇样本误并、关系方向逆置、数值截短、缺失合并依据这四个变体送入同一流程；基础 JSON 形状检查均通过，来源、方向或数值核验均能拒绝。

另用归档的首版校验器复跑同一图和四个变体。两版均接受完整图谱，首版接受四个变体，本版检出四项。对比使用同一语义标注和段落文本，仅运行两版的本地验证函数。

示范衡量的是本地机械约束和查询的实际表现。平台固定案例或基础 Agent 对照分数由平台生成。扩展领域时保持 `evidence` 结构并更新关系词表和规则，针对新的对象和关系实际执行查询，记录分歧证据与限制。
