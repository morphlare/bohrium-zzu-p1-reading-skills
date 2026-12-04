---
name: 02-literature-translation
description: Translate assigned scientific passages with a controlled glossary, reversible numeric and citation protection, stable paragraph alignment, and bilingual exports. Use for academic translation where the reader needs to verify terminology and factual details against the source.
---

# Verifiable literature translation

## Establish scope and index the source

In Bohrium, open `/input/case.json` and `/input/task.md` first. Copy the actual `case_id`, target language, required `output_contract`, scope, supplied glossary, and artifact filenames into a work checklist. Open the actual source. A file label can be wrong. Keep scratch files under `/app/work` and final contract outputs under `/app/output`.

Index authoritative Markdown, text, structured JSON, or JATS with Python 3.9+ and the standard library:

```bash
python3 /skills/weekly-skill/scripts/index_source.py SOURCE -o /app/work/source.json
```

Use `--source-id` for a supplied identifier, `--records-key document.paragraphs` and `--text-key content` for another JSON schema. The index carries native IDs, file digest, and exact Markdown/text line intervals, JSON Pointers, or JATS element paths. Review index warnings and make a JSON array of in-scope unit IDs in `/app/work/scope.json`. The index formats and local example are in [references/worked-example.md](references/worked-example.md).

For a PDF, start from its text layer and render affected pages to check reading order, captions, tables, equations and joins. Use the available pinned OCR described by `environment/resources.yaml` only where necessary. For complex reading order or another format, stage `source.json` with the same index structure and carry verified original page/region, section or paragraph IDs in `locator`. Join a paragraph across columns or pages only when it demonstrably continues and preserve both original locations. If the source cannot be transcribed reliably, preserve a real partial result and list the exact unreadable spans.

## Lock terminology and translate

Use case glossary choices first. For specialized terms, capture source spelling, target form, sense, scope, and reason. Use `mode: lock` for an unambiguous literal term, `mode: check` when target agreement or placement requires judgment, `ids` for context-specific choices, and `case_sensitive: false` if variants have the same meaning. Check the title, abstract, body, tables and captions together. Keep ambiguity and translator decisions next to their specific units.

```bash
python3 /skills/weekly-skill/scripts/translate.py prepare /app/work/source.json \
  --target zh-CN --scope /app/work/scope.json --glossary /app/work/glossary.json --work /app/work/translation
```

Use the actual target language and omit optional files only when the index is exactly in scope or there are no glossary entries, respectively. Translate each batch's `rows` in full from its `masked` text. Read `locks` to understand the original characters and the target restoration. Return JSON arrays of `{"id":"existing-id","target":"translated sentence with unchanged placeholders","note":"optional reason"}`. Copy each placeholder exactly once at its semantically correct position, even when the target sentence changes word order. Use before/after context to resolve pronouns, clause flow and definition carryover. Translate the requested headings, paragraphs, captions and table cell text. Keep Markdown table separators, formulas, code and reference entries preserved; if the task asks to translate a literal item, choose an appropriate staging kind and edit only the requested parts. A long unit may be translated in chunks with an overlap for context, then rejoined into a single reply in order. Lower `--batch-chars` for smaller batches. Use `--no-quantities` only when the task requires number formatting or unit changes and verify each resulting conversion explicitly.

Review every row for comparison direction, subjects, anaphora, causality, times, boundaries and uncertainty. Match every number, unit, citation and figure or equation reference to the right clause. Review inflection and terms that share a source spelling but differ in sense. Check the original for scripts, indexes, symbols and table cell order where the text layer lost structure. Preserve incomplete work by replying only for completed rows and incrementally assembling partial artifacts.

## Verify, export, and map the actual result

```bash
python3 /skills/weekly-skill/scripts/translate.py assemble /app/work/translation/manifest.json \
  --reply /app/work/reply-001.json --json /app/work/bilingual.json --markdown /app/work/bilingual.md
```

Pass each current reply file exactly once. The exporter restores literals and glossary locks, preserves source order, checks coverage, foreign/repeated/missing placeholders, unprotected numbers, check-mode glossary forms and table boundaries. It writes both exports even with pending units and returns 2 when an issue is present. Resolve issues against the source. Preserve a translator note and honest partial state for gaps or ambiguity. Use the reported translated, preserved and pending counts as coverage evidence, and inspect protected-span records to verify transformations. Literal checks complement semantic review.

Now map actual aligned rows, anchors, glossary, uncertainty, provenance, and stated checks into the exact original `output_contract` and `case_id` in `/app/output/result.json`. Verify every requested key, type, path and filename against the case. Copy or render the requested editable artifacts from the checked data. For editable Office output, inspect an actual PDF/PNG render and deliver that preview. Leave unrelated scratch files out of `/app/output`. If tooling fails, keep the source inventory/order and compare each reply and protected span manually. Report incomplete units distinctly from untranslated, ambiguous, and unusable sources.
