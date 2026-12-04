"""Prepare protected translation batches, then audit and export aligned translations."""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from check_alignment import audit_alignment
from index_source import save_json


MATH = re.compile(r"\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|\$\$[\s\S]*?\$\$|(?<![\\$])\$(?!\$)[^\n$]+?(?<!\\)\$")
CITATION = re.compile(r"\[\d+(?:\s*[,;–—-]\s*\d+)*\]")
NUMBER = r"[±+−-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[Ee][+−-]?\d+)?"
QUANTITY = re.compile(
    rf"(?<![A-Za-z0-9_.]){NUMBER}(?:[ \t]*[–—−~～-][ \t]*{NUMBER})?"
    r"(?:[ \t]*(?:%|‰|°[CF]?|[μµnmc]?m|kg|mg|[μµn]g|g|ms|s|min|h|[μµm]?L|Hz|kHz|GHz|K|Pa))?"
    r"(?![A-Za-z0-9_])"
)
TOKEN = re.compile(r"\[\[Q2KEEP_[0-9]+\]\]")
LITERAL_KINDS = {"table_divider", "formula", "code", "reference"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def term_patterns(glossary):
    terms = []
    if not isinstance(glossary, list):
        raise ValueError("Glossary must be a JSON array")
    for position, entry in enumerate(glossary, 1):
        if not isinstance(entry, dict) or any(
            not isinstance(entry.get(key), str) or not entry[key].strip() for key in ("source", "target")
        ):
            raise ValueError(f"Glossary item {position} needs nonempty source and target")
        modes = {"lock", "check"}
        mode = entry.get("mode", "check")
        if mode not in modes:
            raise ValueError(f"Glossary item {position} must have mode check or lock")
        ids = entry.get("ids")
        if ids is not None and (not isinstance(ids, list) or any(not isinstance(i, str) for i in ids)):
            raise ValueError(f"Glossary item {position} ids must be an array of unit IDs")
        source = entry["source"]
        start = r"(?<![A-Za-z0-9_])" if source[0].isascii() and source[0].isalnum() else ""
        end = r"(?![A-Za-z0-9_])" if source[-1].isascii() and source[-1].isalnum() else ""
        pattern = re.compile(start + re.escape(source) + end, 0 if entry.get("case_sensitive", True) else re.I)
        terms.append((entry, pattern))
    return sorted(terms, key=lambda pair: -len(pair[0]["source"]))


def protect(unit, terms, counter, protect_quantities):
    text = unit["text"]
    spans, checks = [], []
    occupied = bytearray(len(text))

    def add_spans(matches, kind, target=None):
        for match in matches:
            start, end = match.span()
            if not any(occupied[start:end]):
                occupied[start:end] = b"\1" * (end - start)
                spans.append((start, end, kind, match[0] if target is None else target))

    add_spans(MATH.finditer(text), "math")
    add_spans(CITATION.finditer(text), "citation")
    for term, pattern in terms:
        if term.get("ids") is not None and unit["id"] not in term["ids"]:
            continue
        matches = list(pattern.finditer(text))
        if term.get("mode", "check") == "lock":
            add_spans(matches, "glossary", term["target"])
        elif matches:
            checks.append({"source": term["source"], "target": term["target"], "count": len(matches)})
    if protect_quantities:
        add_spans(QUANTITY.finditer(text), "quantity")

    pieces, ledger = [], []
    offset = 0
    for start, end, kind, target in sorted(spans):
        counter += 1
        placeholder = f"[[Q2KEEP_{counter:05d}]]"
        pieces.extend([text[offset:start], placeholder])
        ledger.append({
            "token": placeholder, "kind": kind, "source": text[start:end],
            "target": target, "offset": [start, end],
        })
        offset = end
    pieces.append(text[offset:])
    return "".join(pieces), ledger, checks, counter


def prepare(args):
    source = load(args.index)
    units = source["units"]
    glossary = load(args.glossary) if args.glossary else []
    terms = term_patterns(glossary)
    scope = load(args.scope) if args.scope else None
    if scope is not None:
        if not isinstance(scope, list) or any(not isinstance(identifier, str) for identifier in scope):
            raise ValueError("Scope must be a JSON array of existing unit IDs")
        missing = set(scope) - {row["id"] for row in units}
        if missing or len(set(scope)) != len(scope):
            raise ValueError(f"Scope contains duplicate or unknown IDs: {sorted(missing)}")
        included = set(scope)
        units = [row for row in units if row["id"] in included]
    if not units:
        raise ValueError("Scope contains no source units")
    if any(TOKEN.search(row["text"]) for row in units):
        raise ValueError("Source contains reserved Q2KEEP placeholder syntax")
    if args.batch_chars < 500:
        raise ValueError("Batch size must be at least 500 characters")
    batches, translated_rows, counter, pending_length = [], [], 0, 0
    all_rows = []
    sections = {entry["id"]: entry.get("title") for entry in source["sections"]}
    for unit in units:
        row = dict(unit, literal=unit["kind"] in LITERAL_KINDS, locks=[], glossary_checks=[])
        if not row["literal"]:
            masked, locks, checks, counter = protect(unit, terms, counter, not args.no_quantities)
            row.update(locks=locks, glossary_checks=checks)
            if translated_rows and pending_length + len(masked) > args.batch_chars:
                batches.append(translated_rows)
                translated_rows, pending_length = [], 0
            translated_rows.append({
                "id": unit["id"], "kind": unit["kind"], "section": sections.get(unit["section_id"]),
                "masked": masked, "locks": locks, "glossary_checks": checks,
            })
            pending_length += len(masked)
        all_rows.append(row)
    if translated_rows:
        batches.append(translated_rows)

    batch_paths = []
    for index, batch in enumerate(batches):
        prior = batches[index - 1][-1] if index else None
        following = batches[index + 1][0] if index + 1 < len(batches) else None
        name = f"batch-{index + 1:03d}.json"
        save_json(args.work / name, {
            "target_language": args.target, "rows": batch,
            "context_before": prior["masked"][-350:] if prior else None,
            "context_after": following["masked"][:350] if following else None,
        })
        batch_paths.append(name)
    save_json(args.work / "manifest.json", {
        "source_id": source["source_id"], "source_file": source["file"], "source_sha256": source["sha256"],
        "target_language": args.target, "units": all_rows, "batches": batch_paths, "glossary": glossary,
        "protect_quantities": not args.no_quantities, "index_warnings": source["warnings"],
    })
    print(f"Prepared {len(batches)} batches with {len(all_rows)} scoped units and {counter} protected spans")
    return 0


def replies_index(paths):
    replies, duplicates = {}, set()
    for path in paths:
        records = load(path)
        if not isinstance(records, list):
            raise ValueError(f"{path.name} must contain a JSON array")
        for row in records:
            identifier = row.get("id") if isinstance(row, dict) else None
            if not isinstance(identifier, str) or not identifier:
                raise ValueError(f"A reply in {path.name} is missing its id")
            if identifier in replies:
                duplicates.add(identifier)
            replies[identifier] = row
    return replies, duplicates


def restore(unit, reply, protect_quantities):
    candidate = reply.get("target")
    if not isinstance(candidate, str) or not candidate.strip():
        return None, "empty translation", []
    tokens = {row["token"]: row for row in unit["locks"]}
    expected_tokens = Counter(tokens.keys())
    if Counter(TOKEN.findall(candidate)) != expected_tokens:
        return None, "missing, repeated or foreign placeholder", []
    rendered = TOKEN.sub(lambda match: tokens[match[0]]["target"], candidate)
    flags = []
    if protect_quantities and QUANTITY.search(TOKEN.sub(" ", candidate)):
        flags.append("new unprotected numeric literal; compare to the source")
    for check in unit["glossary_checks"]:
        if rendered.count(check["target"]) < check["count"]:
            flags.append(f"review required glossary form {check['target']!r} for {check['source']!r}")
    if unit["kind"] == "table_row":
        divider = r"(?<!\\)\|"
        if len(re.findall(divider, rendered)) != len(re.findall(divider, unit["text"])):
            flags.append("table cell boundary count changed")
    return rendered, None, flags


def markdown_quote(value):
    return "\n".join("> " + line for line in value.split("\n"))


def assemble(args):
    manifest = load(args.manifest)
    replies, duplicates = replies_index(args.reply)
    rows, issues = [], []
    seen_source = {u["id"] for u in manifest["units"] if not u["literal"]}
    for identifier in sorted(replies.keys() - seen_source):
        issues.append({"id": identifier, "issue": "reply ID is not a translatable unit in scope"})
    segments_for_audit, translations_for_audit = [], []
    for unit in manifest["units"]:
        identifier = unit["id"]
        row = {key: unit[key] for key in ("id", "native_id", "kind", "text", "locator", "section_id")}
        row["source_text"] = row.pop("text")
        reply = replies.get(identifier, {})
        if unit["literal"]:
            target, issue, flags = unit["text"], None, []
        elif identifier in duplicates:
            target, issue, flags = None, "duplicate replies", []
        elif not reply:
            target, issue, flags = None, "translation has not been supplied", []
        elif reply.get("status") in {"unreadable", "missing"}:
            target, issue, flags = None, str(reply.get("note") or reply["status"]), []
        else:
            target, issue, flags = restore(unit, reply, manifest["protect_quantities"])
        row.update(target_text=target, state="preserved" if unit["literal"] else "pending" if issue else "review" if flags else "translated")
        if reply.get("note") and isinstance(reply["note"], str):
            row["note"] = reply["note"]
        if issue or flags:
            row["issues"] = ([issue] if issue else []) + flags
            issues.extend({"id": identifier, "issue": detail} for detail in row["issues"])
        if target is not None and not unit["literal"]:
            row["protected_spans"] = [
                {key: item[key] for key in ("kind", "source", "target", "offset")} for item in unit["locks"]
            ]
            spans = Counter((item["source"], item["target"]) for item in unit["locks"])
            segments_for_audit.append({
                "id": identifier, "source": unit["text"],
                "protect": [{"source": src, "target": dst, "count": uses}
                            for (src, dst), uses in spans.items()],
            })
            translations_for_audit.append({"id": identifier, "source": unit["text"], "target": target})
        rows.append(row)
    if segments_for_audit:
        content_audit = audit_alignment({"segments": segments_for_audit, "translations": translations_for_audit})
        issues.extend({"issue": detail} for detail in content_audit["errors"])
    result = {
        "source_id": manifest["source_id"], "source_file": manifest["source_file"],
        "source_sha256": manifest["source_sha256"], "target_language": manifest["target_language"],
        "glossary": manifest["glossary"],
        "alignment": rows, "counts": dict(Counter(row["state"] for row in rows)),
        "validation_status": "review_required" if issues else "checks_passed",
        "issues": issues, "index_warnings": manifest["index_warnings"],
    }
    save_json(args.json, result)
    lines = ["# Bilingual alignment", "", f"Source: {manifest['source_file']}",
             f"Target: {manifest['target_language']}", ""]
    for row in rows:
        lines.extend([
            f"## {row['id']} ({row['kind']})", "", f"Source anchor: {row['locator']['anchor']}", "",
            "**Source**", "", markdown_quote(row["source_text"]), "", "**Translation**", "",
            markdown_quote(row["target_text"] or "[pending: " + "; ".join(row.get("issues", [])) + "]"), "",
        ])
        if row.get("note"):
            lines.extend(["**Translator note**", "", row["note"], ""])
    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text("\n".join(lines), encoding="utf-8")
    print(f"{result['validation_status']}: {result['counts']}")
    return 2 if issues else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    batching = commands.add_parser("prepare")
    batching.add_argument("index", type=Path)
    batching.add_argument("--target", required=True)
    batching.add_argument("--work", type=Path, required=True)
    batching.add_argument("--glossary", type=Path)
    batching.add_argument("--scope", type=Path)
    batching.add_argument("--batch-chars", type=int, default=6000)
    batching.add_argument("--no-quantities", action="store_true")
    batching.set_defaults(handler=prepare)
    export = commands.add_parser("assemble")
    export.add_argument("manifest", type=Path)
    export.add_argument("--reply", nargs="*", type=Path, default=[])
    export.add_argument("--json", type=Path, required=True)
    export.add_argument("--markdown", type=Path, required=True)
    export.set_defaults(handler=assemble)
    args = parser.parse_args()
    try:
        if args.command == "assemble":
            destinations = {args.json.resolve(), args.markdown.resolve()}
            inputs = {args.manifest.resolve(), *(path.resolve() for path in args.reply)}
            if len(destinations) != 2 or destinations & inputs:
                raise ValueError("Output paths must differ from one another and from the inputs")
        return args.handler(args)
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f"Translation workflow failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
