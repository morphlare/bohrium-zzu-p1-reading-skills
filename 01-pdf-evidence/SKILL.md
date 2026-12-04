---
name: 01-pdf-evidence
description: Parse research PDFs into source-anchored sections and blocks, repair two-column reading order, and recover verifiable text, tables, captions, and formula identifiers. Use when the requested output depends on document layout or exact PDF evidence.
---

# Research PDF Layout and Evidence

## 从原件直接得到可复核的解析稿

先读实际案例的任务、原始 `output_contract` 和文件清单。按原始 `case_id` 建立 `/app/output/result.json` 初稿，分别列出要求还原的章节、对象和待核字段。尽早运行下列命令取得真正的区块、正文、行坐标和表格，在剩余时间内优先核对题目点名的对象。工作路径中的文件名替换为真实文件名。

```bash
S=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$S/scripts/parse_document.py" "/input/materials/paper.pdf" -o /app/work/document.json --markdown /app/work/reading.md
```

- 用 `pages[].blocks` 的顺序重建逐段正文，每段带 `page/block_id`。核对原文换行和连续页、双栏和跨栏的交界。将标题、作者、单位、摘要、分级标题、脚注、参考文献逐项映射到真实区块，分清未出现与漏提取。识别的标题、表题关联、页眉页脚和脚注都是候选项，按页面像素裁定。重复边栏另存于 `possible_running_margins`，可追溯到原位置。
- `tables[].cells` 有真实的 `row/col/rowspan/colspan/bbox`，行列从 1 起。对无线框表、扫描表或漏检对象，先用 `pdftoppm -f P -l P -r 180 -png FILE PREFIX` 渲染该页，按横坐标划列，按基线和行距划行，核对单位、合并区、空格与破折号。多页表用相同表号及列标题确认续接，并给每行保留原页。不得用相邻段落的数字补表格。
- 公式优先保存原始 Unicode 或经视觉核实的 LaTeX 和原编号；原文中的上下标可从 `spans[].origin/size/flags` 与裁图核对。取图题的页框与图片区域分别记录。PDF 文字不含屏幕上看到的符号时，交付定位、可读部分和待核字符。仅在真的看过图片时记录已视觉验证。
- PyMuPDF 1.23+ 存在时，从实际相交的矢量线恢复网格和合并单元格。若没有 PyMuPDF，脚本依次尝试 pdfplumber 和 Poppler；只有词框时，会在表题附近生成基于词对齐的候选表，需看图确认。扫描页会尝试用渲染器与 Tesseract 转录，中文/混合页在语言包可用时加 `--ocr-lang chi_sim+eng`。混合页面的无文字图片区单独裁图检查。工具缺失或部分页失败时，按 `--first-page P --last-page P` 分页恢复，记录确实影响的区域。
- 交付结构化全文或表格时，将校正后的内容作为实际文件放入 `/app/output`，并按原合同在 `result.json` 中写入对象、路径、证据和未决项。检查每个请求对象的标题/末行和数值格，确认路径可打开；面向问答的案例同时直接写清问题的答案。遇到很长的 PDF，从磁盘只读所需页、表格、标题和证据，避免在对话中粘贴整份 JSON。

**可重复运行的合成样例。** 在有 PyMuPDF 1.23+ 的环境运行 `python3 examples/check_layout.py`。原始 PDF 的写入顺序交替左右栏，预期读序为先五行左栏再五行右栏，并保留表头、两行数据共六格的坐标、表题和第二页节标题。此例用于检验读序与定位。作为库使用时可按需安装 PyMuPDF，赛场优先使用镜像已有工具。

## Start from the supplied PDF

Read `/input/case.json`, the supplied `task.md`, and the original `output_contract`. List the actual material files and identify the PDF, page scope, requested elements, and required output fields. Inspect the PDF itself. Keep PDF page indices (1-based physical pages), printed page labels, and source identifiers distinct. Use printed labels only after observing them.

On the Bohrium image, check `/input/environment/resources.yaml` or the provided resource directory for the installed extraction and rendering tools. Use `/app/work` for intermediate data. With Poppler `pdftotext` available, run the included helper from the skill directory (`/skills/weekly-skill` on the evaluator):

```bash
python3 /skills/weekly-skill/scripts/pdf_layout.py actual.pdf -o /app/work/layout.json
```

Pass `--first-page` and `--last-page` when the task requests a specific range. The helper uses Python 3.9+ standard library and Poppler `pdftotext -bbox-layout`. It records coordinates in PDF points measured from the top-left and derives reading order from two supported columns and full-width blocks. It retains source block IDs, line boxes, suspected running margins, and pages requiring visual review. If the runtime supplies XHTML from `pdftotext -bbox-layout`, pass that file with `--bbox-xml` and the correct starting physical page. Treat word spacing, line breaks, and the heuristic column order as proposals to verify against the original. For a missing executable, use the provided PDF text/layout tool; for an extraction failure, record the error and try the available renderer or OCR on the affected pages.

## Review layout before reconstructing content

1. Inspect the first page, a representative body page, all pages used as evidence, and every page flagged for layout review or an absent/unreadable text layer. Render only the relevant pages at readable resolution. Check the title/abstract band, any mid-page full-width element, body columns, footnotes, and the reference section separately. Within each band, follow the document's reading direction and finish a column before crossing. Inspect overlaps and rotated/inset material individually. Retain both original and corrected order when a repair changes the result.
2. Build a section outline from actual labels and visible styling. Assign each paragraph its heading path and source block identifiers. Join a hyphenated or cross-page line only when adjacent fragments and the rendered source support the join. Preserve line breaks inside equations, tables, lists, and verbatim excerpts where they carry meaning. Keep recurring headers, running page numbers, figure/table captions, footnotes, and references individually typed and anchored.
3. Treat a figure, equation, and table as spatial objects. Record its exact label, caption or number, page, box, and nearby textual references. For tables, identify header levels, unit-bearing columns, spanning cells, row labels, blanks, and notes from visual cell boundaries. Join a continuation only when the label or header/columns and row sequence match. For formulas, cross-check glyphs, subscripts, superscripts, and signs against rendered crops. Preserve the unreadable region and identify its location when transcription remains ambiguous.
4. For image-only pages, render at appropriate resolution and use the installed OCR engine with the source language if available. Keep OCR-derived text and its uncertain characters identifiable. Check numbers, names, formulas, and headers against the pixels before using them as evidence. Record inaccessible encrypted pages, missing pages, or material mismatches explicitly.

## Deliver and verify

Map each requested result to the smallest useful evidence span. Include the supplied document ID or filename, physical page, visible printed label when relevant, an exact source fragment where readable, and a section/figure/table/line or bounding box. Preserve original units and visible symbols. For an unanswered item, distinguish absent reporting, unreadable evidence, a missing input, and conflicting passages. List the affected fields and what a reviewer can inspect.

Before finalizing, count the requested and inspected pages, confirm that all requested sections/items are accounted for, verify a sampled first/last line against each layout band, and audit high-risk table or equation values directly. Use the exact supplied fields and shapes in `/app/output/result.json` with the original `case_id`. Include processing status, source locations, uncertainties, and corrections according to the contract. Put only actual final deliverables in `/app/output`. For editable Office artifacts, also render the required real PDF or PNG preview. Never use a demonstration as case output.

**Synthetic invocation example.** For a one-page `sample.pdf` with two columns, run `python3 scripts/pdf_layout.py sample.pdf -o work/layout.json` from the skill folder. A diagnostic entry might read `page=1`, `column_mode=two`, `block_id=p0001-b003`, `bbox=[44.0, 137.0, 238.0, 182.0]`. Compare that box with the rendered source before quoting it in a result.
