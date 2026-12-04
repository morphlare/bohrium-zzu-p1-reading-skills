"""Run 20 annotated assertions from two neutral synthetic studies; never uses official cases."""

import argparse
import copy
import json
import subprocess
import sys
import time
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
DATA = {
    "A": [
        "Under the indoor lamp, board A's mean read time was 12.40 ms, and board B's mean read time was 15.20 ms.",
        "At 40 lux, the median trace width of board A was 2.30 mm. At this setting, board B's median width was 2.60 mm.",
        "After 10 passes, the recorded net change for board A was −0.5 mm. The analysis did not detect a width difference between board C and board D (p = 0.22).",
        "The authors used a fixed alignment jig. They measured read time with a reference clock.",
        "Boards E and F were calibrated at 30 lux. Scratch marks prevented a reliable color reading for board F.",
    ],
    "B": [
        "In the enclosed fixture, foil A had a mean return time of 18.0 ms and foil B had 19.2 ms.",
        "Within the first 6 passes, foil A's offset increased by 0.4 mm. Foil B's offset decreased by 0.2 mm over the same interval.",
        "The study estimated an average contrast of 3.1% for foil C. Its uncertainty interval was 2.7%–3.5%.",
        "A perforated spacer kept each foil flat. The input signal was sampled every 20 ms.",
        "The paper reports no detectable drift for foil A in the first 2 passes. The authors did not report the fixture temperature.",
    ],
}

# Explicit semantic annotations for these demonstration texts.
# Columns: source, paragraph, subject, predicate, object, condition, value/qualifier.
ANNOTATIONS = [
    ("A", 1, "board A mean read time", "reports_value", "12.40 ms", "under the indoor lamp", "12.40 ms"),
    ("A", 1, "board B mean read time", "reports_value", "15.20 ms", "under the indoor lamp", "15.20 ms"),
    ("A", 2, "board A median trace width", "reports_value", "2.30 mm", "at 40 lux", "2.30 mm"),
    ("A", 2, "board B median trace width", "reports_value", "2.60 mm", "at 40 lux", "2.60 mm"),
    ("A", 3, "board A net change", "reports_value", "−0.5 mm", "after 10 passes", "−0.5 mm"),
    ("A", 3, "board C width vs board D", "reports_no_detected_effect", "width difference", "", "p = 0.22"),
    ("A", 4, "study A", "uses_method", "fixed alignment jig", "", ""),
    ("A", 4, "study A read time measurement", "uses_method", "reference clock", "", ""),
    ("A", 5, "boards E and F calibration", "reports_value", "30 lux", "", "30 lux"),
    ("A", 5, "board F color reading", "has_limitation", "scratch marks", "", ""),
    ("B", 1, "foil A mean return time", "reports_value", "18.0 ms", "in the enclosed fixture", "18.0 ms"),
    ("B", 1, "foil B mean return time", "reports_value", "19.2 ms", "in the enclosed fixture", "19.2 ms"),
    ("B", 2, "foil A offset", "case_defined:increases_by", "0.4 mm", "first 6 passes", "0.4 mm"),
    ("B", 2, "foil B offset", "case_defined:decreases_by", "0.2 mm", "first 6 passes", "0.2 mm"),
    ("B", 3, "foil C average contrast", "estimates", "3.1%", "", "3.1%"),
    ("B", 3, "foil C average contrast uncertainty interval", "reports_value", "2.7%–3.5%", "", "2.7%–3.5%"),
    ("B", 4, "study B foil holding setup", "uses_method", "perforated spacer", "", ""),
    ("B", 4, "input signal sampling interval", "reports_value", "20 ms", "", "20 ms"),
    ("B", 5, "foil A drift", "reports_no_detected_effect", "detectable drift", "first 2 passes", ""),
    ("B", 5, "study B fixture temperature", "case_defined:did_not_report", "fixture temperature value", "", ""),
]


def put(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def get(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run(script, *args, expected=0):
    process = subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPTS / script), *map(str, args)],
        capture_output=True, encoding="utf-8", check=False,
    )
    if process.returncode != expected:
        raise RuntimeError(f"{script} returned {process.returncode}\n{process.stdout}\n{process.stderr}")
    return process


def annotations(index):
    snippets = {(row["source_id"], row["paragraph_id"]): row["text"] for row in index["paragraphs"]}
    rows = []
    for ordinal, (source, number, subject, predicate, obj, condition, value) in enumerate(ANNOTATIONS, 1):
        locator = f"p{number}"
        quote = snippets[(source, locator)]
        direction = "no_detected_effect" if predicate == "reports_no_detected_effect" else "affirmed"
        if predicate == "case_defined:did_not_report":
            direction = "negated"
        # The input excerpts contain only one sentence each for some assertions,
        # while other assertions bind both the measurement and its antecedent.
        if number not in (2, 3) and source == "A" or number in (4, 5) and source == "B":
            sentences = quote.split(". ")
            matching = [sentence for sentence in sentences if (value or obj) in sentence]
            if len(matching) == 1:
                quote = matching[0] + ("" if matching[0].endswith(".") else ".")
        spans = [{"field": "value", "evidence_index": 0, "text": value}] if value else []
        rows.append({
            "id": f"demo-{ordinal:02d}", "subject": subject, "relation": predicate, "object": obj,
            "claim": f"{subject} {predicate.replace('case_defined:', '').replace('_', ' ')} {obj}"
                     + (f" ({condition})" if condition else ""),
            "predicate_id": predicate, "modality": "reported", "polarity": direction,
            "conditions": [condition] if condition else [], "support": "direct",
            "support_reason": "The original excerpt states the reported relation with the specified scope.",
            "support_spans": spans,
            "evidence": [{"source_id": source, "locator": locator, "quote": quote, "role": "direct"}],
        })
    return {"case_id": "synthetic-nanopublication-demo", "assertions": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    work = args.work
    work.mkdir(parents=True, exist_ok=True)
    output = work / "output"
    output.mkdir(exist_ok=True)
    begin = time.perf_counter()
    for source, paragraphs in DATA.items():
        put(work / f"{source}.json", {
            "source_id": source, "title": f"Synthetic fixture {source}", "year": 2026,
            "authors": [f"Demo contributor {source}"], "version": "demo-v2",
            "paragraphs": [{"paragraph_id": f"p{i}", "text": row} for i, row in enumerate(paragraphs, 1)],
        })
    source_index = work / "anchors.json"
    run("index_sources.py", "--source", f"A={work / 'A.json'}", "--source", f"B={work / 'B.json'}",
        "--output", source_index)
    draft = annotations(get(source_index))
    draft_path = work / "annotations.json"
    put(draft_path, draft)
    report_path = work / "audit.json"
    result_data = output / "assertions.json"
    trig = output / "nanopublications.trig"
    arguments = ("--anchors", source_index, "--report", report_path)
    run("nanopub.py", "--draft", draft_path, *arguments, "--export-json", result_data, "--trig", trig)
    result = get(result_data)
    report = get(report_path)
    assert len(result["assertions"]) == 20
    assert len({row["stable_id"] for row in result["assertions"]}) == 20
    assert report["exact_quote_count"] == 20
    assert len(report["exported_ids"]) == 20
    anchors = {(row["source_id"], row["paragraph_id"]): row["text"] for row in get(source_index)["paragraphs"]}
    for assertion in result["assertions"]:
        quote, = assertion["evidence"]
        assert anchors[(quote["source_id"], quote["locator"])][quote["start"]:quote["end"]] == quote["quote"]
    original_bytes = trig.read_bytes()
    run("nanopub.py", "--draft", draft_path, *arguments, "--trig", trig)
    assert trig.read_bytes() == original_bytes
    mutations = {
        "cross_paper": (lambda rows: rows[0]["evidence"][0].update(source_id="B"), "not an exact substring"),
        "numeric_truncation": (lambda rows: rows[0]["support_spans"][0].update(text="2.40 ms"), "protected value span"),
        "duplicate": (lambda rows: rows.append({**rows[0], "id": "duplicate"}), "duplicates scoped proposition"),
        "null_overclaim": (lambda rows: rows[5].update(polarity="affirmed"), "null-finding predicate"),
    }
    for name, (modify, expected) in mutations.items():
        mutant = copy.deepcopy(draft)
        modify(mutant["assertions"])
        mutant_path = work / f"mutation-{name}.json"
        put(mutant_path, mutant)
        assert isinstance(get(mutant_path)["assertions"], list)
        failure = run("nanopub.py", "--draft", mutant_path, *arguments, expected=2)
        assert expected in failure.stderr, failure.stderr
    case = work / "case.json"
    put(case, {"case_id": draft["case_id"], "output_contract": ["status", "assertion_count", "artifacts", "sources"]})
    values = work / "values.json"
    put(values, {"status": result["status"], "assertion_count": len(result["assertions"]),
                 "artifacts": [result_data.name, trig.name], "sources": result["sources"]})
    run("result_contract.py", "--case", case, "--values", values, "--output", output / "result.json",
        "--artifact", result_data.name, "--artifact", trig.name)
    print(json.dumps({
        "fixture": "neutral_synthetic_only", "sources": len(result["sources"]), "assertions": len(result["assertions"]),
        "anchored_quotes": report["exact_quote_count"], "trig_publications": len(report["exported_ids"]),
        "repeat_export_identical": True, "json_shape_only_accepted": len(mutations),
        "evidence_checks_rejected": len(mutations), "mutations": list(mutations),
        "elapsed_local_seconds": round(time.perf_counter() - begin, 3),
    }))


if __name__ == "__main__":
    main()
