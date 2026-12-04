---
name: 03-evidence-notes
description: Turn research papers into section-aligned notes and a searchable research card with verified source excerpts, explicit study conditions, and supported limitations. Use for evidence-linked literature summaries and reusable reading notes.
---

# Evidence-linked literature notes

## Locate the source and its structure

In Bohrium, open `/input/case.json` and `/input/task.md` first. Capture the actual `case_id`, requested coverage, output language, source names, and exact `output_contract`. Read the supplied paper and source file details. Keep versions distinct. A JSON, Markdown, or PDF view of the same paper keeps the same identity. Use `/app/work` for working data and `/app/output` for requested final outputs.

```bash
python3 /skills/weekly-skill/scripts/index_source.py SOURCE -o /app/work/source.json
```

The Python 3.9+ standard-library indexer supports Markdown, text, structured JSON, and JATS. Use supplied `--source-id` and JSON `--records-key document.paragraphs` or `--text-key content` when needed. Inspect the actual index and respect the original section sequence and source locators. Use source metadata, section map, native IDs, and original paragraph order. The [worked example](references/worked-example.md) documents the index and evidence record formats.

For PDF, inspect the authoritative PDF and compare its text with rendered pages for multi-column ordering, tables, and glyphs. The pinned tools in `environment/resources.yaml` describe available extractors/renderers/OCR. Build a source index with real page/region anchors for cases beyond the parser's formats. Preserve printed and physical page numbers distinctly. Never turn a JATS or JSON paragraph ID into a PDF page. Record unavailable, unreadable or missing sources where they affect findings.

## Draft from evidence and conditions

Work from an ordered coverage map. Follow the paper's actual sections and argument, then select evidence relevant to the case. Make one note per defensible claim. Use the supplied original identifiers wherever possible. Quote a minimum supporting excerpt in the identified unit. For tables cite exact row, column, comparator, and unit. For figures bind panel and caption or nearby text, with verification against figure pixels when available. Preserve an exact source anchor and keep jointly necessary spans together.

For each claim retain the design, cohort or dataset version, metric and denominator, comparison direction, units, point estimate and uncertainty when available, time and exclusion conditions. Keep conflicting reports on their own anchors. Distinguish what the authors found, what they propose, and what the reader infers. Keep subgroup scope, qualification, association and causality faithful. Report genuinely missing fields only after checking the likely source units. Link identical facts once and retain separate conditions when they lead to distinct claims.

Create `/app/work/draft.json` with a `notes` array. Each note has a stable `id`, `statement`, `category`, `state`, and `evidence`. Use one of `research_question`, `data`, `methods`, `findings`, `conclusions`, `limitations`, `other`. States are `reported`, `inferred`, `conflicting`, `not_reported`, and `unreadable`. Each evidence entry has original indexed `anchor` and literal `quote`. Add `conditions` and `tags` as string lists to make notes reusable. A conflict needs two distinct source excerpts. Include `reason` for interpretation, conflict, or gaps and `checked_anchors` for an absence search. Optional `sections_reviewed` items use `id` and `reason` to record an inspected section without useful notes. Do not mark a section inspected without actually examining it.

## Build and verify the notes

```bash
python3 /skills/weekly-skill/scripts/make_notes.py build /app/work/source.json /app/work/draft.json \
  --json /app/work/notes.json --markdown /app/work/notes.md
python3 /skills/weekly-skill/scripts/make_notes.py find /app/work/notes.json --category findings --query METRIC
```

The exporter checks note IDs, source anchors, exact excerpts with Unicode NFC and whitespace tolerance, missing evidence states and duplicate records. It produces a card, section links, source-locatable notes, search tags, and a review list. It retains good records and returns 2 on draft issues. Reopen the actual paper at the anchors and verify what each excerpt supports. Review the section list and cover required unreviewed sections. An exact match establishes where the words came from. Semantic judgment establishes whether they support the claim. Retain verified partial notes while the remaining issues are repaired. If Python is unavailable, verify exact anchors and claims using a source-evidence table and keep the same evidence relationships.

Map the research card, section content, searchable findings, evidence locations, source limitations, and review status into the exact `output_contract` and `case_id` in `/app/output/result.json`. Validate requested names, types and paths against the actual case. Create the requested editable and human-readable artifacts. Render actual editable Office results to PDF/PNG and inspect the preview before delivery. Distinguish input gaps, unresolved contradictions, and extraction failures in the requested uncertainty/status fields.
