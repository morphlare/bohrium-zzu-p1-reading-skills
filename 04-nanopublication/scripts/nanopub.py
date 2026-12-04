"""Check assertion evidence and optionally serialize it as nanopublication TriG."""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path


SUPPORT_LEVELS = {"direct", "inferred", "conflicting", "insufficient"}
EVIDENCE_ROLES = {"direct", "premise", "context", "counterevidence"}
POLARITIES = {"affirmed", "negated", "no_detected_effect", "unclear"}
PREDICATES = {
    "uses_method", "measures", "reports_value", "estimates", "greater_than", "lower_than",
    "differs_from", "reports_no_detected_effect", "associated_with", "has_limitation",
    "supports", "contradicts",
}
CONFIDENCE = {
    "direct": "directly_supported",
    "inferred": "inference_with_stated_premises",
    "conflicting": "conflicting_evidence",
    "insufficient": "insufficient_evidence",
}


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def object_at(value, location):
    if not isinstance(value, dict):
        raise ValueError(f"{location} must be an object")
    return value


def array_at(value, location):
    if not isinstance(value, list):
        raise ValueError(f"{location} must be an array")
    return value


def text_at(value, location):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{location} must be a nonempty string")
    return value


def read_sources(rows):
    sources = {}
    for offset, value in enumerate(rows):
        location = f"sources[{offset}]"
        source = object_at(value, location)
        source_id = text_at(source.get("source_id"), f"{location}.source_id")
        if source_id in sources:
            raise ValueError(f"duplicate source_id {source_id!r}")
        for key in ("title", "doi", "version", "license"):
            if source.get(key) is not None:
                text_at(source[key], f"{location}.{key}")
        if source.get("year") is not None and not (
            isinstance(source["year"], str) and source["year"].strip()
            or type(source["year"]) is int
        ):
            raise ValueError(f"{location}.year must be an integer, string, or null")
        for author in array_at(source.get("authors") or [], f"{location}.authors"):
            text_at(author, f"{location}.authors[]")
        sources[source_id] = source
    return sources


def read_anchors(rows, sources):
    anchors = {}
    for offset, value in enumerate(rows):
        location = f"anchors[{offset}]"
        row = object_at(value, location)
        source = text_at(row.get("source_id"), f"{location}.source_id")
        locator = text_at(row.get("locator") or row.get("paragraph_id"), f"{location}.locator")
        text_at(row.get("text"), f"{location}.text")
        if source not in sources:
            raise ValueError(f"{location}.source_id {source!r} is undeclared")
        key = (source, locator)
        if key in anchors:
            raise ValueError(f"duplicate anchor {key!r}")
        anchors[key] = row
    return anchors


def literal_matches(quote, text):
    """Avoid accepting a truncated numeric token, such as 2 ms inside 12 ms."""
    before = r"(?<![\d.+\-−])" if quote[0].isdigit() else ""
    after = r"(?![\d.])" if quote[-1].isdigit() else ""
    return list(re.finditer(before + re.escape(quote) + after, text))


def bind_evidence(evidence, anchors, location):
    source = text_at(evidence.get("source_id"), f"{location}.source_id")
    quote = text_at(evidence.get("quote"), f"{location}.quote")
    locator = evidence.get("locator")
    requested_start = evidence.get("start")
    if requested_start is not None and (type(requested_start) is not int or requested_start < 0):
        raise ValueError(f"{location}.start must be a nonnegative integer")
    if locator is not None:
        text_at(locator, f"{location}.locator")
        key = (source, locator)
        if key not in anchors:
            raise ValueError(f"{location}: unknown source/locator {key!r}")
        candidates = [(key, anchors[key])]
    else:
        candidates = [(key, row) for key, row in anchors.items() if key[0] == source]

    matches = [
        (key, anchor, match)
        for key, anchor in candidates
        for match in literal_matches(quote, anchor["text"])
        if requested_start is None or requested_start == match.start()
    ]
    if not matches:
        raise ValueError(f"{location}: quote is not an exact substring of the specified source/locator")
    if len(matches) > 1:
        raise ValueError(f"{location}: quote occurs {len(matches)} times; give the precise locator/start or a longer quote")
    (_, locator), anchor, match = matches[0]
    bound = {
        **evidence,
        "locator": locator,
        "start": match.start(),
        "end": match.end(),
        "offset_unit": "unicode_code_point_in_anchor",
    }
    for key in ("path", "section", "file_page", "table_row", "generated_locator"):
        if key in anchor:
            bound[key] = anchor[key]
    return bound


def check_assertion_spans(row, bound, location):
    allowed = {"subject", "predicate", "object", "condition", "value"}
    for offset, value in enumerate(row.get("support_spans", [])):
        field = f"{location}.support_spans[{offset}]"
        span = object_at(value, field)
        role = span.get("field")
        if role not in allowed:
            raise ValueError(f"{field}.field must be one of {sorted(allowed)}")
        index = span.get("evidence_index")
        if type(index) is not int or not 0 <= index < len(bound):
            raise ValueError(f"{field}.evidence_index is invalid")
        raw = text_at(span.get("text"), f"{field}.text")
        evidence = bound[index]
        if not literal_matches(raw, evidence["quote"]):
            raise ValueError(f"{field}: protected {role} span is absent from its bound quote")
        if row["support"] == "direct" and role in ("condition", "value"):
            if evidence["role"] not in {"direct", "context"}:
                raise ValueError(f"{field}: direct claim scope/value needs direct evidence or its table/section context")


def check_assertion(value, location, anchors):
    row = object_at(value, location)
    for field in ("id", "claim", "subject", "relation", "object", "modality", "support_reason"):
        text_at(row.get(field), f"{location}.{field}")
    if row.get("polarity") not in POLARITIES:
        raise ValueError(f"{location}.polarity must be one of {sorted(POLARITIES)}")
    support = row.get("support")
    if support not in SUPPORT_LEVELS:
        raise ValueError(f"{location}.support must be one of {sorted(SUPPORT_LEVELS)}")
    for condition in array_at(row.get("conditions"), f"{location}.conditions"):
        text_at(condition, f"{location}.conditions[]")
    predicate = row.get("predicate_id")
    if predicate is not None:
        if not isinstance(predicate, str) or not (
            predicate in PREDICATES or re.fullmatch(r"case_defined:[a-z][a-z0-9_]*", predicate)
        ):
            raise ValueError(f"{location}.predicate_id must use the controlled vocabulary or case_defined:name")
        if predicate == "reports_no_detected_effect" and row["polarity"] != "no_detected_effect":
            raise ValueError(f"{location}: null-finding predicate needs no_detected_effect polarity")
    if support == "direct" and row["polarity"] == "unclear":
        raise ValueError(f"{location}: unknown polarity needs a narrower assertion or an unresolved status")

    seen = set()
    roles = set()
    bound = []
    for offset, value in enumerate(array_at(row.get("evidence"), f"{location}.evidence")):
        evidence_location = f"{location}.evidence[{offset}]"
        evidence = object_at(value, evidence_location)
        role = evidence.get("role")
        if role not in EVIDENCE_ROLES:
            raise ValueError(f"{evidence_location}.role must be one of {sorted(EVIDENCE_ROLES)}")
        evidence = bind_evidence(evidence, anchors, evidence_location)
        identity = (evidence["source_id"], evidence["locator"], evidence["start"], evidence["end"], role)
        if identity in seen:
            raise ValueError(f"{evidence_location}: repeated evidence at {evidence['locator']!r}")
        seen.add(identity)
        roles.add(role)
        bound.append(evidence)

    if support == "direct" and "direct" not in roles:
        raise ValueError(f"{location}: direct support needs at least one direct anchor")
    if support == "inferred" and not (roles & {"premise", "direct"}):
        raise ValueError(f"{location}: inferred support needs an anchored premise")
    if support == "conflicting" and not ("counterevidence" in roles and roles & {"direct", "premise"}):
        raise ValueError(f"{location}: conflicting support needs opposing source evidence")
    array_at(row.get("support_spans", []), f"{location}.support_spans")
    check_assertion_spans(row, bound, location)
    return {
        **row,
        "evidence": bound,
        "confidence": {"category": CONFIDENCE[support], "basis": row["support_reason"]},
    }


def validate(draft, anchor_rows):
    object_at(draft, "draft")
    text_at(draft.get("case_id"), "case_id")
    if isinstance(anchor_rows, dict):
        sources = read_sources(array_at(anchor_rows.get("sources"), "indexed sources"))
        if any(source_id not in sources for source_id in read_sources(draft.get("sources", []))):
            raise ValueError("draft declares a source absent from the original-material index")
        anchor_rows = anchor_rows.get("paragraphs")
    else:
        sources = read_sources(array_at(draft.get("sources"), "sources"))
    anchors = read_anchors(array_at(anchor_rows, "anchors"), sources)
    assertions = []
    seen = set()
    propositions = {}
    evidence_count = 0
    for offset, row in enumerate(array_at(draft.get("assertions"), "assertions")):
        location = f"assertions[{offset}]"
        row = check_assertion(row, location, anchors)
        if row["id"] in seen:
            raise ValueError(f"{location}: duplicate assertion id {row['id']!r}")
        seen.add(row["id"])
        normalize = lambda value: " ".join(unicodedata.normalize("NFKC", value).split()).casefold()
        provenance_scope = sorted({evidence["source_id"] for evidence in row["evidence"]})
        protected_values = [normalize(span["text"]) for span in row.get("support_spans", []) if span["field"] == "value"]
        semantic_key = digest(
            [normalize(row[key]) for key in ("subject", "object", "polarity", "modality")],
            normalize(row.get("predicate_id", row["relation"])),
            sorted(set(map(normalize, row["conditions"]))),
            sorted(set(protected_values)),
            provenance_scope,
        )
        if semantic_key in propositions:
            raise ValueError(f"{location}: duplicates scoped proposition {propositions[semantic_key]!r}; merge its evidence")
        propositions[semantic_key] = row["id"]
        row["stable_id"] = "np:" + digest(draft["case_id"], semantic_key)
        assertions.append(row)
        evidence_count += len(row["evidence"])
    return sources, assertions, evidence_count


def digest(*parts):
    canonical = json.dumps(parts, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def literal(value):
    return json.dumps(str(value), ensure_ascii=False)


def triple(subject, predicate, term):
    return f"  {subject} {predicate} {term} ."


def graph(name, statements):
    return "\n".join([f"{name} {{", *statements, "}"])


def source_triples(uri, source):
    facts = [
        triple(uri, "rdf:type", "prov:Entity"),
        triple(uri, "bn:sourceId", literal(source["source_id"])),
    ]
    for field, predicate in (
        ("title", "dct:title"),
        ("doi", "dct:identifier"),
        ("version", "bn:sourceVersion"),
        ("year", "dct:issued"),
        ("license", "bn:sourceLicense"),
    ):
        if source.get(field) is not None:
            facts.append(triple(uri, predicate, literal(source[field])))
    facts.extend(triple(uri, "dct:creator", literal(author)) for author in (source.get("authors") or []))
    return facts


def serialize_assertion(case_id, row, sources):
    # Reify each scoped statement so its qualifiers and polarity travel with it.
    base = f"urn:bohrium:nanopub:{digest(case_id, row.get('stable_id', row['id']))}"
    np, head, assertion, provenance, pubinfo, statement = (
        f"<{base}{suffix}>"
        for suffix in ("", ":head", ":assertion", ":provenance", ":pubinfo", ":statement")
    )
    head_facts = [
        triple(np, "rdf:type", "np:Nanopublication"),
        triple(np, "np:hasAssertion", assertion),
        triple(np, "np:hasProvenance", provenance),
        triple(np, "np:hasPublicationInfo", pubinfo),
    ]
    assertion_facts = [
        triple(statement, "rdf:type", "bn:ScopedAssertion"),
        triple(statement, "rdf:type", "rdf:Statement"),
        triple(statement, "rdf:subject", f"<{base}:subject>"),
        triple(statement, "rdf:predicate", f"<urn:bohrium:predicate:{digest(row.get('predicate_id', row['relation']))}>"),
        triple(statement, "rdf:object", literal(row["object"])),
    ]
    for field, predicate in (
        ("id", "dct:identifier"),
        ("claim", "rdf:value"),
        ("subject", "bn:subjectLabel"),
        ("relation", "bn:relationLabel"),
        ("object", "bn:objectLabel"),
        ("polarity", "bn:polarity"),
        ("modality", "bn:modality"),
    ):
        assertion_facts.append(triple(statement, predicate, literal(row[field])))
    for condition in row["conditions"]:
        assertion_facts.append(triple(statement, "bn:condition", literal(condition)))
    if row.get("predicate_id"):
        assertion_facts.append(triple(statement, "bn:predicateId", literal(row["predicate_id"])))
    for span in row.get("support_spans", []):
        if span["field"] == "value":
            assertion_facts.append(triple(statement, "bn:reportedValue", literal(span["text"])))

    provenance_facts = [
        triple(assertion, "bn:support", literal(row["support"])),
        triple(assertion, "bn:supportReason", literal(row["support_reason"])),
        triple(assertion, "bn:confidenceCategory", literal(CONFIDENCE[row["support"]])),
    ]
    used_sources = set()
    for index, evidence in enumerate(row["evidence"], start=1):
        evidence_node = f"<{base}:evidence:{index}>"
        source_id = evidence["source_id"]
        source_uri = f"<urn:bohrium:source:{digest(case_id, source_id)}>"
        if source_id not in used_sources:
            provenance_facts.append(triple(assertion, "prov:wasDerivedFrom", source_uri))
            provenance_facts.extend(source_triples(source_uri, sources[source_id]))
            used_sources.add(source_id)
        provenance_facts.extend([
            triple(assertion, "bn:evidence", evidence_node),
            triple(evidence_node, "prov:wasDerivedFrom", source_uri),
            triple(evidence_node, "bn:locator", literal(evidence["locator"])),
            triple(evidence_node, "rdf:value", literal(evidence["quote"])),
            triple(evidence_node, "bn:evidenceRole", literal(evidence["role"])),
        ])
        for key, predicate in (("start", "bn:anchorStart"), ("end", "bn:anchorEnd")):
            if key in evidence:
                provenance_facts.append(triple(evidence_node, predicate, str(evidence[key])))
    publication_facts = [
        triple(np, "bn:caseId", literal(case_id)),
        triple(np, "dct:identifier", literal(row["id"])),
    ]
    if row.get("stable_id"):
        publication_facts.append(triple(np, "bn:stableId", literal(row["stable_id"])))
    return "\n\n".join([
        graph(head, head_facts),
        graph(assertion, assertion_facts),
        graph(provenance, provenance_facts),
        graph(pubinfo, publication_facts),
    ])


def to_trig(case_id, assertions, sources):
    prefixes = "\n".join([
        "@prefix np: <http://www.nanopub.org/nschema#> .",
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix prov: <http://www.w3.org/ns/prov#> .",
        "@prefix dct: <http://purl.org/dc/terms/> .",
        "@prefix bn: <urn:bohrium:nanopub:terms:> .",
    ])
    publications = [serialize_assertion(case_id, row, sources) for row in assertions]
    return "\n\n".join([prefixes, *publications]) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--anchors", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--export-json", type=Path)
    parser.add_argument("--trig", type=Path)
    parser.add_argument("--include-inferred", action="store_true")
    args = parser.parse_args()

    try:
        draft = load_json(args.draft)
        source_index = load_json(args.anchors)
        sources, assertions, evidence_count = validate(draft, source_index)
        source_issues = source_index.get("issues", []) if isinstance(source_index, dict) else []
        export_levels = {"direct", "inferred"} if args.include_inferred else {"direct"}
        selected = [row for row in assertions if row["support"] in export_levels]
        if args.trig is not None:
            args.trig.parent.mkdir(parents=True, exist_ok=True)
            args.trig.write_text(to_trig(draft["case_id"], selected, sources), encoding="utf-8")
        unresolved = [{"id": row["id"], "status": row["support"], "reason": row["support_reason"]}
                      for row in assertions if row["support"] in {"conflicting", "insufficient"}]
        if args.export_json is not None:
            write_json(args.export_json, {
                "case_id": draft["case_id"],
                "status": "partial" if source_issues or unresolved or not selected else "success",
                "sources": list(sources.values()),
                "assertions": assertions,
                "uncertainty": [*source_issues, *unresolved],
            })
        write_json(args.report, {
            "case_id": draft["case_id"],
            "valid": True,
            "assertion_count": len(assertions),
            "exact_quote_count": evidence_count,
            "source_issues": source_issues,
            "support_counts": {level: sum(row["support"] == level for row in assertions)
                               for level in sorted(SUPPORT_LEVELS)},
            "exported_ids": [row["id"] for row in selected] if args.trig is not None else [],
            "not_exported_ids": [row["id"] for row in assertions if row["support"] not in export_levels],
        })
        return 0
    except (OSError, ValueError, TypeError) as error:
        print(f"nanopub: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
