"""Add the COCO detection-accuracy result (eval_detection.py accuracy on coco_subset.py's 255 images) to the paper.

Run once: .venv/Scripts/python scripts/paper/add_accuracy.py  (needs python-docx)
Inserts Table IX after the latency table and renumbers the de-duplication table to X.
"""
import copy
from pathlib import Path

import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

PAPER = Path(__file__).resolve().parents[2] / "docs/paper/ExamSentinel_IEEE_Paper.docx"

TEXT = ("Accuracy was measured with the deployed rules on 255 images of the COCO val2017 split, which YOLO11n did not "
        "train on, chosen so that every person and phone is clearly visible (Table IX). They are everyday scenes, not "
        "webcam frames, so the figures show how the detector behaves rather than its error rate in an examination "
        "room. No phone was reported where there was none, but only 33 of 65 phones were found. Lowering the phone "
        "threshold to 0.25 found 48 of 65 (recall 0.74) still without a false detection, so the deployed 0.45 is "
        "conservative; whether a lower value is safe on webcam frames must be checked on recorded sessions. The "
        "person rules erred mostly on partly visible people: 17 frames that showed people were reported as empty.")
ROWS = [("Signal", "Positives", "Precision", "Recall (95% CI)", "F1"),
        ("Phone", "65", "1.00", "0.51 (0.39–0.63)", "0.67"),
        ("Several people", "82", "0.95", "0.67 (0.56–0.76)", "0.79"),
        ("Nobody", "50", "0.74", "0.98 (0.90–1.00)", "0.85")]


def set_text(par, text):
    par.runs[0].text = text
    for r in par.runs[1:]:
        r.text = ""


def main():
    d = docx.Document(PAPER)
    P = d.paragraphs
    assert not any(p.text == "DETECTION ON 255 COCO VAL2017 IMAGES" for p in P), "already added"
    find = lambda t: next(p for p in P if p.text == t)
    head, body = find("E. Detector Latency"), P[P.index(find("E. Detector Latency")) + 1]
    cap_no, cap = find("TABLE VIII"), find("YOLO11N TIME PER 640×480 FRAME (CPU, 300 FRAMES)")
    old_no, dedupe_tbl = find("TABLE IX"), d.tables[8]
    assert dedupe_tbl.rows[0].cells[0].text == "Session"
    anchor = cap._p.getnext()  # the latency table
    assert anchor.tag.endswith("tbl")

    # renumber the de-duplication table first
    set_text(old_no, "TABLE X")
    for p in P:
        if "Table IX" in p.text:
            for r in p.runs:
                r.text = r.text.replace("Table IX", "Table X")
    set_text(head, "E. Detector Accuracy and Latency")

    new_body, new_no, new_cap = (copy.deepcopy(x._p) for x in (body, cap_no, cap))
    tbl = copy.deepcopy(dedupe_tbl._tbl)
    for el in (new_body, new_no, new_cap, tbl)[::-1]:
        anchor.addnext(el)
    T = Table(tbl, body._parent)
    while len(T.rows) > len(ROWS):
        tbl.remove(T.rows[-1]._tr)
    for row, vals in zip(T.rows, ROWS):
        for cell, v in zip(row.cells, vals):
            set_text(cell.paragraphs[0], v)
    set_text(Paragraph(new_body, body._parent), TEXT)
    set_text(Paragraph(new_no, body._parent), "TABLE IX")
    set_text(Paragraph(new_cap, body._parent), "DETECTION ON 255 COCO VAL2017 IMAGES")

    for p in P:
        if p.text.startswith("This study has several limitations."):
            for r in p.runs:
                r.text = r.text.replace(
                    "The accuracy of the face and object detectors was not measured on a labeled examination dataset; "
                    "the detectors are standard pretrained models, and their error rates",
                    "Detection accuracy was measured on everyday images, not on webcam frames of examinations; the "
                    "detectors are standard pretrained models, and their error rates")
            assert "everyday images" in p.text, "limitations text not found"
        if p.text.startswith("··Measurements of judge") or "Measurements of judge correctness, detector latency" in p.text:
            for r in p.runs:
                r.text = r.text.replace("detector latency", "detector accuracy and latency")
    d.save(PAPER)
    print("added Table IX; de-duplication table is now Table X")


if __name__ == "__main__":
    main()
