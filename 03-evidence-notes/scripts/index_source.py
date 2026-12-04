"""Index a supplied text, Markdown, JSON or JATS paper without a network or model."""

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path


HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
TABLE_DIVIDER = re.compile(r"^[\s|:-]+$")
CAPTION = re.compile(r"^\s*(?:fig(?:ure)?\.?|table|图|表)\s*[0-9]", re.I)
ROOT = "@document"


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Index:
    def __init__(self, source_id, file, raw):
        self.document = {
            "index_version": 1,
            "source_id": source_id,
            "file": file.name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "metadata": {},
            "sections": [{"id": ROOT, "title": None, "parent": None}],
            "units": [],
            "warnings": [],
        }
        self.ids = {ROOT}

    def add(self, text, kind, locator, parent, native_id=None, title=None):
        if not isinstance(text, str) or not text.strip():
            return parent
        anchor = locator["anchor"]
        identifier = str(native_id) if native_id is not None else anchor
        if identifier in self.ids:
            self.document["warnings"].append(f"Duplicate native ID {identifier!r} at {anchor}")
            identifier = anchor
            while identifier in self.ids:
                identifier += "~"
        self.ids.add(identifier)
        self.document["units"].append({
            "id": identifier, "native_id": native_id, "kind": kind,
            "text": text, "locator": locator, "section_id": parent,
        })
        if kind == "heading":
            self.document["sections"].append({
                "id": identifier, "title": title or text, "parent": parent, "locator": locator,
            })
            return identifier
        return parent


def index_lines(text, index, markdown):
    lines = text.split("\n")
    section_stack = [(0, ROOT)]
    block = []
    start = None
    fence = None

    def emit(items, first, kind, title=None):
        locator = {"anchor": f"L{first:05d}", "line_start": first, "line_end": first + len(items) - 1}
        return index.add("\n".join(items), kind, locator, section_stack[-1][1], title=title)

    def flush():
        nonlocal block, start
        if block:
            kind = "code" if fence else "caption" if CAPTION.match(block[0]) else "paragraph"
            emit(block, start, kind)
        block, start = [], None

    table = False
    for number, raw in enumerate(lines, 1):
        line = raw.rstrip("\r")
        marker = FENCE.match(line) if markdown else None
        if fence:
            block.append(line)
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                flush()
                fence = None
            continue
        if marker:
            flush()
            block, start, fence = [line], number, marker[1]
            continue
        next_line = lines[number].strip() if number < len(lines) else ""
        has_pipe = bool(re.search(r"(?<!\\)\|", line))
        upcoming_divider = "|" in next_line and "-" in next_line and TABLE_DIVIDER.fullmatch(next_line)
        table = has_pipe and (table or bool(upcoming_divider) or line.strip().startswith("|"))
        heading = HEADING.match(line) if markdown else None
        if heading:
            flush()
            level = len(heading[1])
            while section_stack[-1][0] >= level:
                section_stack.pop()
            section_stack.append((level, emit([line], number, "heading", heading[2])))
        elif markdown and table:
            flush()
            emit([line], number, "table_divider" if TABLE_DIVIDER.fullmatch(line) else "table_row")
        elif re.fullmatch(r"\s*\$\$.*\$\$\s*", line):
            flush()
            emit([line], number, "formula")
        elif not line.strip():
            flush()
        else:
            if start is None:
                start = number
            block.append(line)
    if fence:
        index.document["warnings"].append(f"Unclosed fenced block at line {start}")
    flush()


def pointer_part(key):
    return str(key).replace("~", "~0").replace("/", "~1")


def index_json(text, index, records_key, text_key):
    payload = json.loads(text)
    metadata = ("title", "authors", "doi", "version", "language")
    if isinstance(payload, dict):
        index.document["metadata"] = {key: payload[key] for key in metadata if key in payload}
        if isinstance(payload.get("title"), str):
            index.add(payload["title"], "heading", {"anchor": "/title", "json_pointer": "/title"}, ROOT)
    native_keys = ("paragraph_id", "id", "pid", "source_anchor", "anchor")
    text_keys = (text_key,) if text_key else ("text", "paragraph_text", "body_text")
    child_keys = {"sections", "paragraphs", "blocks", "children", "body", "abstract", "captions", "tables"}

    def visit(value, path, parent, label=None):
        locator = {"anchor": path or "/", "json_pointer": path}
        if isinstance(value, list):
            for number, item in enumerate(value):
                visit(item, f"{path}/{number}", parent, label)
        elif isinstance(value, str):
            index.add(value, "paragraph", locator, parent)
        elif isinstance(value, dict):
            native = next((value[k] for k in native_keys if type(value.get(k)) in (str, int) and value[k] != ""), None)
            content_key = next((key for key in text_keys if isinstance(value.get(key), str)), None)
            title = value.get("heading", value.get("title"))
            if path and isinstance(title, str) and title.strip() and label in {"sections", "children", "abstract"}:
                heading_key = "heading" if "heading" in value else "title"
                heading_path = f"{path}/{heading_key}"
                parent = index.add(title, "heading", {"anchor": heading_path, "json_pointer": heading_path},
                                   parent, native)
                native = None
            if content_key is not None:
                content_path = f"{path}/{pointer_part(content_key)}"
                kind = value.get("kind", "caption" if label == "captions" else "paragraph")
                index.add(value[content_key], kind if isinstance(kind, str) else "paragraph",
                          {"anchor": content_path, "json_pointer": content_path}, parent, native)
            for key, child in value.items():
                if key in child_keys and key != content_key:
                    visit(child, f"{path}/{pointer_part(key)}", parent, key)

    node, path = payload, ""
    if records_key:
        for key in records_key.split("."):
            if not isinstance(node, dict) or key not in node:
                raise ValueError(f"JSON records key {records_key!r} could not be followed")
            node = node[key]
            path = f"{path}/{pointer_part(key)}"
    visit(node, path, ROOT, records_key.split(".")[-1] if records_key else None)


def local_tag(element):
    return element.tag.rsplit("}", 1)[-1]


def xml_text(element):
    if local_tag(element) == "alternatives":
        math = next((child for child in element if local_tag(child) == "tex-math"), None)
        return "$" + "".join(math.itertext()).strip().strip("$") + "$" if math is not None else ""
    if local_tag(element) == "tex-math":
        return "$" + "".join(element.itertext()).strip().strip("$") + "$"
    return (element.text or "") + "".join(xml_text(child) + (child.tail or "") for child in element)


def index_jats(raw, index):
    root = ET.fromstring(raw)
    articles = [element for element in root.iter() if local_tag(element) == "article"]
    if len(articles) != 1:
        raise ValueError("Pass one JATS article per index")
    article = articles[0]
    if root is not article:
        raise ValueError("Extract the single article element as a separate source before indexing")
    unit_kinds = {
        "article-title": "heading", "title": "heading", "p": "paragraph", "caption": "caption",
        "disp-formula": "formula", "tr": "table_row", "ref": "reference",
    }

    def visit(element, path, parent):
        tag = local_tag(element)
        kind = unit_kinds.get(tag)
        native = element.get("id")
        locator = {"anchor": path, "xml_path": path}
        if kind == "table_row":
            cells = [" ".join(xml_text(child).split()) for child in element if local_tag(child) in {"td", "th"}]
            text = "| " + " | ".join(cell.replace("|", r"\|") for cell in cells) + " |" if cells else ""
            if any(cell.get("rowspan") or cell.get("colspan") for cell in element):
                index.document["warnings"].append(f"Table span requires inspection at {path}")
            index.add(text, kind, locator, parent, native)
            return parent
        if kind:
            text = " ".join(xml_text(element).split())
            if kind == "heading" and tag == "article-title":
                index.document["metadata"]["title"] = text
            if any(local_tag(child) in {"alternatives", "graphic", "inline-graphic"}
                   and not xml_text(child).strip() for child in element.iter()):
                index.document["warnings"].append(f"Non-text source element at {path}")
            return index.add(text, kind, locator, parent, native)
        if tag == "article-id" and element.get("pub-id-type") == "doi":
            index.document["metadata"]["doi"] = xml_text(element).strip()
        counts = Counter()
        for child in element:
            name = local_tag(child)
            counts[name] += 1
            link = visit(child, f"{path}/{name}[{counts[name]}]", parent)
            if name == "title" and link != parent:
                parent = link
        return parent

    visit(article, "/article[1]", ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--source-id", help="Use the source ID from the case when provided")
    parser.add_argument("--format", choices=("markdown", "text", "json", "jats"))
    parser.add_argument("--records-key", help="Dot-separated path to records in JSON")
    parser.add_argument("--text-key", help="Exact text field name in JSON rows")
    args = parser.parse_args()
    if args.source.resolve() == args.output.resolve():
        parser.error("source and output must differ")
    formats = {".md": "markdown", ".markdown": "markdown", ".txt": "text", ".json": "json", ".xml": "jats"}
    source_format = args.format or formats.get(args.source.suffix.lower())
    if source_format is None:
        parser.error("choose a supported source format or index the extracted source manually")
    try:
        raw = args.source.read_bytes()
        index = Index(args.source_id or args.source.stem, args.source, raw)
        if source_format == "jats":
            index_jats(raw, index)
        elif source_format == "json":
            index_json(raw.decode("utf-8-sig"), index, args.records_key, args.text_key)
        else:
            index_lines(raw.decode("utf-8-sig"), index, source_format == "markdown")
        if not index.document["units"]:
            raise ValueError("No text units were indexed. Inspect the material and build a source index manually.")
        save_json(args.output, index.document)
        print(f"Indexed {len(index.document['units'])} source units")
    except (OSError, ValueError, ET.ParseError) as error:
        print(f"Source indexing failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
