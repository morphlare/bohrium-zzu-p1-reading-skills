"""Validate source-anchored graph records and run reproducible graph queries."""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def dictionary(value, location):
    if not isinstance(value, dict):
        raise ValueError(f"{location} must be an object")
    return value


def array(value, location):
    if not isinstance(value, list):
        raise ValueError(f"{location} must be an array")
    return value


def string(value, location):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{location} must be a nonempty string")
    return value


def index(rows, id_key, location):
    by_id = {}
    for i, item in enumerate(array(rows, location)):
        row = dictionary(item, f"{location}[{i}]")
        key = string(row.get(id_key), f"{location}[{i}].{id_key}")
        if key in by_id:
            raise ValueError(f"{location}: duplicate identifier {key!r}")
        by_id[key] = row
    return by_id


def paragraph_index(rows, sources):
    paragraphs = {}
    for i, item in enumerate(array(rows, "paragraphs")):
        location = f"paragraphs[{i}]"
        row = dictionary(item, location)
        source = string(row.get("source_id"), f"{location}.source_id")
        paragraph = string(row.get("paragraph_id"), f"{location}.paragraph_id")
        string(row.get("text"), f"{location}.text")
        if source not in sources:
            raise ValueError(f"{location}: unknown source {source!r}")
        key = (source, paragraph)
        if key in paragraphs:
            raise ValueError(f"{location}: duplicate source and paragraph pair {key!r}")
        paragraphs[key] = row
    return paragraphs


def check_evidence(row, paragraphs, location):
    evidence = array(row.get("evidence"), f"{location}.evidence")
    if not evidence:
        raise ValueError(f"{location}: missing evidence")
    seen = set()
    bound = []
    for i, item in enumerate(evidence):
        name = f"{location}.evidence[{i}]"
        anchor = dictionary(item, name)
        source = string(anchor.get("source_id"), f"{name}.source_id")
        paragraph = string(anchor.get("paragraph_id"), f"{name}.paragraph_id")
        quote = string(anchor.get("quote"), f"{name}.quote")
        key = (source, paragraph)
        if key not in paragraphs:
            raise ValueError(f"{name}: unknown source/paragraph pair {key!r}")
        original = paragraphs[key]
        before = r"(?<![\d.+\-−])" if quote[0].isdigit() else ""
        after = r"(?![\d.])" if quote[-1].isdigit() else ""
        matches = list(re.finditer(before + re.escape(quote) + after, original["text"]))
        if "start" in anchor:
            position = anchor["start"]
            if type(position) is not int or position < 0:
                raise ValueError(f"{name}.start must be a nonnegative integer")
            matches = [match for match in matches if match.start() == position]
        if not matches:
            raise ValueError(f"{name}: quote does not match the source paragraph {key!r}")
        if len(matches) > 1:
            raise ValueError(f"{name}: quote occurs more than once in {key!r}; use a longer quote or exact start")
        match, = matches
        register = (source, paragraph, match.start(), match.end())
        if register in seen:
            raise ValueError(f"{name}: duplicate evidence")
        seen.add(register)
        evidence = {
            **anchor,
            "start": match.start(),
            "end": match.end(),
            "offset_unit": "unicode_code_point_in_paragraph",
        }
        for field in ("path", "section", "file_page", "generated_locator"):
            if field in original:
                evidence[field] = original[field]
        bound.append(evidence)
    row["evidence"] = bound


def anchor_sources(row):
    return {anchor["source_id"] for anchor in row["evidence"]}


def validate_scope(row, location):
    scope = row.get("scope")
    if scope is None:
        return
    dictionary(scope, f"{location}.scope")
    if scope.get("kind") not in {"concept", "instance"}:
        raise ValueError(f"{location}.scope.kind must be concept or instance")
    if scope["kind"] == "instance":
        source = string(scope.get("source_id"), f"{location}.scope.source_id")
        if anchor_sources(row) != {source}:
            raise ValueError(f"{location}: an instance must use evidence from its own paper")


def check_relationship(row, nodes, rules, location):
    rule = dictionary(rules.get(row["predicate"], {}), f"rule for {row['predicate']!r}")
    sources = anchor_sources(row)
    source = row.get("context_source_id")
    if source is not None:
        source = string(source, f"{location}.context_source_id")
        if sources != {source}:
            raise ValueError(f"{location}: paper-specific edge mixes evidence from different studies")
    for role in ("subject", "object"):
        node = nodes[row[role]]
        permitted = rule.get(f"{role}_types")
        if permitted is not None and node["type"] not in array(permitted, f"{location}.{role}_types"):
            raise ValueError(f"{location}: {row['predicate']} does not permit a {node['type']} as {role}")
        scope = node.get("scope") or {}
        if scope.get("kind") == "instance" and scope["source_id"] not in sources:
            raise ValueError(f"{location}: edge evidence does not support its paper-specific {role}")
    if rule.get("single_source") and len(sources) != 1:
        raise ValueError(f"{location}: configured predicate requires one study's evidence")
    role = row.get("evidence_strength")
    if role is not None and role not in {"direct", "attributed", "hypothesis", "conflicting"}:
        raise ValueError(f"{location}.evidence_strength is invalid")
    if rule.get("direct_only") and role != "direct":
        raise ValueError(f"{location}: configured predicate requires direct evidence")
    for i, value in enumerate(array(row.get("value_spans", []), f"{location}.value_spans")):
        item = dictionary(value, f"{location}.value_spans[{i}]")
        raw = string(item.get("text"), f"{location}.value_spans[{i}].text")
        offset = item.get("evidence_index")
        if type(offset) is not int or not 0 <= offset < len(row["evidence"]):
            raise ValueError(f"{location}.value_spans[{i}].evidence_index is invalid")
        before = r"(?<![\d.+\-−])" if raw[0].isdigit() else ""
        after = r"(?![\d.])" if raw[-1].isdigit() else ""
        if not re.search(before + re.escape(raw) + after, row["evidence"][offset]["quote"]):
            raise ValueError(f"{location}: numeric or qualified value {raw!r} is absent from its quoted evidence")


def validate_graph(graph, paragraph_rows, rules=None):
    dictionary(graph, "graph")
    string(graph.get("case_id"), "case_id")
    if isinstance(paragraph_rows, dict):
        sources = index(paragraph_rows.get("sources"), "source_id", "indexed sources")
        declared = index(graph.get("sources", []), "source_id", "sources")
        if set(declared) - set(sources):
            raise ValueError("graph declares a source absent from the original-material index")
        paragraph_rows = paragraph_rows.get("paragraphs")
    else:
        sources = index(graph.get("sources"), "source_id", "sources")
    rules = dictionary(rules or {}, "rules")
    paragraphs = paragraph_index(paragraph_rows, sources)
    nodes = index(graph.get("nodes"), "id", "nodes")
    for key, row in nodes.items():
        location = f"node {key!r}"
        string(row.get("label"), f"{location}.label")
        string(row.get("type"), f"{location}.type")
        for i, alias in enumerate(array(row.get("aliases", []), f"{location}.aliases")):
            string(alias, f"{location}.aliases[{i}]")
        check_evidence(row, paragraphs, location)
        validate_scope(row, location)

    edges = index(graph.get("edges"), "id", "edges")
    for key, row in edges.items():
        location = f"edge {key!r}"
        string(row.get("predicate"), f"{location}.predicate")
        for role in ("subject", "object"):
            node_id = string(row.get(role), f"{location}.{role}")
            if node_id not in nodes:
                raise ValueError(f"{location}.{role}: unknown node {node_id!r}")
        check_evidence(row, paragraphs, location)
        check_relationship(row, nodes, rules, location)

    decisions = array(graph.get("alignments", []), "alignments")
    concept_merges = set()
    for i, item in enumerate(decisions):
        location = f"alignments[{i}]"
        row = dictionary(item, location)
        string(row.get("decision"), f"{location}.decision")
        string(row.get("reason"), f"{location}.reason")
        check_evidence(row, paragraphs, location)
        if row["decision"] == "merge_concept":
            if len(anchor_sources(row)) < 2:
                raise ValueError(f"{location}: cross-paper concept merge requires distinct paper evidence")
            if "node_id" in row:
                node_id = string(row["node_id"], f"{location}.node_id")
                node = nodes.get(node_id)
                if node is None or (node.get("scope") or {}).get("kind") != "concept":
                    raise ValueError(f"{location}: merge must reference a concept node")
                if not anchor_sources(node).issubset(anchor_sources(row)):
                    raise ValueError(f"{location}: merge decision does not account for every source of {node_id!r}")
                if row.get("identity_basis") not in {"explicit_alias", "shared_identifier", "consistent_definition"}:
                    raise ValueError(f"{location}.identity_basis must identify the source-checkable equivalence")
                concept_merges.add(node_id)
    for node_id, row in nodes.items():
        if (row.get("scope") or {}).get("kind") == "concept" and len(anchor_sources(row)) > 1:
            if node_id not in concept_merges:
                raise ValueError(f"node {node_id!r}: cross-paper concept needs an anchored merge decision")

    coverage = {
        source: {
            "indexed_paragraphs": 0,
            "anchored_nodes": 0,
            "anchored_edges": 0,
        }
        for source in sorted(sources)
    }
    for source, _ in paragraphs:
        coverage[source]["indexed_paragraphs"] += 1
    for row in nodes.values():
        for source in anchor_sources(row):
            coverage[source]["anchored_nodes"] += 1
    for row in edges.values():
        for source in anchor_sources(row):
            coverage[source]["anchored_edges"] += 1
    return sources, nodes, edges, coverage


def folded(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def filters(row, allowed, context):
    unexpected = row.keys() - allowed
    if unexpected:
        raise ValueError(f"{context}: unknown filters {sorted(unexpected)}")


def source_filter(row, sources, location):
    if "source_id" not in row:
        return None
    source = string(row["source_id"], f"{location}.source_id")
    if source not in sources:
        raise ValueError(f"{location}.source_id: unknown source {source!r}")
    return source


def matching_nodes(nodes, selector, sources, location):
    dictionary(selector, location)
    filters(selector, {"id", "label", "type", "source_id", "min_sources"}, location)
    identity = string(selector["id"], f"{location}.id") if "id" in selector else None
    label = folded(string(selector["label"], f"{location}.label")) if "label" in selector else None
    kind = string(selector["type"], f"{location}.type") if "type" in selector else None
    source = source_filter(selector, sources, location)
    minimum = selector.get("min_sources", 1)
    if type(minimum) is not int or minimum < 1:
        raise ValueError(f"{location}.min_sources must be a positive integer")

    matches = set()
    for row in nodes.values():
        if identity is not None and row["id"] != identity:
            continue
        if kind is not None and row["type"] != kind:
            continue
        if label is not None and label not in map(folded, [row["label"], *row.get("aliases", [])]):
            continue
        evidence_sources = anchor_sources(row)
        if len(evidence_sources) < minimum:
            continue
        if source is not None and source not in evidence_sources:
            continue
        matches.add(row["id"])
    return matches


def run_query(query, sources, nodes, edges):
    location = f"query {query['id']!r}"
    kind = query.get("kind")
    edge_matches = []
    paths = []
    if kind == "node":
        filters(query, {"id", "kind", "question", "selector"}, location)
        node_ids = matching_nodes(nodes, query.get("selector", {}), sources, f"{location}.selector")
        count = len(node_ids)
    elif kind == "edge":
        filters(query, {"id", "kind", "question", "subject", "object", "predicate", "source_id", "condition"}, location)
        subjects = matching_nodes(nodes, query.get("subject", {}), sources, f"{location}.subject")
        objects = matching_nodes(nodes, query.get("object", {}), sources, f"{location}.object")
        predicate = string(query["predicate"], f"{location}.predicate") if "predicate" in query else None
        source = source_filter(query, sources, location)
        condition = string(query["condition"], f"{location}.condition") if "condition" in query else None
        for row in edges.values():
            if row["subject"] not in subjects or row["object"] not in objects:
                continue
            if predicate is not None and row["predicate"] != predicate:
                continue
            if source is not None and source not in anchor_sources(row):
                continue
            if condition is not None and condition not in row.get("conditions", []):
                continue
            edge_matches.append(row)
        node_ids = {row[role] for row in edge_matches for role in ("subject", "object")}
        count = len(edge_matches)
    elif kind == "path":
        filters(query, {"id", "kind", "question", "start", "steps"}, location)
        paths = run_path(query, sources, nodes, edges, location)
        node_ids = {node for path in paths for node in path["node_ids"]}
        edge_ids = {edge for path in paths for edge in path["edge_ids"]}
        edge_matches = [edges[edge_id] for edge_id in sorted(edge_ids)]
        count = len(paths)
    else:
        raise ValueError(f"{location}.kind must be node, edge, or path")

    return {
        "query": query,
        "status": "matched" if count else "no_match",
        "match_count": count,
        "nodes": [nodes[node_id] for node_id in sorted(node_ids)],
        "edges": sorted(edge_matches, key=lambda row: row["id"]),
        **({"paths": paths} if kind == "path" else {}),
    }


def run_path(query, sources, nodes, edges, location):
    starts = matching_nodes(nodes, query.get("start", {}), sources, f"{location}.start")
    steps = array(query.get("steps"), f"{location}.steps")
    if not steps:
        raise ValueError(f"{location}.steps must contain at least one edge step")
    paths = [{"node_ids": [node_id], "edge_ids": []} for node_id in sorted(starts)]
    for position, item in enumerate(steps):
        name = f"{location}.steps[{position}]"
        step = dictionary(item, name)
        filters(step, {"predicate", "direction", "source_id", "to"}, name)
        predicate = string(step.get("predicate"), f"{name}.predicate")
        direction = step.get("direction", "out")
        if direction not in ("in", "out"):
            raise ValueError(f"{name}.direction must be in or out")
        origin, destination = ("object", "subject") if direction == "in" else ("subject", "object")
        source = source_filter(step, sources, name)
        allowed = matching_nodes(nodes, step.get("to", {}), sources, f"{name}.to")
        adjacency = {}
        for edge in sorted(edges.values(), key=lambda row: row["id"]):
            if edge["predicate"] == predicate and edge[destination] in allowed:
                if source is None or source in anchor_sources(edge):
                    adjacency.setdefault(edge[origin], []).append(edge)
        paths = [
            {"node_ids": [*path["node_ids"], edge[destination]], "edge_ids": [*path["edge_ids"], edge["id"]]}
            for path in paths
            for edge in adjacency.get(path["node_ids"][-1], [])
            if edge[destination] not in path["node_ids"]
        ]
    return paths


def write_graphml(path, nodes, edges):
    ns = "http://graphml.graphdrawing.org/xmlns"
    root = ET.Element("graphml", xmlns=ns)
    for key, element_type, field in (
        ("n-id", "node", "source_node_id"), ("n-label", "node", "label"),
        ("n-record", "node", "evidence_record"), ("e-id", "edge", "source_edge_id"),
        ("e-predicate", "edge", "predicate"), ("e-record", "edge", "evidence_record"),
    ):
        ET.SubElement(root, "key", {"id": key, "for": element_type, "attr.name": field, "attr.type": "string"})
    graph = ET.SubElement(root, "graph", {"id": "knowledge_graph", "edgedefault": "directed"})
    graph_ids = {key: "n_" + hashlib.sha256(key.encode("utf-8")).hexdigest() for key in nodes}
    for key, row in sorted(nodes.items()):
        element = ET.SubElement(graph, "node", id=graph_ids[key])
        for name, value in (("n-id", key), ("n-label", row["label"]),
                            ("n-record", json.dumps(row, ensure_ascii=False))):
            ET.SubElement(element, "data", key=name).text = value
    for key, row in sorted(edges.items()):
        element = ET.SubElement(graph, "edge", {
            "id": "e_" + hashlib.sha256(key.encode("utf-8")).hexdigest(),
            "source": graph_ids[row["subject"]], "target": graph_ids[row["object"]],
        })
        for name, value in (("e-id", key), ("e-predicate", row["predicate"]),
                            ("e-record", json.dumps(row, ensure_ascii=False))):
            ET.SubElement(element, "data", key=name).text = value
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    ET.parse(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, required=True)
    parser.add_argument("--paragraphs", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--export-json", type=Path)
    parser.add_argument("--graphml", type=Path)
    parser.add_argument("--minimum-queries", type=int, default=1)
    args = parser.parse_args()
    try:
        graph = read(args.graph)
        material = read(args.paragraphs)
        sources, nodes, edges, coverage = validate_graph(graph, material, read(args.rules) if args.rules else None)
        queries = index(read(args.queries), "id", "queries")
        if args.minimum_queries < 1 or len(queries) < args.minimum_queries:
            raise ValueError(f"queries must contain at least {max(1, args.minimum_queries)} records")
        results = [run_query(query, sources, nodes, edges) for query in queries.values()]
        if args.graphml:
            write_graphml(args.graphml, nodes, edges)
        if args.export_json:
            write(args.export_json, {
                **graph,
                "sources": list(sources.values()),
                "nodes": list(nodes.values()),
                "edges": list(edges.values()),
            })
        write(args.report, {
            "case_id": graph["case_id"],
            "valid": True,
            "node_count": len(nodes),
            "edge_count": len(edges),
            "source_coverage": coverage,
            "source_issues": material.get("issues", []) if isinstance(material, dict) else [],
            "queries_executed": len(results),
            "results": results,
        })
        return 0
    except (OSError, ValueError, TypeError) as error:
        print(f"query_graph: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
