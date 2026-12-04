# Local invocation and fields

## Synthetic walkthrough

This constructed paper index is a small demonstration. Save it as `demo.json` and use no competition materials in the example.

```json
{
  "title":"Gauge repeatability",
  "sections":[
    {"title":"Methods","paragraphs":[{"id":"m1","text":"We evaluated one gauge in dry air."}]},
    {"title":"Results","paragraphs":[{"id":"r1","text":"The maximum drift was 0.2 mm in dry air."}]}
  ]
}
```

```bash
python3 scripts/index_source.py demo.json --source-id toy-gauge -o work/source.json
```

In `work/draft.json`, draft one reusable note. The quoted clause is a minimum supporting excerpt, the condition stays next to the number, and the original ID resolves to `/sections/1/paragraphs/0/text`.

```json
{
  "notes":[
    {
      "id":"finding-1","category":"findings","state":"reported",
      "statement":"The maximum reported drift was 0.2 mm in dry air.",
      "conditions":["one gauge","dry air"],"tags":["drift"],
      "evidence":[
        {"anchor":"m1","quote":"one gauge in dry air"},
        {"anchor":"r1","quote":"maximum drift was 0.2 mm in dry air"}
      ]
    }
  ]
}
```

```bash
python3 scripts/make_notes.py build work/source.json work/draft.json --json work/notes.json --markdown work/notes.md
python3 scripts/make_notes.py find work/notes.json --category findings --query drift
```

The Markdown card points to one evidence note with links from the relevant paper sections. Search returns the corresponding JSON record. Changing the quote to “0.3 mm” produces a review issue, and the converter excludes the invalid record until the evidence is repaired.

## Source and evidence fields

- An index has `source_id`, `file`, `sha256`, `metadata`, ordered `sections` and `units`, and `warnings`. Use the real source metadata. Sections use `id`, `title`, and `parent`; the root is `@document` with null parent and title. Units use `id`, `native_id` (original identifier or null), `kind`, exact `text`, `section_id`, and a `locator` with a nonempty `anchor`. Add verified PDF pages and regions when relevant. Record table row/column or panel coordinates with precisely transcribed text when the case requires them.
- The indexer reads Markdown line intervals, JSON Pointers, and JATS section structure. Inspect complex tables, MathML, inline graphics, multilingual punctuation, and extraction errors in the actual source. With another layout, create equivalent units with real locations.
- The draft's evidence `anchor` names a unit's indexed `id`. Each evidence quote should be an exact source substring, with enough context to support its claim. The converter stores an exact character span when the quote occurs once verbatim within its unit. Normalized matches keep the original file locator. Semantic support still needs review.
- For `inferred`, retain supporting source quotes and provide a rationale. For `conflicting`, cite the actual conflicting reports separately. For `not_reported`, record the checked source units and why the searched information is unavailable. For `unreadable`, record the region and obstruction. Report incomplete work as partial in the real case's fields.
- Markdown and JSON share note IDs. Section and card entries reference those IDs. Markdown links jump to the note and the evidence lines carry the source anchor. The search command accepts a category, evidence state and one or more keywords, and reads the exported JSON locally.
