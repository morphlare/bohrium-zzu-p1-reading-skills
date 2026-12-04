"""Generate a small original PDF, run the skill, and check source coordinates and order."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pymupdf as pdf


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "layout-demo.pdf"
        doc = pdf.open()
        p = doc.new_page(width=500, height=680)
        p.insert_text((32, 45), "Measuring the school clock", fontsize=20)
        # The content stream deliberately alternates columns at each row.
        for i in range(5):
            p.insert_text((32, 125+i*38), f"Left column evidence line {i+1}.")
            p.insert_text((276, 125+i*38), f"Right column evidence line {i+1}.")
        p.insert_text((32, 352), "Table 1. Calibration error")
        for x in (32,180,300):
            p.draw_line((x,365),(x,431))
        for y in (365,387,409,431):
            p.draw_line((32,y),(300,y))
        for y,a,b in [(381,"Clock","Error (s)"),(403,"North","0.8"),(425,"South","1.2")]:
            p.insert_text((38,y),a)
            p.insert_text((186,y),b)
        p = doc.new_page(width=500, height=680)
        p.insert_text((32, 60), "2. Interpretation")
        p.insert_text((32, 100), "The displayed error is measured in seconds.")
        p = doc.new_page(width=500, height=680)
        p.insert_text((32, 60), "Table 2. Bench readings")
        for y in (76,99,122,145):
            p.draw_line((32,y),(288,y))
        for x in (32,288):
            p.draw_line((x,76),(x,145))
        p.draw_line((155,99),(155,145))
        p.insert_text((48,92),"All benches")
        for y,a,b in [(115,"Bench","Level"),(138,"A","-0.4")]:
            p.insert_text((39,y),a)
            p.insert_text((165,y),b)
        doc.new_page(width=500,height=680)
        doc.save(source)
        doc.close()
        program = Path(__file__).resolve().parents[1] / "scripts" / "parse_document.py"
        target = root / "parsed.json"
        subprocess.run([sys.executable,str(program),str(source),"-o",str(target),"--markdown",str(root/"reading.md"),"--no-ocr"],check=True)
        result = json.loads(target.read_text(encoding="utf-8"))
        page = result["pages"][0]
        matches = [b["text"] for b in page["blocks"] if "column evidence" in b["text"]]
        assert len(matches)==10 and all(s.startswith("Left") for s in matches[:5]), matches
        assert matches[-1].startswith("Right column evidence line 5")
        tables=page["tables"]
        assert tables and tables[0]["rows"]==[["Clock","Error (s)"],["North","0.8"],["South","1.2"]], tables
        assert all(c["bbox"][2]>c["bbox"][0] for c in tables[0]["cells"])
        assert tables[0]["caption_candidate"] and result["outline"][-1]["page"]==2
        merged=result["pages"][2]["tables"][0]
        assert merged["cells"][0]["colspan"]==2 and merged["rows"][0]==["All benches",None]
        assert merged["rows"][-1]==["A","-0.4"]
        assert "no_usable_text_blocks" in result["pages"][3]["review"]
        print("Synthetic fixture passed: two columns, 6 located cells, page-2 heading, merged header, negative measurement and an explicit blank-page flag.")


if __name__=="__main__":
    main()
