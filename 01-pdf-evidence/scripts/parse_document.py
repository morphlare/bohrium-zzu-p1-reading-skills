#!/usr/bin/env python3
"""Extract an anchored document and readable transcript from an actual PDF."""
import argparse
import csv
import io
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from pdf_layout import label_repeated_margins, parse_pages, place_blocks, read_pdf
from ruled_tables import ruled_tables


def rect(coords):
    return [round(float(x), 2) for x in coords[:4]]


def box_overlap(a, b):
    area = lambda v: max(0,v[2]-v[0])*max(0,v[3]-v[1])
    common = [max(a[0],b[0]), max(a[1],b[1]), min(a[2],b[2]), min(a[3],b[3])]
    return area(common)/max(.01,min(area(a),area(b)))


def enclosing(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def split_parallel_lines(blocks, tables, width):
    """MuPDF sometimes puts two distant columns on the same baseline in one block."""
    output = []
    for block in blocks:
        lines = block["lines"]
        inside_table = any(t["bbox"][0]-2 <= block["bbox"][0] and block["bbox"][2] <= t["bbox"][2]+2
                           and t["bbox"][1]-2 <= block["bbox"][1] and block["bbox"][3] <= t["bbox"][3]+2
                           for t in tables)
        gaps = []
        for left, right in zip(lines, lines[1:]):
            a, b = sorted((left["bbox"], right["bbox"]), key=lambda v: v[0])
            if min(a[3], b[3]) > max(a[1], b[1]) and b[0]-a[2] > .08 * width:
                gaps.append((a[2]+b[0])/2)
        if inside_table or not gaps:
            output.append(block)
            continue
        cut = statistics.median(gaps)
        columns = [[line for line in lines if line["bbox"][2] <= cut],
                   [line for line in lines if line["bbox"][0] >= cut]]
        if not all(columns) or sum(map(len, columns)) != len(lines):
            output.append(block)
            continue
        for label, column in zip(("L", "R"), columns):
            output.append({"block_id": block["block_id"]+label, "source_block_id": block["block_id"],
                           "lines": column, "text": "\n".join(line["text"] for line in column),
                           "bbox": enclosing([line["bbox"] for line in column])})
    return output


def table_grid(table, page_number, ordinal):
    raw = table.extract()
    boxes = [rect(cell) for cell in table.cells if cell]
    if not boxes or not raw:
        return None
    def edges(values):
        result = []
        for value in sorted(values):
            if not result or value - result[-1] > 1.2:
                result.append(value)
        return result
    xx = edges([value for x0, _, x1, _ in boxes for value in (x0, x1)])
    yy = edges([value for _, y0, _, y1 in boxes for value in (y0, y1)])
    def nearest(axis, value):
        return min(range(len(axis)), key=lambda i: abs(axis[i] - value))
    cells = []
    for r, row in enumerate(table.rows):
        for c, cell in enumerate(row.cells):
            if not cell:
                continue
            x0, y0, x1, y1 = rect(cell)
            start_r, end_r = nearest(yy, y0), nearest(yy, y1)
            start_c, end_c = nearest(xx, x0), nearest(xx, x1)
            cells.append({"row": start_r + 1, "col": start_c + 1, "rowspan": max(1, end_r-start_r),
                          "colspan": max(1, end_c-start_c), "text": raw[r][c],
                          "bbox": [x0, y0, x1, y1]})
    return {"id": f"p{page_number:04d}-t{ordinal:02d}", "page": page_number, "bbox": rect(table.bbox),
            "method": "vector_grid", "rows": raw, "cells": cells}


def aligned_table(page, caption, words):
    """A conservative candidate for unruled tables near an observed table caption."""
    y0, y1 = caption["bbox"][1::2]
    def rows_near(above):
        selected = [w for w in words if
                    (y0-page["height"]*.30 < w["bbox"][1] and w["bbox"][3] <= y0+1 if above else
                     y1-1 <= w["bbox"][1] < y1+page["height"]*.30)]
        bands = []
        for word in sorted(selected,key=lambda w:(w["bbox"][1],w["bbox"][0])):
            box = word["bbox"]
            if not bands or abs(box[1]-bands[-1][0]["bbox"][1])>max(2,(box[3]-box[1])*.40):
                bands.append([])
            bands[-1].append(word)
        found = []
        for band in reversed(bands) if above else bands:
            cells = []
            last_edge = None
            for w in sorted(band,key=lambda w:w["bbox"][0]):
                box=w["bbox"]
                if last_edge is None or box[0]-last_edge>max(10,(box[3]-box[1])*1.15):
                    cells.append([])
                cells[-1].append(w)
                last_edge=box[2]
            if len(cells)<2:
                if found:
                    break
                continue
            if found:
                prior = found[-1]
                tol=page["width"]*.035
                if (len(cells)!=len(prior) or abs(cells[0][0]["bbox"][1]-prior[0][0]["bbox"][1])>page["height"]*.06
                    or any(abs(a[0]["bbox"][0]-b[0]["bbox"][0])>tol and
                           abs(a[-1]["bbox"][2]-b[-1]["bbox"][2])>tol for a,b in zip(cells,prior))):
                    break
            elif min(abs(cells[0][0]["bbox"][1]-y0),abs(cells[0][0]["bbox"][1]-y1))>page["height"]*.08:
                break
            found.append(cells)
        return list(reversed(found)) if above else found
    groups=max((rows_near(False),rows_near(True)),key=len)
    if len(groups)<2:
        return None
    cells,values=[],[]
    for r,row in enumerate(groups,1):
        values.append([])
        for c,ws in enumerate(row,1):
            text=" ".join(w["text"] for w in ws)
            values[-1].append(text)
            cells.append({"row":r,"col":c,"rowspan":1,"colspan":1,"text":text,
                          "bbox":enclosing([w["bbox"] for w in ws])})
    return {"page":page["page"],"bbox":enclosing([c["bbox"] for c in cells]),"method":"word_alignment_candidate",
            "needs_visual_review":True,"rows":values,"cells":cells,"caption_candidate":caption["block_id"]}


def native_page(handle, number):
    page = handle[number-1]
    data = page.get_text("dict", flags=3)
    blocks = []
    for b in data["blocks"]:
        if b["type"] != 0:
            continue
        lines = []
        for ln in b.get("lines", []):
            spans = [{"text": sp["text"], "bbox": rect(sp["bbox"]), "font": sp["font"],
                      "size": round(sp["size"], 2), "flags": sp["flags"], "origin": list(sp["origin"])}
                     for sp in ln["spans"] if sp["text"]]
            value = "".join(sp["text"] for sp in spans)
            if value.strip():
                lines.append({"text": value, "bbox": rect(ln["bbox"]), "spans": spans})
        if lines:
            blocks.append({"block_id": f"p{number:04d}-b{len(blocks)+1:03d}", "bbox": rect(b["bbox"]),
                           "lines": lines, "text": "\n".join(ln["text"] for ln in lines)})
    tables, review = ruled_tables(page, number), []
    if hasattr(page, "find_tables"):
        try:
            for i, item in enumerate(page.find_tables().tables, 1):
                grid = table_grid(item, number, i)
                if grid and not any(box_overlap(grid["bbox"], t["bbox"]) > .65 for t in tables):
                    tables.append(grid)
        except (ValueError, RuntimeError, IndexError, TypeError) as exc:
            review.append(f"table detection needs review: {exc}")
    for i, t in enumerate(tables,1):
        t["id"]=f"p{number:04d}-t{i:02d}"
    images = [{"id": f"p{number:04d}-im{i:02d}", "bbox": rect(im["bbox"])}
              for i, im in enumerate(page.get_image_info(), 1)]
    # MuPDF returns text boxes in the unrotated, cropped coordinate system.
    return {"page": number, "width": page.cropbox.width, "height": page.cropbox.height,
            "_words":[{"text":w[4],"bbox":rect(w)} for w in page.get_text("words")],
            "rotation": page.rotation, "pdf_page_label": page.get_label() or None,
            "blocks": split_parallel_lines(blocks, tables, page.cropbox.width),
            "tables": tables, "images": images, "extraction_notes": review}


def plumber_page(page, number):
    words=[{"text":w["text"],"bbox":rect([w["x0"],w["top"],w["x1"],w["bottom"]])}
           for w in page.extract_words()]
    bands=[]
    for w in sorted(words,key=lambda z:(z["bbox"][1],z["bbox"][0])):
        box=w["bbox"]
        if not bands or abs(box[1]-bands[-1][0]["bbox"][1])>max(2,(box[3]-box[1])*.35):
            bands.append([])
        bands[-1].append(w)
    blocks=[]
    for band in bands:
        segments=[]
        for w in sorted(band,key=lambda z:z["bbox"][0]):
            if not segments or w["bbox"][0]-segments[-1][-1]["bbox"][2]>max(18,page.width*.045):
                segments.append([])
            segments[-1].append(w)
        for ws in segments:
            value=" ".join(w["text"] for w in ws)
            box=enclosing([w["bbox"] for w in ws])
            blocks.append({"block_id":f"p{number:04d}-b{len(blocks)+1:03d}","bbox":box,"text":value,
                           "lines":[{"text":value,"bbox":box,"words":ws}]})
    tables=[]
    for i,item in enumerate(page.find_tables(),1):
        table=table_grid(item,number,i)
        if table:
            table["method"]="pdfplumber_rules"
            tables.append(table)
    images=[{"id":f"p{number:04d}-im{i:02d}","bbox":rect([im["x0"],im["top"],im["x1"],im["bottom"]])}
            for i,im in enumerate(page.images,1)]
    return {"page":number,"width":float(page.width),"height":float(page.height),"rotation":page.rotation,
            "blocks":blocks,"tables":tables,"images":images,"extraction_notes":[],"_words":words}


def ocr_page(source, page, lang, handle):
    if not shutil.which("tesseract") or not (handle is not None or shutil.which("pdftoppm")):
        return "image text needs OCR or visual transcription; OCR tools unavailable"
    number = page["page"]
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp) / "page"
        if handle is None or page.get("rotation"):
            if not shutil.which("pdftoppm") or page.get("rotation"):
                return "rotated page needs visual coordinate verification before OCR"
            subprocess.run(["pdftoppm", "-f", str(number), "-l", str(number), "-singlefile",
                            "-r", "240", "-png", str(source.resolve()), str(base)], check=True,
                           capture_output=True, timeout=60)
        else:
            handle[number-1].get_pixmap(dpi=240, alpha=False).save(str(base.with_suffix(".png")))
        proc = subprocess.run(["tesseract", str(base.with_suffix(".png")), "stdout", "-l", lang, "tsv"],
                              capture_output=True, check=True, timeout=80)
        groups = defaultdict(lambda: defaultdict(list))
        for row in csv.DictReader(io.StringIO(proc.stdout.decode("utf-8-sig")), delimiter="\t"):
            if row["level"] != "5" or not row["text"].strip():
                continue
            x,y,w,h = [int(row[key]) * 72/240 for key in ("left","top","width","height")]
            groups[row["block_num"]][(row["par_num"],row["line_num"])].append(
                {"text":row["text"],"bbox":rect([x,y,x+w,y+h]),"confidence":round(float(row["conf"]),1)})
        if not groups:
            return "OCR produced no words"
        for n, group in enumerate(groups.values(), 1):
            lines = [{"words": ws, "text":" ".join(w["text"] for w in ws), "bbox":enclosing([w["bbox"] for w in ws])}
                     for ws in group.values()]
            page["blocks"].append({"block_id":f"p{number:04d}-ocr{n:03d}", "method":"ocr",
                                  "text":"\n".join(l["text"] for l in lines), "lines":lines,
                                  "bbox":enclosing([l["bbox"] for l in lines])})
    return "OCR coordinates and critical glyphs require visual confirmation"


HEADING = re.compile(r"^(?:(\d+(?:\.\d+)*)(?:[.)]|\s)\s*\S|(?:abstract|introduction|methods?|results?|discussion|conclusions?|references|bibliography|摘要|引言|方法|结果|讨论|结论|参考文献)\s*[:：]?$|第[一二三四五六七八九十\d]+[章节])", re.I)
CAPTION = re.compile(r"^(fig(?:ure)?\.?|table|图|表)\s*([A-Za-z]?\d+(?:[.\-]\d+)*[a-z]?)\b", re.I)
EQ = re.compile(r"(?:\((\d+(?:[.-]\d+)*[a-z]?)\)|（(\d+(?:[.-]\d+)*)）)\s*$")


def classify(page, outline, section):
    sizes = [s["size"] for b in page["blocks"] for l in b["lines"] for s in l.get("spans", [])
             if len(s["text"].strip()) >= 5]
    typical = statistics.median(sizes) if sizes else None
    for i, b in enumerate(page["blocks"], 1):
        b["order"] = i
        lines = b["lines"]
        for j, line in enumerate(lines, 1):
            line["id"] = f"{b['block_id']}-l{j:02d}"
        value = b["text"].strip()
        first = lines[0]["text"].strip()
        cap = CAPTION.match(first)
        heading = HEADING.match(first) if len(first)<150 else None
        eq = EQ.search(value)
        max_size = max((s["size"] for s in lines[0].get("spans", [])), default=0)
        b["type"] = "paragraph"
        if cap:
            b["type"] = "table_caption" if cap[1].lower() in ("table","表") else "figure_caption"
            b["label"] = cap[0]
        elif section and re.search(r"references|bibliography|参考文献", section[0], re.I) and re.match(r"^\[?\d+[\].)]", first):
            b["type"] = "reference_entry"
        elif heading:
            depth = heading[1].count(".")+1 if heading[1] else 1
            b["type"] = "heading" if len(lines)==1 else "heading_with_body"
            section[depth-1:] = [first]
            outline.append({"text":first, "depth":depth, "page":page["page"],"block_id":b["block_id"]})
        elif eq and (re.search(r"[=∑∫√∂≤≥≈<>±α-ω]", value) or value == eq[0].strip()):
            b["type"], b["label"] = "equation_or_number", eq[0].strip()
        elif page["page"]==1 and b["bbox"][1]<page["height"]*0.30 and typical and max_size>typical*1.28:
            b["type"]="title_candidate"
        elif b["bbox"][1]>page["height"]*.78 and typical and 0<max_size<.88*typical:
            b["type"]="footnote_candidate"
        b["section_path"]=list(section)
    for table in page.get("tables", []):
        captions=[b for b in page["blocks"] if b["type"]=="table_caption"]
        eligible=[(min(abs(b["bbox"][3]-table["bbox"][1]),abs(b["bbox"][1]-table["bbox"][3])),b)
                  for b in captions if min(table["bbox"][2],b["bbox"][2])>max(table["bbox"][0],b["bbox"][0])]
        if eligible:
            distance, cap=min(eligible,key=lambda item:item[0])
            if distance<page["height"]*.12:
                table["caption_candidate"]=cap["block_id"]


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source",type=Path)
    ap.add_argument("-o","--output",type=Path,required=True)
    ap.add_argument("--markdown",type=Path)
    ap.add_argument("--first-page",type=int,default=1)
    ap.add_argument("--last-page",type=int)
    ap.add_argument("--backend",choices=("auto","mupdf","pdfplumber","poppler"),default="auto")
    ap.add_argument("--ocr-lang",default="eng")
    ap.add_argument("--no-ocr",action="store_true")
    ap.add_argument("--timeout",type=int,default=100)
    args=ap.parse_args()
    paths=[p.resolve() for p in [args.source,args.output,args.markdown] if p is not None]
    if len(paths)!=len(set(paths)) or args.first_page<1 or (args.last_page and args.last_page<args.first_page):
        ap.error("use separate input and output paths and a valid 1-based page range")
    try:
        mod=None
        if args.backend in ("auto","mupdf"):
            try:
                import pymupdf as mod
            except ImportError:
                try:
                    import fitz as mod
                    if not hasattr(mod,"open"):
                        mod=None
                except ImportError:
                    pass
        if not mod and args.backend=="mupdf":
            raise ValueError("PyMuPDF unavailable")
        plumber=None
        if not mod and args.backend in ("auto","pdfplumber"):
            try:
                import pdfplumber as plumber
            except ImportError:
                if args.backend=="pdfplumber":
                    raise ValueError("pdfplumber unavailable")
        doc=None
        try:
            if mod:
                doc=mod.open(str(args.source))
                if doc.needs_pass:
                    raise ValueError("encrypted PDF requires an authorized unlocked copy")
                last=args.last_page or len(doc)
                if last>len(doc) or args.first_page>last:
                    raise ValueError("requested pages fall outside the PDF")
                pages=[native_page(doc,n) for n in range(args.first_page,last+1)]
                backend="pymupdf"
            elif plumber:
                with plumber.open(args.source) as book:
                    last=args.last_page or len(book.pages)
                    if last>len(book.pages) or args.first_page>last:
                        raise ValueError("requested pages fall outside the PDF")
                    pages=[plumber_page(book.pages[n-1],n) for n in range(args.first_page,last+1)]
                backend="pdfplumber"
            else:
                blob,diagnostic=read_pdf(args)
                pages=parse_pages(blob,args.first_page)
                if args.last_page and len(pages)!=args.last_page-args.first_page+1:
                    raise ValueError("requested pages were not all present")
                for p in pages:
                    p.update(tables=[],images=[],extraction_notes=([diagnostic] if diagnostic else [])+
                             ["word boxes only; check table grids and graphics against rendered source"])
                    p["blocks"]=split_parallel_lines(p["blocks"],[],p["width"])
                backend="poppler"
            for p in pages:
                if not p["blocks"] and not args.no_ocr:
                    try:
                        p["extraction_notes"].append(ocr_page(args.source,p,args.ocr_lang,doc))
                    except (OSError,ValueError,subprocess.SubprocessError) as exc:
                        p["extraction_notes"].append(f"OCR failed: {exc}")
            label_repeated_margins(pages)
            section, outline, transcript=[],[],[]
            for p in pages:
                raw=[b["block_id"] for b in p["blocks"]]
                place_blocks(p)
                p["input_block_order"]=raw
                classify(p,outline,section)
                words=p.pop("_words",None) or [w for b in p["blocks"] for ln in b["lines"] for w in ln.get("words",[])]
                for caption in (b for b in p["blocks"] if b["type"]=="table_caption"):
                    if not any(t.get("caption_candidate")==caption["block_id"] for t in p["tables"]):
                        candidate=aligned_table(p,caption,words)
                        if candidate and not any(box_overlap(candidate["bbox"],t["bbox"])>.65 for t in p["tables"]):
                            candidate["id"]=f"p{p['page']:04d}-t{len(p['tables'])+1:02d}"
                            p["tables"].append(candidate)
                transcript.append(f"## PDF page {p['page']}\n")
                for b in p["blocks"]:
                    transcript.append(f"[{b['block_id']}] {b['text']}\n")
                for t in p["tables"]:
                    transcript.append(f"[{t['id']}] " + json.dumps(t["rows"],ensure_ascii=False)+"\n")
                for b in p["possible_running_margins"]:
                    transcript.append(f"[{b['block_id']} | {b['possible_margin']}] {b['text']}\n")
            result={"source":args.source.name,"backend":backend,"coordinates":"PDF points, top left; inspect rotation",
                    "outline":outline,"pages":pages}
            for dest,content in [(args.output,json.dumps(result,ensure_ascii=False,indent=2)),(args.markdown,"\n".join(transcript))]:
                if dest:
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_text(content+"\n",encoding="utf-8")
        finally:
            if doc is not None:
                doc.close()
    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError) as exc:
        print(f"Document parsing failed: {exc}",file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
