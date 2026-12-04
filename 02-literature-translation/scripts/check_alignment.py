"""Check bilingual row alignment and literal source/target span requirements."""

import argparse
import json
from pathlib import Path


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def index_rows(rows, group, errors):
    index = {}
    if not isinstance(rows, list):
        errors.append(f"{group} must be an array")
        return index
    for position, row in enumerate(rows, 1):
        row_id = row.get("id") if isinstance(row, dict) else None
        if not is_text(row_id):
            errors.append(f"{group} row {position} requires a nonempty string id")
        elif row_id in index:
            errors.append(f"{group} contains duplicate id {row_id!r}")
        else:
            index[row_id] = row
    return index


def audit_locks(row_id, locks, source, target, errors):
    if not isinstance(locks, list):
        errors.append(f"{row_id}: protect must be an array")
        return
    for lock in locks:
        if not isinstance(lock, dict):
            errors.append(f"{row_id}: protected span must be an object")
            continue
        source_span = lock.get("source")
        target_span = lock.get("target", source_span)
        count = lock.get("count", 1)
        if not is_text(source_span) or not is_text(target_span) or type(count) is not int or count < 1:
            errors.append(f"{row_id}: span requires source, optional target, and positive integer count")
            continue
        if source.count(source_span) < count:
            errors.append(f"{row_id}: {source_span!r} occurs fewer than {count} times in source")
        if target.count(target_span) < count:
            errors.append(f"{row_id}: {target_span!r} occurs fewer than {count} times in target")


def audit_alignment(ledger):
    errors = []
    if not isinstance(ledger, dict):
        return {"errors": ["alignment ledger must be an object"]}

    source_rows = index_rows(ledger.get("segments"), "segments", errors)
    target_rows = index_rows(ledger.get("translations"), "translations", errors)
    if not source_rows:
        errors.append("segments has no source rows")
    for row_id in target_rows:
        if row_id not in source_rows:
            errors.append(f"{row_id}: unexpected translation")
    expected_order = [row_id for row_id in source_rows if row_id in target_rows]
    actual_order = [row_id for row_id in target_rows if row_id in source_rows]
    if actual_order != expected_order:
        errors.append("translations do not follow the order of segments")

    for row_id, segment in source_rows.items():
        source = segment.get("source")
        row = target_rows.get(row_id)
        if not is_text(source):
            errors.append(f"{row_id}: missing source text")
            continue
        if row is None:
            errors.append(f"{row_id}: missing translation")
            continue
        target = row.get("target")
        if row.get("source") != source:
            errors.append(f"{row_id}: source text was changed in translation row")
        if not is_text(target):
            errors.append(f"{row_id}: missing target text")
            continue
        audit_locks(row_id, segment.get("protect", []), source, target, errors)
    return {"segment_count": len(source_rows), "translation_count": len(target_rows), "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args()
    try:
        ledger = json.loads(args.ledger.read_text(encoding="utf-8-sig"))
        report = audit_alignment(ledger)
    except (OSError, ValueError) as error:
        report = {"errors": [str(error)]}
    print(json.dumps(report, indent=2))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
