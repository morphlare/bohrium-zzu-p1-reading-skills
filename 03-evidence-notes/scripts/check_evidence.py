"""Check that notes cite resolvable source anchors and literal excerpts."""

import argparse
import json
import unicodedata
from pathlib import Path


MINIMUM_SPANS = {
    "reported": 1,
    "inferred": 1,
    "conflicting": 2,
    "not_reported": 0,
    "unreadable": 0,
}


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def source_key(row):
    source_id = row.get("source_id")
    anchor = row.get("anchor")
    if is_text(source_id) and is_text(anchor):
        return source_id, anchor
    return None


def index_sources(rows, errors):
    if not isinstance(rows, list):
        errors.append("sources must be an array")
        return {}
    index = {}
    for number, row in enumerate(rows, 1):
        key = source_key(row) if isinstance(row, dict) else None
        if key is None or not is_text(row.get("text")):
            errors.append(f"sources row {number} requires source_id, anchor and text")
        elif key in index:
            errors.append(f"duplicate source anchor {key!r}")
        else:
            index[key] = normalize(row["text"])
    return index


def verify_spans(note_id, evidence, sources, errors):
    if not isinstance(evidence, list):
        errors.append(f"{note_id}: evidence must be an array")
        return set()
    verified = set()
    for row in evidence:
        key = source_key(row) if isinstance(row, dict) else None
        if key is None or not is_text(row.get("quote")):
            errors.append(f"{note_id}: evidence requires source_id, anchor and quote")
            continue
        quote = normalize(row["quote"])
        if key not in sources:
            errors.append(f"{note_id}: unresolved source anchor {key!r}")
        elif quote not in sources[key]:
            errors.append(f"{note_id}: quote does not appear at source anchor {key!r}")
        else:
            verified.add((*key, quote))
    return verified


def audit_notes(ledger):
    if not isinstance(ledger, dict):
        return {"errors": ["notes ledger must be an object"]}
    errors = []
    sources = index_sources(ledger.get("sources"), errors)
    notes = ledger.get("notes")
    if not isinstance(notes, list) or not notes:
        return {"errors": errors + ["notes must be a nonempty array"]}

    ids = set()
    verified_count = 0
    for number, note in enumerate(notes, 1):
        note_id = note.get("id") if isinstance(note, dict) else None
        if not is_text(note_id):
            errors.append(f"notes row {number} requires a nonempty string id")
            continue
        if note_id in ids:
            errors.append(f"duplicate note id {note_id!r}")
            continue
        ids.add(note_id)
        if not is_text(note.get("statement")):
            errors.append(f"{note_id}: missing statement")
        state = note.get("state")
        if not isinstance(state, str) or state not in MINIMUM_SPANS:
            errors.append(f"{note_id}: invalid state {state!r}")
            continue
        verified = verify_spans(note_id, note.get("evidence"), sources, errors)
        needed = MINIMUM_SPANS[state]
        if len(verified) < needed:
            errors.append(f"{note_id}: {state} requires {needed} distinct verified evidence span(s)")
        verified_count += len(verified)
    return {"source_count": len(sources), "note_count": len(ids), "verified_spans": verified_count, "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args()
    try:
        ledger = json.loads(args.ledger.read_text(encoding="utf-8-sig"))
        report = audit_notes(ledger)
    except (OSError, ValueError) as error:
        report = {"errors": [str(error)]}
    print(json.dumps(report, indent=2))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
