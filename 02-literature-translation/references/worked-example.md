# Local invocation and fields

## Synthetic walkthrough

Save the following text as `demo.md`. This constructed material exercises notation and terminology. It has no connection to a competition case.

```markdown
# Gauge calibration

A drift gauge recorded 2–4 mm [3].

| Device | Condition |
|---|---|
| Drift gauge | Dry air |
```

Save `["L00003"]` as `scope.json` for an excerpt-only request. Save this glossary as `glossary.json`.

```json
[{"source":"drift gauge","target":"漂移计","mode":"lock","case_sensitive":false,"reason":"Same instrument in the whole document"}]
```

From the skill folder run:

```bash
python3 scripts/index_source.py demo.md -o work/source.json
python3 scripts/translate.py prepare work/source.json --target zh-CN --scope scope.json --glossary glossary.json --work work/batches
```

Open `work/batches/batch-001.json`. In this example the term, range, and citation are `[[Q2KEEP_00001]]`, `[[Q2KEEP_00002]]` and `[[Q2KEEP_00003]]`. In real work use the generated IDs and inspect each lock's meaning. For this synthetic excerpt, save the following illustrative reply as `work/reply.json`.

```json
[{"id":"L00003","target":"一台[[Q2KEEP_00001]]记录了[[Q2KEEP_00002]]的读数[[Q2KEEP_00003]]。"}]
```

```bash
python3 scripts/translate.py assemble work/batches/manifest.json --reply work/reply.json --json work/bilingual.json --markdown work/bilingual.md
```

The example emits one translated row, with source lines 3–3, original English, and “一台漂移计记录了2–4 mm的读数[3]。” If you remove the range placeholder and assemble again, the same ordered position is preserved with a pending state and a specific issue. Re-run with a correct reply to complete that row.

## Source and export fields

- An index has `source_id`, `file`, `sha256`, `metadata`, `sections`, `units`, and `warnings`. Metadata describes the supplied source. Use a real digest, filename, source ID, and original title or version when available.
- The root section is `{"id":"@document","title":null,"parent":null}`. A real section has an ID, title, parent section ID, and locator. Unit rows use `id`, `native_id` (original identifier or null), `section_id`, `kind`, exact `text`, and a `locator` containing `anchor`. For PDF units include actual physical page and box when available, plus the original printed label when different. Copied source text and mapped quotes never use invented page numbers.
- The indexer reads Markdown headings, captions, fenced blocks and pipe tables. Text input is split by blank lines. JSON uses recognized structured keys or an explicit records/text mapping. JATS uses source block identifiers and XML paths. Review table spans, inline graphics, MathML without a text form, irregular layout and any text extraction warning against the actual source.
- Reply files contain arrays of ID/target objects. A missing or unreadable source row may use `status: missing` or `status: unreadable` and a descriptive `note`. Use only one current reply for each ID, even across batches.
- The exported alignment includes original and target text, locators, protected-span edits and declaration checks. The glossary and issue rows accompany both the coverage counts and human review. Drafts and exports are local files. The translating Agent applies domain judgment and creates the case-specific final JSON.
