"""Add the weight-sensitivity result (weight_sensitivity.py) and an Ethics and Privacy section to the paper.

Run once: .venv/Scripts/python scripts/paper/add_ethics.py  (needs python-docx)
New: V-G "Sensitivity to the Risk Weights" (Discussion becomes V-H) and section VI "Ethics and Privacy"
(Limitations becomes VII, Conclusion VIII). Every privacy claim was checked against the code:
readiness page consent, interviews.py consent + audit log, proctoring.py stores a frame only for a new
signal, storage_service.py signed 15-min links, compliance.py appeals by a different reviewer,
admin_settings.py retention (stored, not enforced), ai_grading.py (Gemini, only when configured).
"""
import copy
from pathlib import Path

import docx
from docx.text.paragraph import Paragraph

PAPER = Path(__file__).resolve().parents[2] / "docs/paper/ExamSentinel_IEEE_Paper.docx"

SENSITIVITY = (
    "The weights are set by judgment, so the de-duplicated sessions of Table X were replayed with every weight "
    "drawn independently between 75% and 125% of its value (10,000 trials), and with each weight alone changed "
    "by ±25%. S1, S4 and S5 kept their tier in every trial, and S3 always stayed at or above MEDIUM, so it "
    "always reached a reviewer. The fragile case is S2, whose score of 16 lies just above the MEDIUM threshold "
    "of 15: in 35% of the trials, and whenever the phone weight alone fell by 25%, it dropped to LOW and opened "
    "no review case. Decisions far from a threshold are therefore robust; scores near a threshold are where "
    "calibration on recorded sessions would matter most.")

ETHICS = [
    "Automated proctoring raises concerns about surveillance, consent and unequal error rates [5], [6]. The "
    "controls below are those present in the code. Consent: the readiness page states what is monitored and "
    "the examination cannot start until the candidate accepts; a live interview is not recorded until the "
    "candidate grants recording consent, which is written to the audit log with the notice version. "
    "Minimization: face counting runs in the browser and sends only counts; a webcam frame sent to the server "
    "is analyzed in memory and stored only when it records a new signal, so a session keeps a few images rather "
    "than a recording; interview audio is transcribed on the platform's own server. Access: evidence is kept in "
    "a private bucket or on the institution's server and is reached only through signed links that expire after "
    "15 minutes, issued to administrators, proctors and reviewers, whose decisions are written to the audit log. "
    "Contestability: no score penalizes a candidate by itself, and an appeal must be resolved by a reviewer "
    "other than the one who decided the case.",
    "Three gaps remain. Examination consent is checked in the browser but not yet stored on the server, although "
    "the consent interface supports it. The evidence retention period can be configured (30 days by default), "
    "but deletion is not yet automated. The detectors' error rates have not been compared across skin tones, "
    "lighting and cameras; Section V-E shows that missed and false detections occur, which is why every "
    "detection reaches a person. If an operator enables AI-assisted grading with an external language-model "
    "provider, answers are sent to that provider, and institutions must disclose this.",
]


def set_text(par, text):
    par.runs[0].text = text
    for r in par.runs[1:]:
        r.text = ""


def clone_after(anchor_el, template, parent, text):
    el = copy.deepcopy(template._p)
    anchor_el.addnext(el)
    p = Paragraph(el, parent)
    set_text(p, text)
    return p


def main():
    d = docx.Document(PAPER)
    P = d.paragraphs
    assert not any(p.text == "G. Sensitivity to the Risk Weights" for p in P), "already added"
    find = lambda t: next(p for p in P if p.text == t)
    disc = find("G. Discussion")
    disc_body = P[P.index(disc) + 1]
    note = next(p for p in P if p.text.startswith("In Table X, n is"))
    lim, concl = find("VI. Limitations and Future Work"), find("VII. Conclusion")
    parent = disc._parent

    # V-G sensitivity before the discussion; discussion becomes V-H
    h = clone_after(note._p, disc, parent, "G. Sensitivity to the Risk Weights")
    clone_after(h._p, disc_body, parent, SENSITIVITY)
    set_text(disc, "H. Discussion")

    # VI Ethics and Privacy before the limitations (keep the heading's small-caps run layout)
    eth = copy.deepcopy(lim._p)
    lim._p.addprevious(eth)
    eth = Paragraph(eth, parent)
    eth.runs[0].text, eth.runs[1].text = "VI. ", "Ethics and Privacy"
    for r in eth.runs[2:]:
        r.text = ""
    anchor = eth._p
    for text in ETHICS:
        anchor = clone_after(anchor, disc_body, parent, text)._p
    lim.runs[0].text, concl.runs[0].text = "VII. ", "VIII. "

    for p in P:
        if p.text.startswith("The rest of this paper is organized"):
            set_text(p, p.text.replace(
                "Section VI states the limitations and future work, and Section VII concludes the paper.",
                "Section VI discusses ethics and privacy, Section VII states the limitations and future work, "
                "and Section VIII concludes the paper."))
        if "token-based fingerprinting" in p.text and "(Section VI)" in p.text:
            for r in p.runs:
                r.text = r.text.replace("(Section VI)", "(Section VII)")
        if p.text.startswith("This study has several limitations."):
            for r in p.runs:
                r.text = r.text.replace("The risk weights are set by expert judgment, not learned.",
                                        "The risk weights are set by expert judgment, not learned (Section V-G).")
    # italic symbols in the Table X note
    text = note.text
    assert text.startswith("In Table X, n is the number of recorded events, S the risk score")
    set_text(note, "In Table X, ")
    fmt = note.runs[0]
    for piece, italic in (("n", True), (" is the number of recorded events, ", False), ("S", True),
                          (text[len("In Table X, n is the number of recorded events, S"):], False)):
        r = copy.deepcopy(fmt._r)
        note._p.append(r)
        run = note.runs[-1]
        run.text, run.italic = piece, italic
    assert note.text == text
    d.save(PAPER)
    print("added V-G and VI; renumbered")


if __name__ == "__main__":
    main()
