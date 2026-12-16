"""Record labelled webcam frames for eval_detection.py.

    .venv/Scripts/python scripts/paper/capture_frames.py --out data/frames

Set up the scene, then press a key to save the current frame with its label:
  c  clean: one person, no phone       p  one person holding/showing a phone
  m  two or more people, no phone      b  two or more people and a phone
  a  nobody in view                    q  quit
Each key saves one frame and appends a row (file,phones,people) to labels.csv.
Vary lighting, distance, phone position (held up, on desk, at the ear) and backgrounds.
"""
import argparse
import csv
import time
from pathlib import Path

import cv2

LABELS = {"c": (0, 1), "p": (1, 1), "m": (0, 2), "b": (1, 2), "a": (0, 0)}

ap = argparse.ArgumentParser()
ap.add_argument("--out", default="data/frames")
ap.add_argument("--camera", type=int, default=0)
out = Path(ap.parse_args().out)
out.mkdir(parents=True, exist_ok=True)
labels = out / "labels.csv"
new = not labels.exists()
cam = cv2.VideoCapture(ap.parse_args().camera)
cam.set(cv2.CAP_PROP_FRAME_WIDTH, 640); cam.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
counts = {k: 0 for k in LABELS}
with open(labels, "a", newline="", encoding="utf8") as fh:
    w = csv.writer(fh)
    if new:
        w.writerow(["file", "phones", "people"])
    while True:
        ok, frame = cam.read()
        if not ok:
            raise SystemExit("camera not available")
        shown = frame.copy()
        cv2.putText(shown, "c clean  p phone  m multi  b both  a absent  q quit  " +
                    " ".join(f"{k}:{v}" for k, v in counts.items()), (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 0), 1)
        cv2.imshow("capture", shown)
        key = chr(cv2.waitKey(1) & 0xFF)
        if key == "q":
            break
        if key in LABELS:
            name = f"{key}_{int(time.time() * 1000)}.jpg"
            cv2.imwrite(str(out / name), frame, [cv2.IMWRITE_JPEG_QUALITY, 80])  # the exam page sends JPEG too
            w.writerow([name, *LABELS[key]]); fh.flush()
            counts[key] += 1
cam.release()
cv2.destroyAllWindows()
print("saved", counts, "->", labels)
