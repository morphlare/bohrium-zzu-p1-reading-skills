"""Index actual study material into source-qualified, auditable text anchors."""

import argparse
import csv
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


TEXT_KEYS = ("text", "plaintext", "plain_text", "paragraph_text", "content", "body_text")
META_KEYS = ("title", "doi", "year", "authors", "version", "license", "publication_year", "sha256", "source_hash")
ROW_KEYS = ("paragraphs", "sections", "documents", "articles", "body", "blocks", "records", "items")


def text(value):
    return value if isinstance(value, str) and value.strip() else None


def first_text(record, keys):
    return next((record[key] for key in keys if text(record.get(key))), None)


def indexed(source_id, locator, value, *, section=None, page=None, generated=False):
    row = {
        "source_id": source_id,
        "paragraph_id": locator,
        "locator": locator,
        "text": value,
        "generated_locator": generated,
    }
    if section:
        row["section"] = section
    if page is not None:
        row["file_page"] = page
    return row


def metadata(data):
    if not isinstance(data, dict):
        return {}
    fields = {key: data[key] for key in META_KEYS if data.get(key) is not None}
    if "year" not in fields and "publication_year" in fields:
        fields["year"] = fields["publication_year"]
    if isinstance(fields.get("authors"), str):
        fields["authors"] = [fields["authors"]]
    if isinstance(fields.get("authors"), dict):
        fields["authors"] = [fields["authors"]]
    if isinstance(fields.get("authors"), list):
        names = []
        for author in fields["authors"]:
            if isinstance(author, str):
                names.append(author)
            elif isinstance(author, dict):
                name = first_text(author, ("name", "literal", "full_name"))
                if not name:
                    name = " ".join(filter(None, (
                        first_text(author, ("given", "given_names", "given-names", "first_name")),
                        first_text(author, ("family", "surname", "last_name")),
                    )))
                if name:
                    names.append(name)
        fields["authors"] = names
    return fields


def manifest_rows(data):
    """Read common collection shapes, keeping only explicit source identities."""
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("sources", "papers", "documents", "articles", "corpus", "records", "materials"):
        value = data.get(key)
        if isinstance(value, list):
            return manifest_rows(value)
        if isinstance(value, dict):
            return [
                {"source_id": source_id, **row}
                for source_id, row in value.items() if isinstance(row, dict)
            ]
    return [data] if first_text(data, ("source_id", "id")) else []


def json_rows(data, fallback=None, section=None):
    if isinstance(data, list):
        for value in data:
            yield from json_rows(value, fallback, section)
        return
    if not isinstance(data, dict):
        return
    source = first_text(data, ("source_id", "paper_id", "document_id")) or fallback
    # Prefer the precise per-paragraph id over section and object identifiers.
    identifier = first_text(data, ("paragraph_id", "paragraphId", "locator", "pid", "id", "xml_id"))
    value = first_text(data, TEXT_KEYS)
    heading = first_text(data, ("section_title", "section", "section_name", "heading")) or section
    if value and identifier and source:
        yield indexed(source, identifier, value, section=heading)
        return
    for key in ROW_KEYS:
        if key in data:
            children = data[key]
            if isinstance(children, dict) and children and all(isinstance(v, str) for v in children.values()):
                if source and key == "paragraphs":
                    for paragraph_id, content in children.items():
                        if text(content):
                            yield indexed(source, paragraph_id, content, section=heading)
                    continue
            if isinstance(children, dict) and not any(
                field in children for field in (*TEXT_KEYS, *ROW_KEYS)
            ):
                children = list(children.values())
            yield from json_rows(children, source, heading)


def xml_rows(payload, source):
    root = ET.fromstring(payload)
    parent = {child: element for element in root.iter() for child in element}
    localname = lambda el: el.tag.rsplit("}", 1)[-1]
    fields = {}
    article_meta = next((item for item in root.iter() if localname(item) == "article-meta"), None)
    if article_meta is not None:
        for element in article_meta.iter():
            tag = localname(element)
            value = "".join(element.itertext()).strip()
            if tag == "article-title" and value:
                fields.setdefault("title", value)
            elif tag == "article-id" and element.get("pub-id-type") == "doi" and value:
                fields.setdefault("doi", value)
        authors = []
        for element in article_meta.iter():
            if localname(element) != "contrib" or element.get("contrib-type") not in (None, "author"):
                continue
            parts = {localname(item): "".join(item.itertext()).strip() for item in element.iter()}
            name = " ".join(filter(None, (parts.get("given-names"), parts.get("surname"))))
            if name:
                authors.append(name)
        if authors:
            fields["authors"] = authors
    rows = []
    for element in root.iter():
        if localname(element) != "p":
            continue
        value = "".join(element.itertext()).strip()
        if not value:
            continue
        locator = element.get("id") or element.get("{http://www.w3.org/XML/1998/namespace}id")
        section = None
        ancestor = parent.get(element)
        while ancestor is not None:
            if localname(ancestor) == "sec":
                title = next((child for child in ancestor if localname(child) == "title"), None)
                section = "".join(title.itertext()).strip() if title is not None else None
                break
            ancestor = parent.get(ancestor)
        rows.append(indexed(source, locator or f"xml:p{len(rows) + 1}", value,
                            section=section, generated=not locator))
    return fields, rows


def line_rows(value, source, *, page=None):
    parts = []
    start = 1
    heading = None
    lines = value.splitlines()
    for number, line in enumerate([*lines, ""], 1):
        if not line.strip():
            if parts:
                prefix = "lines" if page is None else f"pdf:p{page}"
                yield indexed(source, f"{prefix}:L{start}-L{number - 1}", "\n".join(parts),
                              section=heading, page=page, generated=True)
                parts = []
            continue
        heading_match = re.match(r"^#{1,6}\s+(.+)", line)
        if heading_match and not parts:
            heading = heading_match.group(1).strip()
        if not parts:
            start = number
        parts.append(line)


def pdf_rows(path, source):
    executable = shutil.which("pdftotext")
    if not executable:
        raise ValueError("pdftotext unavailable; obtain reliable page text before indexing")
    process = subprocess.run(
        [executable, "-layout", "-enc", "UTF-8", str(path), "-"],
        capture_output=True, timeout=120,
    )
    if process.returncode:
        raise ValueError(f"pdftotext returned {process.returncode}")
    pages = process.stdout.decode("utf-8").split("\f")
    return [
        row
        for page, content in enumerate(pages, 1)
        for row in line_rows(content, source, page=page)
    ]


def read_source(path, source):
    payload = path.read_bytes()
    extension = path.suffix.lower()
    fields = {}
    if extension == ".pdf":
        rows = pdf_rows(path, source)
    elif extension in {".xml", ".jats", ".nxml"}:
        fields, rows = xml_rows(payload, source)
    else:
        value = payload.decode("utf-8-sig")
        if extension == ".json":
            data = json.loads(value)
            fields = metadata(data)
            rows = list(json_rows(data, source))
        elif extension in {".csv", ".tsv"}:
            dialect = "excel-tab" if extension == ".tsv" else "excel"
            rows = [
                {**indexed(source, f"table:row{number}", " | ".join(
                    f"{key}={value}" for key, value in row.items() if key is not None and value is not None
                ), generated=True), "table_row": number}
                for number, row in enumerate(csv.DictReader(io.StringIO(value), dialect=dialect), 2)
            ]
        else:
            rows = list(line_rows(value, source))
    return fields, rows, hashlib.sha256(payload).hexdigest()


def parse_pairs(values):
    for value in values:
        source, marker, filename = value.partition("=")
        if not marker or not source.strip() or not filename.strip():
            raise ValueError("--source requires SOURCE_ID=FILE")
        yield source, Path(filename)


def normalized_doi(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", str(value).strip(), flags=re.IGNORECASE).casefold()


def build_index(source_paths, manifest=None, aggregate=None):
    sources = {}
    if manifest is not None:
        rows = manifest_rows(json.loads(manifest.read_text(encoding="utf-8-sig")))
        for row in rows:
            source = first_text(row, ("source_id", "paper_id", "document_id", "id"))
            if not source:
                continue
            if source in sources:
                raise ValueError(f"manifest has duplicate source ID {source!r}")
            sources[source] = {"source_id": source, **metadata(row), "files": []}
    registered = {}
    issues = []

    def add(row, path):
        key = (row["source_id"], row["paragraph_id"])
        if key in registered:
            if registered[key]["text"] != row["text"]:
                issues.append({"source_id": key[0], "paragraph_id": key[1], "path": str(path),
                               "kind": "same_locator_different_text"})
            return
        registered[key] = {**row, "path": str(path)}

    for source, path in source_paths:
        record = sources.setdefault(source, {"source_id": source, "files": []})
        try:
            fields, rows, sha256 = read_source(path, source)
            if any(row["source_id"] != source for row in rows):
                raise ValueError("document has another source_id; use its true ID or --aggregate")
            for key, value in fields.items():
                if key in record and record[key] != value:
                    if key == "doi" and normalized_doi(record[key]) == normalized_doi(value):
                        continue
                    issues.append({"source_id": source, "path": str(path),
                                   "kind": "metadata_disagreement", "field": key})
                    if key == "doi":
                        raise ValueError("document DOI differs from manifest source")
            record.update({key: value for key, value in fields.items() if key not in record})
            record["files"].append({"path": str(path), "sha256": sha256})
            if not rows:
                issues.append({"source_id": source, "path": str(path), "kind": "no_text_anchors"})
            for row in rows:
                add(row, path)
        except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired) as error:
            issues.append({"source_id": source, "path": str(path), "kind": "read_error", "message": str(error)})
    if aggregate is not None:
        try:
            data = json.loads(aggregate.read_text(encoding="utf-8-sig"))
            aggregate_hash = hashlib.sha256(aggregate.read_bytes()).hexdigest()
            used = set()
            for row in json_rows(data):
                source = row["source_id"]
                if source not in sources:
                    issues.append({"source_id": source, "path": str(aggregate), "kind": "unknown_aggregate_source"})
                    continue
                if source not in used:
                    sources[source]["files"].append({"path": str(aggregate), "sha256": aggregate_hash,
                                                      "role": "aggregate"})
                    used.add(source)
                add(row, aggregate)
            if not used:
                issues.append({"path": str(aggregate), "kind": "no_explicit_source_anchors"})
        except (OSError, ValueError) as error:
            issues.append({"path": str(aggregate), "kind": "read_error", "message": str(error)})
    return {"sources": list(sources.values()), "paragraphs": list(registered.values()), "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="append", default=[], help="one independent SOURCE_ID=FILE")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--aggregate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if not (args.source or args.aggregate):
            raise ValueError("provide --source SOURCE_ID=FILE or an explicit-source --aggregate")
        result = build_index(list(parse_pairs(args.source)), args.manifest, args.aggregate)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        counts = {row["source_id"]: 0 for row in result["sources"]}
        for row in result["paragraphs"]:
            counts[row["source_id"]] += 1
        print(json.dumps({"anchors_by_source": counts, "issues": len(result["issues"])}, ensure_ascii=False))
        return 0 if result["paragraphs"] else 2
    except (OSError, ValueError, ET.ParseError) as error:
        print(f"index_sources: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
