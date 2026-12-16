"""Evaluate the webcam detector (YOLO11n, same thresholds and rules as ComputerVisionService).

Two modes (run from the repo root):

  Accuracy on a labelled set of frames:
    .venv/Scripts/python scripts/paper/eval_detection.py accuracy --frames data/frames
  `data/frames/labels.csv` has columns: file,phones,people  (counts visible in the frame).
  scripts/paper/capture_frames.py writes that layout from a webcam.

  CPU latency per frame:
    .venv/Scripts/python scripts/paper/eval_detection.py latency [--runs 200]
"""
import argparse
import csv
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.computer_vision import COCO_CELL_PHONE, COCO_PERSON, computer_vision_service as cvs  # noqa: E402


def model():
    m = cvs._get_model()
    if m is None:
        sys.exit(f"YOLO unavailable: {cvs._model_error} (pip install -r backend/requirements-ai.txt)")
    return m


def raw_detections(m, image):
    """Every person/phone box at conf >= 0.1, so thresholds can be applied afterwards."""
    pred = m.predict(image, verbose=False, classes=[COCO_PERSON, COCO_CELL_PHONE], conf=0.1)[0]
    return [(int(b.cls.item()), float(b.conf.item())) for b in pred.boxes]


def signals(dets, phone_t, person_t):
    """The rules of ComputerVisionService._analyze_with_yolo."""
    people = sum(1 for c, s in dets if c == COCO_PERSON and s >= person_t)
    phones = sum(1 for c, s in dets if c == COCO_CELL_PHONE and s >= phone_t)
    return {"PHONE_DETECTED": phones > 0, "MULTIPLE_FACES": people > 1, "FACE_NOT_DETECTED": people == 0}


def truth(phones, people):
    return {"PHONE_DETECTED": phones > 0, "MULTIPLE_FACES": people > 1, "FACE_NOT_DETECTED": people == 0}


def prf(pairs):
    tp = sum(p and t for p, t in pairs); fp = sum(p and not t for p, t in pairs)
    fn = sum(t and not p for p, t in pairs); tn = sum(not p and not t for p, t in pairs)
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else float("nan")
    return tp, fp, fn, tn, prec, rec, f1


def accuracy(frames_dir):
    import cv2
    m = model()
    rows = list(csv.DictReader(open(Path(frames_dir) / "labels.csv", encoding="utf8")))
    data = []
    for r in rows:
        img = cv2.imread(str(Path(frames_dir) / r["file"]))
        if img is None:
            print("unreadable:", r["file"]); continue
        data.append((raw_detections(m, img), truth(int(r["phones"]), int(r["people"]))))
    print(f"frames {len(data)}  (phone {sum(t['PHONE_DETECTED'] for _, t in data)}, "
          f"multiple people {sum(t['MULTIPLE_FACES'] for _, t in data)}, nobody {sum(t['FACE_NOT_DETECTED'] for _, t in data)})")
    print(f"\nAt the deployed thresholds (phone {cvs.phone_threshold}, person {cvs.person_threshold}):")
    print(f"{'signal':18} {'TP':>4} {'FP':>4} {'FN':>4} {'TN':>4} {'prec':>6} {'recall':>6} {'F1':>6}")
    for sig in ("PHONE_DETECTED", "MULTIPLE_FACES", "FACE_NOT_DETECTED"):
        tp, fp, fn, tn, p, r, f = prf([(signals(d, cvs.phone_threshold, cvs.person_threshold)[sig], t[sig]) for d, t in data])
        print(f"{sig:18} {tp:>4} {fp:>4} {fn:>4} {tn:>4} {p:>6.3f} {r:>6.3f} {f:>6.3f}")
    clean = [d for d, t in data if not any(t.values())]
    if clean:
        flagged = sum(any(signals(d, cvs.phone_threshold, cvs.person_threshold).values()) for d in clean)
        print(f"\nclean frames wrongly flagged: {flagged}/{len(clean)} ({flagged / len(clean):.1%})")
    print("\nPhone threshold sweep:  thr  prec  recall  F1")
    for thr in (0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75):
        *_, p, r, f = prf([(signals(d, thr, cvs.person_threshold)["PHONE_DETECTED"], t["PHONE_DETECTED"]) for d, t in data])
        print(f"  {thr:.2f}  {p:.3f}  {r:.3f}  {f:.3f}")


def latency(runs):
    import cv2
    import numpy as np
    import torch
    from ultralytics.utils import ASSETS
    m = model()
    images = [cv2.resize(cv2.imread(str(ASSETS / n)), (640, 480)) for n in ("bus.jpg", "zidane.jpg")]
    for _ in range(5):  # warm-up, as warm_up() does at start-up
        m.predict(images[0], verbose=False, classes=[COCO_PERSON, COCO_CELL_PHONE])
    times = []
    for i in range(runs):
        t0 = time.perf_counter()
        m.predict(images[i % 2], verbose=False, classes=[COCO_PERSON, COCO_CELL_PHONE])
        times.append((time.perf_counter() - t0) * 1000)
    times.sort()
    p95 = times[int(0.95 * (len(times) - 1))]
    print(f"640x480 frames, {runs} runs, torch {torch.__version__}, {torch.get_num_threads()} threads")
    print(f"mean {statistics.mean(times):.1f} ms  median {statistics.median(times):.1f} ms  p95 {p95:.1f} ms  max {times[-1]:.1f} ms")
    print(f"frames/s on one process: {1000 / statistics.mean(times):.1f}  "
          f"-> candidates per process at 1 frame / 10 s: {int(10_000 / statistics.mean(times))}")
    _ = np  # imported for cv2 arrays


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    a = sub.add_parser("accuracy"); a.add_argument("--frames", required=True)
    l = sub.add_parser("latency"); l.add_argument("--runs", type=int, default=200)
    args = ap.parse_args()
    accuracy(args.frames) if args.mode == "accuracy" else latency(args.runs)
