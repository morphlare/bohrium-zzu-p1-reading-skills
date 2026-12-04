# 断言字段、异常处置与复跑样例

## 工作接口

`index_sources.py` 写入 `sources`、`paragraphs`、`issues`。来源条目包含 `source_id`、材料报告的元数据、每个实际文件的路径和 SHA-256。段落包含 `source_id`、`locator`、`text`，按来源保留实际段落 ID、文件页或生成的行范围。多个材料格式共享同一论文的 `source_id`，索引报告相同定位的内容分歧。若使用带来源清单的总表，必须用正文段落中明确的 `source_id`。文件物理页、印刷页或图表编号应在结果中按实际区分。

`annotations.json` 的顶层含原始 `case_id` 与 `assertions`。`sources` 可以省去，核验导出会从实际材料索引读取。

| 记录字段 | 填法 |
| --- | --- |
| `id` | 本次的唯一可读编号；核验另产出 `stable_id`，对作用域一致的同一命题可重复生成 |
| `claim / subject / relation / object` | 单一可核查主张与主客体，保留比较和方向 |
| `predicate_id` | `uses_method`、`measures`、`reports_value`、`estimates`、`greater_than`、`lower_than`、`differs_from`、`reports_no_detected_effect`、`associated_with`、`has_limitation`、`supports`、`contradicts`；可用 `case_defined:qualified_relation` 记录题面自定义关系 |
| `conditions` | 字符串数组，条件包括人群、设备、剂量比例、时间窗、版本、模型/样本等实际影响适用范围的字段 |
| `polarity` | `affirmed`、`negated`、`no_detected_effect`、`unclear`。统计未达到显著性使用对应分析的有限表述 |
| `modality` | 如 `observed`、`attributed`、`proposed`、`inferred`、`limitation` 或题面取值 |
| `support / support_reason` | `direct`、`inferred`、`conflicting`、`insufficient`；解释证据覆盖范围、前提、冲突条件或缺口 |
| `evidence` | `source_id / locator / quote / role` 列表。`role` 为 `direct`、`premise`、`context`、`counterevidence`。引文在论文内唯一时脚本可由 `source_id` 和短引定位。歧义时提供实际 `locator` 和字符起点 `start` |
| `support_spans` | 需要锁定的字面成分，含 `field`（`subject`、`predicate`、`object`、`condition`、`value`）、`evidence_index`（从 0 开始）、`text`。数值带单位和正负号，区间保留完整；例如 `12.40 ms`、`2.7%–3.5%` |

输出的 `evidence.start/end` 计数单位为该索引段落 Unicode 码点，起点包含、终点排除。从实际锚点逐字切片得到引文。索引内容为 OCR 或结构化表格时，另保留真实原页/表格定位供复看。重复片段需用更完整的引用或明确起点。补齐限定词与前后链接时可多条证据分别定位。

合成最小形状（实际写入的来源和 p ID 以索引为准）：

```json
{
  "case_id": "synthetic-nanopublication-demo",
  "assertions": [
    {
      "id": "demo-01",
      "claim": "Under the indoor lamp, board A's mean read time was 12.40 ms.",
      "subject": "board A mean read time",
      "relation": "reported value",
      "predicate_id": "reports_value",
      "object": "12.40 ms",
      "conditions": ["under the indoor lamp"],
      "polarity": "affirmed",
      "modality": "observed",
      "support": "direct",
      "support_reason": "The sentence identifies the board, statistic, condition, and measured value.",
      "evidence": [{"source_id":"A","locator":"p1","quote":"Under the indoor lamp, board A's mean read time was 12.40 ms","role":"direct"}],
      "support_spans": [{"field":"value","evidence_index":0,"text":"12.40 ms"}]
    }
  ]
}
```

同一 `stable_id` 的报告变化需保留对应来源修订信息。TriG 默认只输出可以直接支持的断言；题面允许推论时可用 `--include-inferred`，其图中写明支持级别与理由。冲突和证据不足条目保留在 JSON 中。RDF 标识为结果内确定性的本地 URN。

## 复跑样例

从 Skill 目录执行以下示范。脚本生成两篇中性的合成资料，载入明确标注的示范语义标注，并交付实际 `assertions.json`、`nanopublications.trig` 和合成契约的 `result.json`。生成结果全在自选工作目录。样例标注只用于此示例。

```sh
python3 examples/verify_demo.py --work /tmp/nanopublication-demo
```

本地实际运行覆盖 2 个来源、20 条断言、20 个可逐字重定位的引文、20 个 TriG 动态导出的出版物。相同输入重复生成的 TriG 字节一致。使用同一批标注分别做基础 JSON 形状检查与证据审计。四个故障注入均能通过基础形状检查，证据审计均检出。四项是跨篇错署、数值截短、同一命题重复，以及把统计未检出写成肯定结果。

另用归档的首版校验器复跑同一批标注和四个变体。两版均接受完整标注，首版检出四项中的跨篇错署一项，本版检出四项。对比只运行两版的本地验证函数，旧版通过其兼容的段落数组接收同一批实际输入。

这是对机械核验能力的合成材料诊断。平台固定案例上的内容质量、用时与白板对照以官方实际运行结果为准。实际运行中，重点人工核实主体指向、条件范围和最小证据是否足以支持结论。修订受控谓词时，在 `scripts/nanopub.py` 的 `PREDICATES` 和此表同步维护后复跑示范。
