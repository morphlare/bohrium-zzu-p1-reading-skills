---
name: 04-nanopublication
description: 把原始科研论文提炼为有条件范围、可回查证据和版本信息的原子断言，核对逐字证据及数值，并导出结构化 JSON 或 Nanopublication TriG。适用于科研结论拆解、证据审计与知识单元交付。
---

# 生成带证据的 Nanopublication

读 `/input/case.json` 和 `/input/task.md`，登记真实 `case_id`、材料、输出字段、断言数量、范围和输出语言。优先完成可核验的必需字段。用 `/app/work` 存索引和草稿，在 `/app/output` 交付实际产物。评测时 Skill 位于 `/skills/weekly-skill`。

## 1. 从实际原件建立锚点

按任务材料指定 `source_id`、文档版本和可信定位。遇到多个版本，分别登记并核对指定版本。先用 `scripts/index_sources.py` 为每篇材料建立独立索引。脚本支持带段落标识的 JSON、JATS XML、UTF-8 Markdown/文本和 CSV/TSV。选择材料时查实际路径；有来源清单时加 `--manifest`。

```sh
python3 /skills/weekly-skill/scripts/index_sources.py \
  --source SOURCE_ID=/input/ACTUAL_PAPER_FILE \
  --output /app/work/anchors.json
```

有文字层的 PDF 可索引 `pdftotext -layout` 的实际文件页；表格、公式、跨栏和扫描件需查看原版或 OCR 核验。印刷页码与文件页序分开标注。无可靠文本时记录文件和位置缺口，保留其余来源。检查索引 `issues`、每篇锚点数和版次。源 metadata 缺 DOI、作者、年份或版本时按契约置空并记录。CSV 锚点是保留列名的逻辑表格行。

## 2. 从证据写断言

- 优先覆盖任务指定的结论、主结果和限制。先选可独立核验的原文证据，再写“主体—方向性关系—客体”。比较、条件变化、共变、因果、负结果用各自的谓词、极性和模态。并列关系拆开；联合条件同时保留。区分论文作者观察、作者假设与转述；保留引用对象和研究版本。
- 锁定比较基准、量纲、原始数/单位、分母、区间、时间窗和样本。先定位实际结果句，再用表头、脚注或材料定义补最少必要上下文。每段证据用原文件的连续短引，数值及限定用 `support_spans` 锁定。表格比较涉及多个单元格时每个单元格独立锚定并附表头或行名。未报告、明确否定与未达到统计显著性分别写明。
- 逐条进行反向核查。从引文能否复述主体、方向、规模和作用范围。将证实的断言标 `direct`，允许的推论标 `inferred` 并保留原始前提和推导；有相反或条件冲突的证据保留两边并解释可比性；证据不足则明确不确定或进一步收窄。为每条写置信依据，使用分级事实依据。合并同来源、同一条件下的同一命题证据，分立独立研究或不同条件的观察。
- 依据 [字段与运行示例](references/schema.md) 写 `/app/work/annotations.json`。用 `predicate_id` 与命题的原文关系、极性和模态对齐；任务提供词表时映射该词表。将任务要求的案例 ID、目标和取舍保存在工作记录。

## 3. 核验并生成实际文件

```sh
python3 /skills/weekly-skill/scripts/nanopub.py \
  --anchors /app/work/anchors.json --draft /app/work/annotations.json \
  --report /app/work/nanopub-audit.json --export-json /app/work/assertions.json
```

按任务需要附加 `--trig /app/output/nanopublications.trig`。脚本计算稳定的条件化断言 ID、准确的引文位置和置信分类，检测重复命题、不可定位的引文以及数值和限定失配。检查审计计数，将冲突和缺口纳入原契约的相应字段。TriG 为原子断言、来源、发布信息和头图建立四个相联命名图，绑定论文版本和证据偏移，并以 RDF 语句表示条件化断言。按任务指定的序列化或词表处理导出。环境有 RDF 解析器时解析并核对图与断言数。

把实际结果映射到 `case.json` 原始的 `output_contract`。将严格匹配字段和类型的值写 `/app/work/values.json`；引用最终文件的相对路径。用 `scripts/result_contract.py --case /input/case.json --values /app/work/values.json --output /app/output/result.json` 校验并写出。每个实际文件可加一个 `--artifact FILE`；契约形状特殊时以原文明确要求为准，用 `--require KEY` 写明其键。输出范围、运行状态、核验来源、修改和不确定项由实际执行决定。需要 Office 产物时同时真实渲染 PDF 或 PNG。若预算有限，先写可复核的部分结果及缺口。

核心依赖 Python 3.9+ 标准库。PDF 索引可用评测镜像的 Poppler；语义拆分和证据充分性由执行 Agent 逐条判定，脚本验证数据结构、原文字面对应和序列化。参见 [两篇合成资料和 20 条样例的可执行复核](references/schema.md#复跑样例)。

