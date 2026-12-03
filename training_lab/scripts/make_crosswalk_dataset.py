"""
make_crosswalk_dataset.py - training pictures for the crosswalk model (engine/crosswalk_finder.py, MODEL), made by painting crosswalks on
frames of real road videos with the same code the overlays use (engine/crosswalk_overlay.py).

    python scripts/make_crosswalk_dataset.py [--count 3000] [--seed 7]          (run from training_lab/, backend venv)

Backgrounds: only the TRAIN videos (tools/benchmark/crosswalk_synth.split_videos: 3 of every 4 road videos). The other videos are kept for
the benchmark, so the model is scored on roads it never saw.
Each picture: one crosswalk (random place, size, angle, view, bars, wear), 0-3 vehicle-like blocks on it, then night / rain / blur / JPEG
by chance. About one picture in seven has no crosswalk (so the model learns to say nothing).

Labels: YOLO pose, one class "crosswalk", box + 4 corners (far-left, far-right, near-right, near-left), flip_idx [1, 0, 3, 2].
Writes datasets/crosswalk_detector/{images,labels}/{train,val} + data.yaml (85 / 15). It replaces what a former run wrote here.

WHAT THIS IS NOT: real crosswalks. A model trained only on this finds crosswalks painted like ours; add hand-marked real frames to the
same folders to make it trustworthy on real roads.
"""
import argparse
import random
import shutil
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "hulikamote_backend"))

from tools.benchmark import crosswalk_synth as synth          # noqa: E402

OUT = ROOT / "datasets" / "crosswalk_detector"
SIZE = (1280, 720)


def label_line(poly: list, w: int, h: int) -> str:
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    x0, y0, x1, y1 = max(0, min(xs)), max(0, min(ys)), min(w, max(xs)), min(h, max(ys))
    parts = [0, (x0 + x1) / 2 / w, (y0 + y1) / 2 / h, (x1 - x0) / w, (y1 - y0) / h]
    for x, y in poly:
        parts += [min(max(x / w, 0.0), 1.0), min(max(y / h, 0.0), 1.0), 2]
    return " ".join(f"{v:.6f}" if isinstance(v, float) else str(v) for v in parts)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--count", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--videos", type=Path, default=synth.VIDEOS)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    picks = synth.backgrounds(rng, args.videos, args.count, "train")
    if OUT.exists():
        shutil.rmtree(OUT)
    for split in ("train", "val"):
        (OUT / "images" / split).mkdir(parents=True)
        (OUT / "labels" / split).mkdir(parents=True)
    made = with_cw = 0
    for i, frame in synth.frames_in_order(picks, SIZE):
        lines = []
        if rng.random() >= synth.EMPTY_SHARE:
            poly, _look = synth.paint_crosswalk(frame, rng)
            synth.park_vehicles(frame, poly, rng)
            lines.append(label_line(poly, *SIZE))
            with_cw += 1
        frame, _how = synth.make_hard(frame, rng)
        split = "val" if rng.random() < 0.15 else "train"
        stem = f"cw_{i:05d}"
        cv2.imwrite(str(OUT / "images" / split / f"{stem}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
        (OUT / "labels" / split / f"{stem}.txt").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        made += 1
        if made % 250 == 0:
            print(f"[{made}/{args.count}]")
    (OUT / "data.yaml").write_text(
        f"path: {OUT.as_posix()}\ntrain: images/train\nval: images/val\n"
        "kpt_shape: [4, 3]\nflip_idx: [1, 0, 3, 2]\nnames:\n  0: crosswalk\n", encoding="utf-8")
    print(f"[done] {made} pictures ({with_cw} with a crosswalk) -> {OUT}")


if __name__ == "__main__":
    main()
