"""Build a labelled frame set from COCO val2017 for eval_detection.py accuracy (no webcam needed).

  1. Download http://images.cocodataset.org/annotations/annotations_trainval2017.zip and unzip it.
  2. .venv/Scripts/python scripts/paper/coco_subset.py --ann annotations/instances_val2017.json --out data/coco_frames
  3. .venv/Scripts/python scripts/paper/eval_detection.py accuracy --frames data/coco_frames

val2017 is held out from YOLO11n's training set. To keep ground truth unambiguous, an image is used only if it
has no crowd regions, every person box covers at least MIN_AREA of the image and every phone box at least
PHONE_MIN_AREA (about 25x25 px at 640x480; phones are small): a background
person of a few pixels is neither something a proctor cares about nor a fair miss. The images are everyday
scenes, not exam webcams, so the result is a best case for the detector.
"""
import argparse
import csv
import json
import random
import urllib.request
from collections import defaultdict
from pathlib import Path

PERSON, PHONE = 1, 77  # COCO category ids (not the YOLO class indices)
MIN_AREA = 0.005
PHONE_MIN_AREA = 0.002
# bucket -> (phones?, people range, how many images)
BUCKETS = {
    "clean": (False, (1, 1), 80),
    "phone": (True, (1, 1), 80),
    "multiple": (False, (2, 4), 60),
    "both": (True, (2, 4), 30),
    "absent": (False, (0, 0), 50),
}


def main(ann, out, seed):
    data = json.load(open(ann, encoding="utf8"))
    images = {im["id"]: im for im in data["images"]}
    boxes = defaultdict(list)
    for a in data["annotations"]:
        if a["category_id"] in (PERSON, PHONE):
            boxes[a["image_id"]].append(a)
    pools = defaultdict(list)
    for iid, im in images.items():
        anns = boxes[iid]
        if any(a["iscrowd"] or a["area"] < (PHONE_MIN_AREA if a["category_id"] == PHONE else MIN_AREA) * im["width"] * im["height"]
               for a in anns):
            continue
        people = sum(a["category_id"] == PERSON for a in anns)
        phones = sum(a["category_id"] == PHONE for a in anns)
        for name, (has_phone, (lo, hi), _) in BUCKETS.items():
            if (phones > 0) == has_phone and lo <= people <= hi:
                pools[name].append((im["file_name"], phones, people))
    rng = random.Random(seed)
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, (*_, n) in BUCKETS.items():
        pick = sorted(rng.sample(sorted(pools[name]), min(n, len(pools[name]))))
        print(f"{name:9} pool {len(pools[name]):5}  picked {len(pick)}")
        rows += pick
    for i, (fn, _, _) in enumerate(rows):
        dest = out / fn
        if not dest.exists():
            urllib.request.urlretrieve(f"http://images.cocodataset.org/val2017/{fn}", dest)
        if i % 50 == 0:
            print(f"downloaded {i}/{len(rows)}")
    with open(out / "labels.csv", "w", newline="", encoding="utf8") as f:
        w = csv.writer(f); w.writerow(["file", "phones", "people"]); w.writerows(rows)
    assert len(rows) == len({r[0] for r in rows}), "an image fell into two buckets"
    print(f"{len(rows)} images -> {out / 'labels.csv'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ann", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    main(a.ann, a.out, a.seed)
