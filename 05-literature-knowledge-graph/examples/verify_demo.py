"""Compile and query a two-paper, neutral synthetic graph with deliberate failure cases."""

import argparse
import copy
import json
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PARAGRAPHS = {
    "A": {
        "p1": "We used Reflectance Calibration (RC), alignment to a reflectance reference, on Strip X. The fixture was diffuse.",
        "p2": "Under the diffuse fixture, Strip X's mean response was 12.0 mV.",
    },
    "B": {
        "p1": "We applied reflectance calibration (RC), alignment to a reflectance reference, on Strip X. The fixture was collimated.",
        "p2": "Under the collimated fixture, Strip X's mean response was 14.0 mV.",
    },
}


def put(path, record):
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def get(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run(script, *args, expected=0):
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPTS / script), *map(str, args)],
        capture_output=True, encoding="utf-8", check=False,
    )
    if result.returncode != expected:
        raise RuntimeError(f"{script} returned {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result


def make_material(work):
    sources = [
        {"source_id": "A", "title": "Synthetic diffuse fixture study", "authors": ["Demo author A"], "version": "v2"},
        {"source_id": "B", "title": "Synthetic collimated fixture study", "authors": ["Demo author B"], "version": "v2"},
    ]
    put(work / "corpus-manifest.json", {"sources": sources})
    put(work / "primary-material.json", {**sources[0], "paragraphs": PARAGRAPHS["A"]})
    xml = ET.Element("article")
    body = ET.SubElement(xml, "body")
    for paragraph_id, content in PARAGRAPHS["B"].items():
        ET.SubElement(body, "p", id=paragraph_id).text = content
    ET.ElementTree(xml).write(work / "secondary-publisher.xml", encoding="utf-8")
    put(work / "material.json", {
        "title": sources[0]["title"], "authors": sources[0]["authors"],
        "paragraphs": [
            {"source_id": source, "paragraph_id": paragraph_id, "text": content}
            for source, paragraphs in PARAGRAPHS.items() for paragraph_id, content in paragraphs.items()
        ],
    })


def make_graph(index):
    source_rows = {(row["source_id"], row["paragraph_id"]): row["text"] for row in index["paragraphs"]}

    def evidence(source, paragraph, quote=None):
        return {"source_id": source, "paragraph_id": paragraph, "quote": quote or source_rows[(source, paragraph)]}

    def instance(node_id, label, kind, source, anchor):
        return {"id": node_id, "label": label, "type": kind,
                "scope": {"kind": "instance", "source_id": source}, "evidence": [anchor]}

    def edge(edge_id, subject, predicate, obj, source, anchor, condition, value=None):
        return {"id": edge_id, "subject": subject, "predicate": predicate, "object": obj,
                "context_source_id": source, "evidence_strength": "direct", "evidence": [anchor],
                "conditions": [condition],
                "value_spans": [{"evidence_index": 0, "text": value}] if value else []}

    method = {
        "id": "rc-concept", "label": "Reflectance Calibration", "aliases": ["RC"], "type": "method",
        "scope": {"kind": "concept"},
        "evidence": [evidence("A", "p1", "Reflectance Calibration (RC), alignment to a reflectance reference"),
                     evidence("B", "p1", "reflectance calibration (RC), alignment to a reflectance reference")],
    }
    nodes = [method]
    edges = []
    for source, fixture, value in (("A", "diffuse", "12.0 mV"), ("B", "collimated", "14.0 mV")):
        sample = f"strip-{source}"
        study = f"study-{source}"
        measurement = f"measurement-{source}"
        condition = f"{fixture} fixture"
        nodes.extend([
            instance(study, f"Study {source}", "study", source, evidence(source, "p1")),
            instance(sample, "Strip X", "sample", source, evidence(source, "p1", "Strip X")),
            instance(measurement, value, "measurement", source, evidence(source, "p2", value)),
        ])
        edges.extend([
            edge(f"uses-{source}", study, "uses", method["id"], source, evidence(source, "p1"), condition),
            edge(f"tests-{source}", study, "tests", sample, source, evidence(source, "p1"), condition),
            edge(f"reports-{source}", sample, "reports", measurement, source, evidence(source, "p2"), condition, value),
        ])
    return {
        "case_id": "synthetic-multiple-paper-graph",
        "nodes": nodes,
        "edges": edges,
        "alignments": [
            {"decision": "merge_concept", "identity_basis": "consistent_definition", "node_id": "rc-concept",
             "reason": "Both articles expand RC and define the same concept of alignment to a reflectance reference.",
             "evidence": method["evidence"]},
            {"decision": "keep_separate", "node_ids": ["strip-A", "strip-B"],
             "reason": "The same label occurs in independent fixtures. No specimen identifier connects the physical strips.",
             "evidence": [evidence("A", "p1"), evidence("B", "p1")]},
        ],
    }


QUERIES = [
    {"id": "shared", "question": "Which defined method is found in both papers?",
     "kind": "node", "selector": {"label": "RC", "min_sources": 2}},
    {"id": "study-path", "question": "Is there a graph path joining the studies via an explicitly shared method?",
     "kind": "path", "start": {"id": "study-A"},
     "steps": [{"predicate": "uses", "source_id": "A", "to": {"id": "rc-concept"}},
               {"predicate": "uses", "direction": "in", "source_id": "B", "to": {"id": "study-B"}}]},
    {"id": "diffuse", "question": "What response was reported for the diffuse specimen?",
     "kind": "edge", "predicate": "reports", "source_id": "A", "condition": "diffuse fixture",
     "subject": {"label": "Strip X", "source_id": "A"}},
    {"id": "reversed-context", "question": "Did A report a value in the collimated fixture?",
     "kind": "edge", "predicate": "reports", "source_id": "A", "condition": "collimated fixture"},
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    work = args.work
    work.mkdir(parents=True, exist_ok=True)
    output = work / "output"
    output.mkdir(exist_ok=True)
    begin = time.perf_counter()
    make_material(work)
    indexed = work / "anchors.json"
    run("index_sources.py", "--manifest", work / "corpus-manifest.json",
        "--source", f"A={work / 'primary-material.json'}",
        "--source", f"B={work / 'secondary-publisher.xml'}",
        "--aggregate", work / "material.json", "--output", indexed)
    corpus = get(indexed)
    assert len(corpus["paragraphs"]) == 4
    assert not corpus["issues"]
    assert [source["authors"] for source in corpus["sources"]] == [["Demo author A"], ["Demo author B"]]
    raw_graph = work / "annotations.json"
    graph = make_graph(corpus)
    put(raw_graph, graph)
    queries = work / "queries.json"
    put(queries, QUERIES)
    rules = work / "rules.json"
    put(rules, {
        "uses": {"subject_types": ["study"], "object_types": ["method"], "single_source": True, "direct_only": True},
        "tests": {"subject_types": ["study"], "object_types": ["sample"], "single_source": True, "direct_only": True},
        "reports": {"subject_types": ["sample"], "object_types": ["measurement"], "single_source": True, "direct_only": True},
    })
    report_path = output / "query-results.json"
    graph_path = output / "graph.json"
    graphml = output / "graph.graphml"
    arguments = ("--paragraphs", indexed, "--report", report_path, "--queries", queries,
                 "--rules", rules, "--minimum-queries", 3)
    run("query_graph.py", "--graph", raw_graph, *arguments, "--export-json", graph_path, "--graphml", graphml)
    report = get(report_path)
    assert [query["match_count"] for query in report["results"]] == [1, 1, 1, 0]
    assert report["results"][1]["paths"][0]["node_ids"] == ["study-A", "rc-concept", "study-B"]
    assert report["results"][2]["edges"][0]["evidence"][0]["source_id"] == "A"
    assert report["results"][2]["edges"][0]["value_spans"][0]["text"] == "12.0 mV"
    ns = {"g": "http://graphml.graphdrawing.org/xmlns"}
    tree = ET.parse(graphml)
    assert len(tree.findall(".//g:node", ns)) == 7
    assert len(tree.findall(".//g:edge", ns)) == 6
    first_xml = graphml.read_bytes()
    run("query_graph.py", "--graph", raw_graph, *arguments, "--graphml", graphml)
    assert graphml.read_bytes() == first_xml
    mutations = {
        "cross_paper_specimen": (lambda data: data["nodes"][2]["evidence"].append(
            {"source_id": "B", "paragraph_id": "p1", "quote": "Strip X"}), "own paper"),
        "direction": (lambda data: data["edges"][0].update(subject="rc-concept", object="study-A"), "does not permit"),
        "numeric": (lambda data: data["edges"][2]["value_spans"][0].update(text="2.0 mV"), "absent from its quoted"),
        "merge_without_basis": (lambda data: data["alignments"].pop(0), "needs an anchored merge"),
    }
    for name, (modify, message) in mutations.items():
        mutant = copy.deepcopy(graph)
        modify(mutant)
        mutant_path = work / f"mutation-{name}.json"
        put(mutant_path, mutant)
        assert isinstance(get(mutant_path)["edges"], list)
        failure = run("query_graph.py", "--graph", mutant_path, *arguments, expected=2)
        assert message in failure.stderr, failure.stderr
    case = work / "case.json"
    put(case, {"case_id": graph["case_id"], "output_contract": {
        "type": "object", "required": ["case_id", "graph", "queries", "status"],
        "properties": {"case_id": {"type": "string"}, "graph": {"type": "string"},
                       "queries": {"type": "array"}, "status": {"type": "string"}},
        "additionalProperties": False,
    }})
    values = work / "values.json"
    put(values, {"status": "success", "graph": graph_path.name, "queries": report["results"]})
    run("result_contract.py", "--case", case, "--values", values, "--output", output / "result.json",
        "--artifact", graph_path.name, "--artifact", graphml.name, "--artifact", report_path.name)
    print(json.dumps({
        "fixture": "neutral_synthetic_only", "sources": len(corpus["sources"]), "distinct_anchors": len(corpus["paragraphs"]),
        "nodes": report["node_count"], "edges": report["edge_count"],
        "query_match_counts": [row["match_count"] for row in report["results"]], "repeat_graphml_identical": True,
        "json_shape_only_accepted": len(mutations), "scope_and_evidence_checks_rejected": len(mutations),
        "mutations": list(mutations), "elapsed_local_seconds": round(time.perf_counter() - begin, 3),
    }))


if __name__ == "__main__":
    main()
