#!/usr/bin/env python3
"""Write a positioned, auditable reading-order proposal from Poppler XHTML."""

import argparse
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path


def tag_name(element):
    return element.tag.rsplit("}", 1)[-1]


def box(element):
    return [round(float(element.attrib[key]), 2) for key in ("xMin", "yMin", "xMax", "yMax")]


def parse_pages(data, first_page):
    root = ET.fromstring(data)
    pages = []
    for element in root.iter():
        if tag_name(element) != "page":
            continue
        page_number = first_page + len(pages)
        blocks = []
        for child in element.iter():
            if tag_name(child) != "block":
                continue
            lines = []
            for line in child:
                if tag_name(line) != "line":
                    continue
                words = [{"text": "".join(word.itertext()), "bbox": box(word)}
                         for word in line if tag_name(word) == "word" and "".join(word.itertext()).strip()]
                line_text = " ".join(word["text"] for word in words)
                if line_text:
                    lines.append({"text": line_text, "bbox": box(line), "words": words})
            if lines:
                blocks.append({
                    "block_id": f"p{page_number:04d}-b{len(blocks) + 1:03d}",
                    "bbox": box(child),
                    "text": "\n".join(line["text"] for line in lines),
                    "lines": lines,
                })
        pages.append({
            "page": page_number,
            "width": float(element.attrib["width"]),
            "height": float(element.attrib["height"]),
            "blocks": blocks,
        })
    if not pages:
        raise ValueError("Poppler XHTML contains no pages")
    return pages


def margin_key(block, height):
    _, top, _, bottom = block["bbox"]
    if bottom < height * 0.08:
        side = "header"
    elif top > height * 0.92:
        side = "footer"
    else:
        return None
    text = " ".join(block["text"].split()).casefold()
    if len(text) > 110 or len(block["lines"]) > 2:
        return None
    if re.fullmatch(r"(?:page\s+)?\d+(?:\s+(?:of|/)\s+\d+)?", text):
        text = "[page number]"
    return side, text


def infer_gutter(blocks, width, height):
    guard = width * 0.008
    substantial = [block for block in blocks if block["bbox"][2] - block["bbox"][0] >= width * 0.14]
    def supported(column):
        return len(column) >= 2 or (len(column[0]["lines"]) >= 4 and
                                    column[0]["bbox"][3] - column[0]["bbox"][1] >= height * 0.16)

    candidates = []
    has_parallel_blocks = False
    for percent in range(39, 62):
        cut = width * percent / 100
        left = [block for block in substantial if block["bbox"][2] <= cut - guard]
        right = [block for block in substantial if block["bbox"][0] >= cut + guard]
        if not left or not right:
            continue
        upper_end = min(max(block["bbox"][3] for block in column) for column in (left, right))
        lower_start = max(min(block["bbox"][1] for block in column) for column in (left, right))
        overlap = upper_end - lower_start
        if overlap < height * 0.10:
            continue
        has_parallel_blocks = True
        if not supported(left) or not supported(right):
            continue
        whitespace = min(block["bbox"][0] for block in right) - max(block["bbox"][2] for block in left)
        score = (min(len(left), len(right)), len(left) + len(right), overlap, whitespace, -abs(percent - 50))
        candidates.append((score, cut))
    return (max(candidates)[1] if candidates else None), has_parallel_blocks


def place_blocks(page):
    content = [block for block in page["blocks"] if "possible_margin" not in block]
    margin = [block for block in page["blocks"] if "possible_margin" in block]
    gutter, has_parallel_blocks = infer_gutter(content, page["width"], page["height"])
    position = lambda block: (block["bbox"][1], block["bbox"][0])
    review = []
    if not content:
        review.append("no_usable_text_blocks")
    if any("\ufffd" in block["text"] for block in content):
        review.append("replacement_glyphs_in_text")
    if gutter is None:
        if has_parallel_blocks:
            review.append("ambiguous_parallel_blocks")
        ordered = sorted(content, key=position)
    else:
        left, right, spans = [], [], []
        for block in sorted(content, key=position):
            x0, _, x1, _ = block["bbox"]
            if x1 <= gutter:
                left.append(block)
            elif x0 >= gutter:
                right.append(block)
            else:
                spans.append(block)
        ordered = []
        for span in spans:
            _, top, _, bottom = span["bbox"]
            for column in (left, right):
                if any(block["bbox"][1] < bottom and block["bbox"][3] > top for block in column):
                    review.append(f"spanning_block_overlaps_column:{span['block_id']}")
                while column and column[0]["bbox"][1] < top:
                    ordered.append(column.pop(0))
            ordered.append(span)
        ordered.extend(left)
        ordered.extend(right)
    page["column_mode"] = "two" if gutter is not None else "unresolved_or_single"
    page["gutter_x"] = round(gutter, 2) if gutter is not None else None
    page["review"] = list(dict.fromkeys(review))
    page["blocks"] = ordered
    page["possible_running_margins"] = sorted(margin, key=position)


def label_repeated_margins(pages):
    per_page = [
        {key for block in page["blocks"] if (key := margin_key(block, page["height"])) is not None}
        for page in pages
    ]
    counts = Counter(key for keys in per_page for key in keys)
    for page in pages:
        for block in page["blocks"]:
            key = margin_key(block, page["height"])
            if counts[key] >= 2 and counts[key] >= len(pages) * 0.5:
                block["possible_margin"] = key[0]


def read_pdf(args):
    command = ["pdftotext", "-bbox-layout", "-enc", "UTF-8", "-f", str(args.first_page)]
    if args.last_page is not None:
        command.extend(["-l", str(args.last_page)])
    command.extend([str(args.source.resolve()), "-"])
    response = subprocess.run(command, capture_output=True, timeout=args.timeout, check=False)
    diagnostics = response.stderr.decode("utf-8", errors="replace").strip()
    if response.returncode:
        raise ValueError(f"pdftotext exited {response.returncode}: {diagnostics}")
    return response.stdout, diagnostics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("--bbox-xml", action="store_true", help="Source is Poppler bbox-layout XHTML")
    parser.add_argument("--first-page", type=int, default=1, help="1-based physical page")
    parser.add_argument("--last-page", type=int, help="Last PDF page to extract, inclusive")
    parser.add_argument("--timeout", type=int, default=90, help="Poppler time limit in seconds")
    args = parser.parse_args()
    if args.first_page < 1 or args.timeout < 1:
        parser.error("first page and timeout must be positive")
    if args.last_page is not None and (args.bbox_xml or args.last_page < args.first_page):
        parser.error("last page applies only to PDF input and cannot precede first page")
    if args.source.resolve() == args.output.resolve():
        parser.error("source and output must be different paths")
    try:
        data, diagnostic = (args.source.read_bytes(), "") if args.bbox_xml else read_pdf(args)
        pages = parse_pages(data, args.first_page)
        label_repeated_margins(pages)
        for page in pages:
            place_blocks(page)
        result = {"source": args.source.name, "method": "pdftotext-bbox-layout", "diagnostics": diagnostic, "pages": pages}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, ET.ParseError, subprocess.TimeoutExpired) as exc:
        print(f"PDF layout extraction failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
