"""Add the judge-correctness, detector-latency and de-duplication results to the IEEE paper (in place).

Numbers come from reference_check.py, eval_detection.py latency and dedupe_ablation.py (2026-12-15).
Needs python-docx and Pillow. Usage:  python scripts/paper/add_results.py docs/paper/ExamSentinel_IEEE_Paper.docx
"""
import copy
import io
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt
from PIL import Image, ImageDraw, ImageFont

PATH = sys.argv[1]
doc = Document(PATH)
P = doc.paragraphs


def find(prefix):
    hits = [p for p in doc.paragraphs if p.text.startswith(prefix)]
    assert len(hits) == 1, (prefix, len(hits))
    return hits[0]


def replace(par, old, new):
    for r in par.runs:
        if old in r.text:
            r.text = r.text.replace(old, new)
            return
    raise AssertionError(f"not found: {old[:60]}")


assert not any(p.text.startswith("D. Judge Correctness") for p in P), "results already added"

# ---- text corrections
replace(find("Abstract"), "The implementation passes 669 backend tests",
        "All 127 reference solutions are accepted by the judge, the object detector needs 40.5 ms per frame on a CPU, "
        "and de-duplicating repeated signals keeps an honest but restless candidate in the LOW risk tier instead of "
        "CRITICAL. The implementation passes 669 backend tests")
replace(find("\u2022\u00a0A verification record"), "A verification record of",
        "Measurements of judge correctness, detector latency and the effect of de-duplication, and a verification record of")
replace(find("Fig. 2 shows how signals flow"), "On a CPU this takes about 50 ms per frame once the model is loaded.",
        "On a CPU this takes about 40 ms per frame (Section V-E).")
replace(find("Candidates write code in a Monaco editor"),
        "in eight languages: Python 3, JavaScript, Java, C++, C, Go, Rust and SQL (SQLite).",
        "in six languages: Python 3, JavaScript, Java, C++, C and SQL (SQLite); Go and Rust are also supported "
        "when their engine runtimes are installed.")
replace(find("The evaluation asks three questions"),
        "The evaluation asks three questions: (1) can the judge handle a whole class submitting at the same moment; "
        "(2) does the system keep working when parts of it fail; and (3) does every role's workflow behave as specified.",
        "The evaluation asks five questions: (1) can the judge handle a whole class submitting at the same moment; "
        "(2) does the system keep working when parts of it fail; (3) does every role's workflow behave as specified; "
        "(4) are the judge's verdicts correct, and how fast is webcam analysis; and (5) what does de-duplication "
        "change in the risk score.")
for t in doc.tables:
    for row in t.rows:
        for c in row.cells:
            if c.text == "Windows 11, 32 logical cores":
                c.paragraphs[0].runs[0].text = "Windows 11, Intel Core i9-13980HX, 32 logical cores"

# ---- architecture figure: the default engine image installs six languages
blip = doc.inline_shapes[0]._inline.graphic.graphicData.pic.blipFill.blip
part = doc.part.related_parts[blip.embed]
im = Image.open(io.BytesIO(part.blob)).convert("RGB")
ox, oy = 584, 712  # bottom-right "Piston engine" box
draw = ImageDraw.Draw(im)
draw.rectangle([ox + 38, oy + 68, ox + 200, oy + 100], fill=im.getpixel((ox + 215, oy + 50)))
draw.text((ox + 112, oy + 84), "6 languages)", fill="black",
          font=ImageFont.truetype("C:/Windows/Fonts/times.ttf", 26), anchor="mm")
buf = io.BytesIO(); im.save(buf, "PNG"); part._blob = buf.getvalue()

# ---- new results subsections, inserted before "D. Discussion"
discussion = find("D. Discussion")
H2, BODY = find("C. Functional Verification"), find("Table VI summarizes")
CAP1, CAP2 = find("TABLE VI"), find("VERIFICATION RESULTS")
anchor = discussion._p


def clone(src, text):
    el = copy.deepcopy(src._p)
    anchor.addprevious(el)
    from docx.text.paragraph import Paragraph
    par = Paragraph(el, src._parent)
    for r in par.runs[1:]:
        r._r.getparent().remove(r._r)
    par.runs[0].text = text
    par.runs[0].italic = src.runs[0].italic
    return par


def table(roman, caption, header, rows, widths):
    clone(CAP1, f"TABLE {roman}")
    clone(CAP2, caption.upper())
    tb = doc.add_table(rows=1 + len(rows), cols=len(header))
    tb.style = "Table Grid"; tb.alignment = WD_TABLE_ALIGNMENT.CENTER
    for ri, row in enumerate([header] + rows):
        for ci, val in enumerate(row):
            cell = tb.cell(ri, ci); cell.width = Inches(widths[ci])
            cp = cell.paragraphs[0]
            cp.alignment = WD_ALIGN_PARAGRAPH.LEFT if ci == 0 else WD_ALIGN_PARAGRAPH.CENTER
            r = cp.add_run(val); r.font.size = Pt(8); r.bold = ri == 0
            cp.paragraph_format.keep_with_next = ri < len(rows)
    anchor.addprevious(tb._tbl)
    spacer = clone(BODY, ""); spacer.paragraph_format.first_line_indent = None


clone(H2, "D. Judge Correctness")
clone(BODY, "Every reference solution in the practice bank was judged on the engine through the same code path as a "
            "candidate's submission (Table VII). All 127 were accepted and all 736 test cases passed: 116 algorithmic "
            "problems in Python with 691 test cases, and 11 SQL problems with 45. Judging one problem took a median of "
            "98 ms for Python and 49 ms for SQL. This confirms that the stored expected outputs, the judging harness "
            "and the engine agree with one another.")
table("VII", "Reference Solutions Judged on the Engine",
      ["Language", "Accepted", "Test cases passed", "Time median / p95 / max"],
      [["Python", "116 / 116", "691 / 691", "98 / 357 / 748 ms"],
       ["SQL (SQLite)", "11 / 11", "45 / 45", "49 / 76 / 76 ms"]],
      [0.75, 0.6, 0.85, 1.1])

clone(H2, "E. Detector Latency")
clone(BODY, "Table VIII gives the time YOLO11n needs to analyze one webcam frame on the CPU of the test host (PyTorch "
            "2.15 CPU build, eight threads), measured over 300 frames of 640\u00d7480 pixels after warm-up. The mean "
            "was 40.5 ms and the 95th percentile 52.5 ms, so one API process can analyze about 24.7 frames per "
            "second. Because each candidate sends one frame every 10 s, one process can analyze the frames of about "
            "246 candidates at once, and a class of 500 needs about three processes.")
table("VIII", "YOLO11n Time per 640\u00d7480 Frame (CPU, 300 Frames)",
      ["Mean", "Median", "p95", "Max", "Frames/s", "Candidates"],
      [["40.5 ms", "39.5 ms", "52.5 ms", "64.5 ms", "24.7", "246"]],
      [0.55, 0.55, 0.55, 0.55, 0.5, 0.6])

clone(H2, "F. Effect of De-duplication")
clone(BODY, "Five 60-minute sessions were scripted as the sequences of signals the browser sends, and replayed "
            "through the backend's own weights, windows and thresholds, with and without de-duplication (Table IX). "
            "Without it, one window drag (40 resize events) and two accidental tab switches put an honest candidate "
            "(S1) in the CRITICAL tier, and repeated paste attempts (S4) or a phone held up for one minute (S2) "
            "reached the auto-submission limit. With it, S1 and S4 stay LOW, and S2 becomes MEDIUM, which opens a "
            "review case without submitting the exam. Behavior that really is repeated is still caught: a second "
            "person present for three minutes (S3) still leads to auto-submission, and four separate full-screen "
            "exits (S5) are not affected. The sessions are scripted, not recorded, so they show how the rules behave, "
            "not how often each case occurs.")
table("IX", "Replayed Sessions Without and With De-duplication",
      ["Session", "Raw", "Without: n / S / tier", "With: n / S / tier", "Auto-submit"],
      [["S1 Honest, restless", "49", "49 / 75.0 / CRIT.", "7 / 10.5 / LOW", "No \u2192 No"],
       ["S2 Phone held 60 s", "8", "8 / 44.0 / HIGH", "4 / 16.0 / MED.", "Yes \u2192 No"],
       ["S3 Second person 3 min", "24", "24 / 192.0 / CRIT.", "5 / 40.0 / HIGH", "Yes \u2192 Yes"],
       ["S4 Repeated paste", "12", "12 / 36.0 / HIGH", "2 / 6.0 / LOW", "Yes \u2192 No"],
       ["S5 Four full-screen exits", "12", "12 / 28.0 / MED.", "12 / 28.0 / MED.", "Yes \u2192 Yes"]],
      [0.95, 0.3, 0.85, 0.75, 0.55])
clone(BODY, "In Table IX, n is the number of recorded events, S the risk score of (1), and the last column shows "
            "whether the auto-submission limit is reached without and with de-duplication.")

replace(discussion, "D. Discussion", "G. Discussion")
doc.save(PATH)
print("saved", PATH, "tables", len(doc.tables))
