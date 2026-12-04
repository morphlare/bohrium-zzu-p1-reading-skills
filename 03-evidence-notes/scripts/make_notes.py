"""Build a searchable, source-checked research card and Markdown notes."""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from check_evidence import MINIMUM_SPANS, index_sources, is_text, normalize, verify_spans
from index_source import ROOT, save_json


CATEGORIES = {
    "research_question": "Research question", "data": "Data and materials", "methods": "Methods",
    "findings": "Findings", "conclusions": "Conclusions", "limitations": "Limitations", "other": "Other",
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def string_list(value):
    return isinstance(value, list) and all(is_text(item) for item in value)


def evidence_item(unit, quote, source_id):
    start = unit["text"].find(quote)
    exact_span = [start, start + len(quote)] if start != -1 and unit["text"].count(quote) == 1 else None
    return {
        "source_id": source_id, "anchor": unit["id"], "native_id": unit["native_id"],
        "locator": unit["locator"], "quote": quote, "char_span": exact_span,
        "match": "exact" if start != -1 else "normalized", "section_id": unit["section_id"],
    }


def collect_note(row, source_id, units, sources, issues):
    identifier = row["id"]
    statement, category, state = row.get("statement"), row.get("category"), row.get("state")
    if not is_text(statement) or not isinstance(category, str) or category not in CATEGORIES:
        issues.append(f"{identifier}: missing statement or invalid category")
        return None
    if not isinstance(state, str) or state not in MINIMUM_SPANS:
        issues.append(f"{identifier}: invalid evidence state")
        return None
    conditions = row.get("conditions", [])
    tags = row.get("tags", [])
    checked = row.get("checked_anchors", [])
    if not all(string_list(value) for value in (conditions, tags, checked)):
        issues.append(f"{identifier}: use arrays of strings for conditions, tags and checked_anchors")
        return None
    unknown = set(checked) - units.keys()
    if unknown:
        issues.append(f"{identifier}: unknown checked anchors {sorted(unknown)}")
        return None
    evidence = row.get("evidence", [])
    if not isinstance(evidence, list):
        issues.append(f"{identifier}: evidence must be an array")
        return None
    evidence = [dict(item, source_id=item.get("source_id", source_id)) if isinstance(item, dict) else item
                for item in evidence]
    previous_error_count = len(issues)
    verified = verify_spans(identifier, evidence, sources, issues)
    if len(verified) < MINIMUM_SPANS[state]:
        issues.append(f"{identifier}: {state} requires {MINIMUM_SPANS[state]} distinct verified evidence spans")
    reason = row.get("reason")
    if state in {"inferred", "not_reported", "unreadable", "conflicting"} and not is_text(reason):
        issues.append(f"{identifier}: add the reasoning, search scope, conflict or access issue")
    if state == "not_reported" and not checked and not verified:
        issues.append(f"{identifier}: mark the source units checked for this gap")
    if len(issues) != previous_error_count:
        return None
    evidence_rows = [
        evidence_item(units[item["anchor"]], item["quote"], source_id) for item in evidence
    ]
    return {
        "id": identifier, "statement": statement, "category": category, "state": state,
        "conditions": conditions, "tags": tags, "evidence": evidence_rows, "reason": reason,
        "checked_anchors": [{"id": item, "locator": units[item]["locator"]} for item in checked],
    }


def build_result(index, draft):
    units = {unit["id"]: unit for unit in index["units"]}
    source_id = index["source_id"]
    issues = []
    sources = index_sources([
        {"source_id": source_id, "anchor": unit["id"], "text": unit["text"]}
        for unit in index["units"]
    ], issues)
    if not isinstance(draft, dict) or not isinstance(draft.get("notes"), list):
        raise ValueError("Draft must be an object with a notes array")
    sections = {
        row["id"]: dict(row, note_ids=[], state="unreviewed") for row in index["sections"]
    }
    reviewed = draft.get("sections_reviewed", [])
    if not isinstance(reviewed, list):
        raise ValueError("sections_reviewed must be an array")
    for review in reviewed:
        if (not isinstance(review, dict) or not is_text(review.get("id"))
                or review["id"] not in sections or not is_text(review.get("reason"))):
            issues.append("A section review needs a known id and a reason")
            continue
        sections[review["id"]].update(state="inspected", review_reason=review["reason"])
    ids = Counter(row["id"] for row in draft["notes"] if isinstance(row, dict) and is_text(row.get("id")))
    for duplicate in (key for key, count in ids.items() if count > 1):
        issues.append(f"Duplicate note ID excluded: {duplicate}")

    notes = []
    seen_claims = {}
    for row in draft["notes"]:
        if not isinstance(row, dict) or not is_text(row.get("id")):
            issues.append("A note must have an id")
            continue
        if ids[row["id"]] > 1:
            continue
        note = collect_note(row, source_id, units, sources, issues)
        if note is None:
            continue
        claim_key = (
            note["state"], note["category"], normalize(note["statement"]),
            tuple(sorted(normalize(condition) for condition in note["conditions"])),
            tuple(sorted((item["anchor"], normalize(item["quote"])) for item in note["evidence"])),
        )
        if note["evidence"] and claim_key in seen_claims:
            issues.append(f"{note['id']}: duplicate of {seen_claims[claim_key]}; link the existing note")
            continue
        seen_claims[claim_key] = note["id"]
        notes.append(note)
        locations = {item["section_id"] for item in note["evidence"]}
        locations.update(units[item["id"]]["section_id"] for item in note["checked_anchors"])
        for identifier in locations:
            while identifier is not None:
                current = sections[identifier]
                if note["id"] not in current["note_ids"]:
                    current["note_ids"].append(note["id"])
                current["state"] = "linked_to_notes"
                identifier = current["parent"]

    if not notes:
        issues.append("No verified note records were supplied")
    return {
        "source": {key: index[key] for key in ("source_id", "file", "sha256", "metadata")},
        "sections": list(sections.values()), "notes": notes,
        "research_card": {category: [note["id"] for note in notes if note["category"] == category]
                          for category in CATEGORIES},
        "counts": dict(Counter(note["state"] for note in notes)),
        "unreviewed_section_ids": [row["id"] for row in sections.values()
                                   if row["state"] == "unreviewed" and row["id"] != ROOT],
        "issues": issues, "index_warnings": index["warnings"],
    }


def stable_links(notes):
    return {item["id"]: f"note-{number:04d}" for number, item in enumerate(notes, 1)}


def render_markdown(result):
    source = result["source"]
    title = source["metadata"].get("title", source["file"])
    notes = {row["id"]: row for row in result["notes"]}
    links = stable_links(result["notes"])

    def references(ids):
        return ", ".join(f"[{identifier}](#{links[identifier]})" for identifier in ids)

    lines = [f"# {title}", "", f"Source ID: `{source['source_id']}` · File: `{source['file']}`", "",
             "## Research card", ""]
    for category, ids in result["research_card"].items():
        if ids:
            lines.append(f"- **{CATEGORIES[category]}** · {references(ids)}")
    lines.extend(["", "## Sections in source order", ""])
    depth = {None: -1}
    for section in result["sections"]:
        identifier = section["id"]
        depth[identifier] = depth[section["parent"]] + 1
        if identifier == ROOT:
            continue
        content = references(section["note_ids"]) or section.get("review_reason") or "No notes linked"
        lines.append("  " * (depth[identifier] - 1) + f"- **{section['title']}** · {content}")
    lines.extend(["", "## Evidence notes", ""])
    for identifier, note in notes.items():
        lines.extend([f'<a id="{links[identifier]}"></a>', "", f"### {identifier}",
                      "", f"{CATEGORIES[note['category']]} · `{note['state']}`", "", note["statement"], ""])
        if note["conditions"]:
            lines.append("- Conditions · " + "; ".join(note["conditions"]))
        if note["tags"]:
            lines.append("- Terms · " + ", ".join(note["tags"]))
        for evidence in note["evidence"]:
            quote = re.sub(r"\s+", " ", evidence["quote"]).strip()
            lines.append(f"- `{evidence['source_id']}:{evidence['locator']['anchor']}` · “{quote}”")
        if note["checked_anchors"]:
            lines.append("- Checked · " + ", ".join(item["locator"]["anchor"] for item in note["checked_anchors"]))
        if note["reason"]:
            lines.append("- Assessment · " + note["reason"])
        lines.append("")
    if result["issues"]:
        lines.extend(["## Review needed", ""] + [f"- {issue}" for issue in result["issues"]] + [""])
    return "\n".join(lines)


def build(args):
    paths = {args.json.resolve(), args.markdown.resolve()}
    if len(paths) != 2 or paths & {args.index.resolve(), args.draft.resolve()}:
        raise ValueError("Output paths must differ from one another and from the inputs")
    result = build_result(load(args.index), load(args.draft))
    save_json(args.json, result)
    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text(render_markdown(result), encoding="utf-8")
    print(f"Exported {len(result['notes'])} verified notes with {len(result['issues'])} review issues")
    return 2 if result["issues"] else 0


def find(args):
    result = load(args.notes)
    terms = [token.casefold() for token in args.query.split()]
    matches = []
    for row in result["notes"]:
        if args.category and row["category"] != args.category:
            continue
        if args.state and row["state"] != args.state:
            continue
        corpus = " ".join([row["statement"], *row["conditions"], *row["tags"]]).casefold()
        if all(term in corpus for term in terms):
            matches.append(row)
    print(json.dumps(matches, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("build")
    export.add_argument("index", type=Path)
    export.add_argument("draft", type=Path)
    export.add_argument("--json", type=Path, required=True)
    export.add_argument("--markdown", type=Path, required=True)
    export.set_defaults(handler=build)
    search = commands.add_parser("find")
    search.add_argument("notes", type=Path)
    search.add_argument("--query", default="")
    search.add_argument("--category", choices=tuple(CATEGORIES))
    search.add_argument("--state", choices=tuple(MINIMUM_SPANS))
    search.set_defaults(handler=find)
    args = parser.parse_args()
    try:
        return args.handler(args)
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f"Notes workflow failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
