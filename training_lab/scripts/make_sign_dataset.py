"""
make_sign_dataset.py - a first training set for the road-sign detector (Models > Road signs), made by painting the project's own signs
on real Philippine road pictures.

    python scripts/make_sign_dataset.py [--count 3000] [--seed 1]      (run from training_lab/)

Backgrounds: real street pictures of the vehicle dataset (datasets/primary_anchor/images, plate crops left out).
Signs: the same pictures the Live setup paints (engine/lane_signs.py, engine/overlay_objects.py): small and big, turned, on a pole or
tripod or on the ground, with a filmed look, then blur / noise / JPEG on the whole picture. The box is the sign's own pixels.
About one picture in eight has no sign at all (so the model learns to say nothing).

Writes datasets/sign_detector/{images,labels}/{train,val} and data.yaml (80 / 20). It replaces what a former run wrote here.

WHAT THIS IS NOT: real signs. A detector trained only on this finds signs drawn like ours (the ones the Live setup paints), and may miss
real boards on a real street. Add real pictures of bus / PUV / motorcycle lane boards from your cameras to the same folders and
train again. See datasets/SIGN_REFERENCES.md.
"""
import argparse
import glob
import random
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT.parent / "hulikamote_backend"))

from engine import lane_signs, overlay_objects          # noqa: E402

# class order = the names written to data.yaml = the names engine/sign_finder.py reads
CLASSES = ["bus_only", "puv_only", "motorcycle_only", "bicycle_only", "no_motorcycles", "no_trucks", "no_tricycles", "no_left_turn", "no_right_turn", "no_u_turn",
           "no_loading", "no_parking"]
# a class drawn by overlay_objects under another name (its KINDS key)
OVERLAY_KIND = {"no_parking": "sign"}
OUT = ROOT / "datasets" / "sign_detector"
SIZE = 640
MIN_SIDE = 12                      # a sign smaller than this (pixels) is not worth a label


def backgrounds(limit: int, rng: random.Random) -> list[str]:
    files = [f for f in glob.glob(str(ROOT / "datasets" / "primary_anchor" / "images" / "*" / "*.jpg"))
             if "plate" not in Path(f).name.lower()]
    if not files:
        raise SystemExit("No road pictures found in datasets/primary_anchor/images")
    rng.shuffle(files)
    return files[:limit]


def draw(frame: np.ndarray, cls: str, at: tuple, scale: float, angle: float, tilt: float, stand: str, realistic: bool) -> None:
    if cls in lane_signs.SIGNS:
        lane_signs.draw_sign(frame, at, cls, scale=scale, angle=angle, tilt=tilt, realistic=realistic, stand=stand)
    else:
        overlay_objects.draw_object(frame, at, OVERLAY_KIND.get(cls, cls), {"scale": scale, "angle": angle, "tilt": tilt, "stand": stand}, realistic)


def place(frame: np.ndarray, rng: random.Random) -> list[tuple]:
    """Paints 1 to 3 signs; returns [(class_index, x1, y1, x2, y2)] in pixels. A sign that does not fit the picture is left out."""
    h, w = frame.shape[:2]
    boxes = []
    for _ in range(rng.choice([1, 1, 2, 2, 3])):
        cls = rng.choice(CLASSES)
        edge = rng.random() < 0.6                                           # signs stand beside the road: mostly near the sides
        x = rng.uniform(0.04, 0.25) * w if edge and rng.random() < 0.5 else (rng.uniform(0.75, 0.96) * w if edge else rng.uniform(0.1, 0.9) * w)
        y = rng.uniform(0.25, 0.85) * h
        scale = rng.uniform(0.35, 1.8)
        angle = rng.uniform(-12, 12)
        tilt = rng.uniform(-35, 35)
        stand = rng.choice(["none", "post", "post", "tripod"])
        before = frame.copy()
        draw(frame, cls, (x, y), scale, angle, tilt, stand, rng.random() < 0.8)
        changed = cv2.absdiff(frame, before).max(axis=2) > 28
        ys, xs = np.where(changed)
        if len(xs) == 0:
            continue
        x1, y1, x2, y2 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        if x2 - x1 < MIN_SIDE or y2 - y1 < MIN_SIDE or x1 <= 1 or y1 <= 1 or x2 >= w - 1 or y2 >= h - 1:
            frame[:] = before                                                # off the picture or too small: undo it
            continue
        if any(not (x2 < b[1] or x1 > b[3] or y2 < b[2] or y1 > b[4]) for b in boxes):
            frame[:] = before                                                # it would cover another sign: undo it
            continue
        boxes.append((CLASSES.index(cls), x1, y1, x2, y2))
    return boxes


def finish(frame: np.ndarray, rng: random.Random) -> np.ndarray:
    """The picture as a camera gives it: a little blur, noise, brightness, and a JPEG squeeze."""
    out = frame.astype(np.float32)
    if rng.random() < 0.6:
        out = cv2.GaussianBlur(out, (0, 0), rng.uniform(0.4, 1.3))
    out = out * rng.uniform(0.75, 1.15) + rng.uniform(-12, 12)
    out += np.random.default_rng(rng.randrange(1 << 30)).normal(0, rng.uniform(0, 4), out.shape)
    out = np.clip(out, 0, 255).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, rng.randint(60, 95)])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR) if ok else out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--count", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    files = backgrounds(args.count, rng)
    if OUT.exists():
        shutil.rmtree(OUT)
    for split in ("train", "val"):
        (OUT / "images" / split).mkdir(parents=True)
        (OUT / "labels" / split).mkdir(parents=True)
    made = signs = 0
    for i, f in enumerate(files):
        frame = cv2.imread(f)
        if frame is None:
            continue
        frame = cv2.resize(frame, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
        boxes = [] if rng.random() < 0.125 else place(frame, rng)
        frame = finish(frame, rng)
        split = "val" if i % 5 == 4 else "train"
        stem = f"sign_{i:05d}"
        cv2.imwrite(str(OUT / "images" / split / f"{stem}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
        lines = [f"{c} {(x1 + x2) / 2 / SIZE:.6f} {(y1 + y2) / 2 / SIZE:.6f} {(x2 - x1) / SIZE:.6f} {(y2 - y1) / SIZE:.6f}" for c, x1, y1, x2, y2 in boxes]
        (OUT / "labels" / split / f"{stem}.txt").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        made += 1
        signs += len(boxes)
    names = "\n".join(f"  {i}: {n}" for i, n in enumerate(CLASSES))
    (OUT / "data.yaml").write_text(
        "# Road-sign detector (Models > Road signs). First set: the project's own signs painted on real Philippine road pictures\n"
        "# (training_lab/scripts/make_sign_dataset.py). Add real photos of signs to images/ + labels/ and train again.\n\n"
        f"path: datasets/sign_detector\ntrain: images/train\nval: images/val\n\nnc: {len(CLASSES)}\nnames:\n{names}\n", encoding="utf-8")
    print(f"{made} pictures, {signs} signs -> {OUT}")


if __name__ == "__main__":
    main()
