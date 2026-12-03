"""
crosswalk_synth.py - how well does the system FIND a crosswalk in the picture (engine/crosswalk_finder.py)?

Real crosswalk clips are scarce, so the answer comes in two parts:
  1. SYNTHETIC set (known answers): frames of real road videos (--videos, default A:/huli-kamote/evaluation-testing-videos, the
     pedestrian_lane folder left out) with a crosswalk painted on by the same
     code the overlays use (engine/crosswalk_overlay.py), at a random place, size, angle, view, number of bars, wear, then made hard on
     purpose: night, rain, blur, JPEG, vehicles standing on it. About one picture in seven gets no crosswalk (false-alarm check).
     Because we painted it, we know exactly where it is.
  2. REAL frames (optional, --real DIR): pictures from real clips with the crosswalk corners marked by hand, scored the same way.
     This is the part that proves it on real roads; the synthetic score only proves it finds crosswalks painted like ours.

A crosswalk counts as found when the finder's shape overlaps the true one by 50% or more (IoU >= 0.5, the same idea as mAP@50).

Run from the repo root (backend venv):
    hulikamote_backend/venv/Scripts/python.exe -m tools.benchmark.crosswalk_synth --count 300
    ... --real path/to/folder         folder with pictures + truth.json: {"picture.jpg": [[[x, y], [x, y], [x, y], [x, y]], ...], ...}
    ... --keep 40                     also keep 40 pictures with the truth (green) and what was found (red) drawn on, to look at

Writes benchmarks/reports/crosswalk_<time>.md + .json; the pictures go to training_lab/datasets/crosswalk_synth/ (replaced each run).
"""
import argparse
import json
import random
import shutil
import sys
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "hulikamote_backend"))

from engine import crosswalk_finder, crosswalk_overlay          # noqa: E402

SIZE = (1280, 720)
OUT = REPO / "training_lab" / "datasets" / "crosswalk_synth"
REPORTS = REPO / "benchmarks" / "reports"
IOU_OK = 0.5
EMPTY_SHARE = 1 / 7


VIDEOS = Path("A:/huli-kamote/evaluation-testing-videos")
SKIP_FOLDERS = ("pedestrian",)          # clips that may hold REAL crosswalks: not used as empty backgrounds (they are for --real)


def split_videos(folder: Path, part: str) -> list[str]:
    """The road videos of `folder` (recursive). part = "test" (every 4th video: ONLY for scoring), "train" (the rest: for the model's
    training pictures) or "all". The model never sees a test video, so its score is on roads it was not trained on."""
    videos = sorted(str(v) for v in folder.rglob("*.mp4") if not any(k in str(v).lower() for k in SKIP_FOLDERS))
    if part == "test":
        return videos[::4]
    if part == "train":
        return [v for i, v in enumerate(videos) if i % 4]
    return videos


def backgrounds(rng: random.Random, folder: Path, count: int, part: str = "test") -> list[tuple[str, int]]:
    """(video, frame number) pairs spread over the road videos in `folder` (see split_videos). Real CCTV-like road pictures: the dataset
    photos are augmented (turned, flipped) and are not used."""
    videos = split_videos(folder, part)
    if not videos:
        raise SystemExit(f"No road videos in {folder} (use --videos)")
    picks = []
    for v in videos:
        cap = cv2.VideoCapture(v)
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        cap.release()
        if n > 0:
            picks += [(v, int(n * k / 41)) for k in range(1, 41)]        # 40 spread-out frames per video
    rng.shuffle(picks)
    if not picks:
        raise SystemExit(f"No readable videos in {folder}")
    return [picks[i % len(picks)] for i in range(count)]


def frames_in_order(picks: list[tuple[str, int]], size: tuple = SIZE):
    """Yields (pick number, frame shrunk to `size`) for every pick, opening each video ONCE and reading its frames in order (opening a
    4K video thousands of times ran this laptop out of memory). Unreadable frames are skipped."""
    cv2.setNumThreads(1)
    by_video: dict[str, list[tuple[int, int]]] = {}
    for n, (video, index) in enumerate(picks):
        by_video.setdefault(video, []).append((index, n))
    for video, wanted in by_video.items():
        cap = cv2.VideoCapture(video)
        try:
            for index, n in sorted(wanted):
                cap.set(cv2.CAP_PROP_POS_FRAMES, index)
                ok, frame = cap.read()
                if ok and frame is not None:
                    small = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
                    del frame
                    yield n, small
        finally:
            cap.release()


def read_frame(video: str, index: int):
    cap = cv2.VideoCapture(video)
    cap.set(cv2.CAP_PROP_POS_FRAMES, index)
    ok, frame = cap.read()
    cap.release()
    return frame if ok else None


def paint_crosswalk(frame: np.ndarray, rng: random.Random) -> tuple[list, dict]:
    """Paints one crosswalk, fully inside the picture; returns (its four corners in pixels, how it was made)."""
    h, w = frame.shape[:2]
    sx, sy = w / crosswalk_overlay.REF[0], h / crosswalk_overlay.REF[1]
    for _ in range(12):
        look = {"x": rng.uniform(0.2, 0.8) * crosswalk_overlay.REF[0], "y": rng.uniform(0.45, 0.88) * crosswalk_overlay.REF[1],
                "scale": rng.uniform(0.4, 2.0), "depth": rng.uniform(0.5, 1.6), "angle": rng.uniform(-25, 25),
                "slant": rng.uniform(0, 60), "stripes": rng.randint(4, 12), "wear": rng.choice([0, 0, 0.2, 0.4, 0.6, 0.9])}
        look = {**look, **crosswalk_overlay.look_of(look)}
        poly = [[x * sx, y * sy] for x, y in crosswalk_overlay.polygon(look)]
        if all(2 <= x <= w - 3 and 2 <= y <= h - 3 for x, y in poly):
            break
    else:
        look["scale"] = 0.4
        poly = [[min(max(x * sx, 2), w - 3), min(max(y * sy, 2), h - 3)] for x, y in crosswalk_overlay.polygon(look)]
    realistic = rng.random() < 0.8
    crosswalk_overlay.draw(frame, poly, look, realistic)
    area = abs(cv2.contourArea(np.array(poly, np.float32))) / float(w * h)
    return poly, {"stripes": look["stripes"], "wear": look["wear"], "slant": look["slant"], "area": area, "realistic": realistic}


def park_vehicles(frame: np.ndarray, poly: list, rng: random.Random) -> float:
    """Puts 0-3 vehicle-like blocks on the crosswalk; returns the share of the crosswalk they cover."""
    h, w = frame.shape[:2]
    zone = np.zeros((h, w), np.uint8)
    cv2.fillPoly(zone, [np.int32(poly)], 1)
    covered = np.zeros((h, w), np.uint8)
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    for _ in range(rng.choice([0, 0, 0, 1, 1, 2, 3])):
        bw = rng.uniform(0.15, 0.35) * (max(xs) - min(xs))
        bh = bw * rng.uniform(0.5, 1.1)
        x0 = rng.uniform(min(xs), max(xs) - bw)
        y1 = rng.uniform(min(ys) + bh * 0.3, max(ys) + bh * 0.3)
        box = (int(x0), int(y1 - bh), int(x0 + bw), int(y1))
        colour = [rng.randint(10, 230) for _ in range(3)]
        cv2.rectangle(frame, box[:2], box[2:], colour, -1)
        cv2.rectangle(frame, (box[0], int(box[3] - bh * 0.35)), (box[2], box[3]), [int(c * 0.5) for c in colour], -1)   # darker lower body
        cv2.rectangle(covered, box[:2], box[2:], 1, -1)
    inside = int(zone.sum())
    return float((zone & covered).sum()) / inside if inside else 0.0


def make_hard(frame: np.ndarray, rng: random.Random) -> tuple[np.ndarray, dict]:
    """Night / rain / blur / noise / JPEG, each by chance; returns the picture and what was done."""
    out = frame.astype(np.float32)
    how = {"night": rng.random() < 0.25, "rain": rng.random() < 0.2, "blur": rng.random() < 0.35}
    if how["rain"]:
        h, w = frame.shape[:2]
        streaks = np.zeros((h, w), np.float32)
        for _ in range(rng.randint(300, 900)):
            x, y, ln = rng.randint(0, w - 1), rng.randint(0, h - 1), rng.randint(8, 25)
            cv2.line(streaks, (x, y), (x + rng.randint(-3, 3), y + ln), 1.0, 1)
        out = out * 0.8 + 35.0 + streaks[..., None] * 60.0               # duller, a grey veil, streaks
    if how["night"]:
        out = out * rng.uniform(0.25, 0.45)
    if how["blur"]:
        out = cv2.GaussianBlur(out, (0, 0), rng.uniform(1.0, 2.5))
    out += np.random.default_rng(rng.randrange(1 << 30)).normal(0, rng.uniform(1, 6) * (2 if how["night"] else 1), out.shape)
    out = np.clip(out, 0, 255).astype(np.uint8)
    ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, rng.randint(55, 92)])
    return (cv2.imdecode(buf, cv2.IMREAD_COLOR) if ok else out), how


def score_picture(found: list, truth: list) -> dict:
    """Greedy one-to-one matching by overlap. Returns hits (with IoU), misses and false alarms."""
    pairs = sorted(((crosswalk_finder.polygon_iou(f["polygon"], t), i, j) for i, f in enumerate(found) for j, t in enumerate(truth)),
                   reverse=True)
    used_f, used_t, ious = set(), set(), []
    for iou, i, j in pairs:
        if iou < IOU_OK or i in used_f or j in used_t:
            continue
        used_f.add(i)
        used_t.add(j)
        ious.append(iou)
    return {"hits": len(ious), "ious": ious, "missed": len(truth) - len(used_t), "false": len(found) - len(used_f)}


def summary(rows: list) -> dict:
    hits = sum(r["hits"] for r in rows)
    truth = sum(r["hits"] + r["missed"] for r in rows)
    false = sum(r["false"] for r in rows)
    ious = [v for r in rows for v in r["ious"]]
    empty = [r for r in rows if r["hits"] + r["missed"] == 0]
    return {"pictures": len(rows), "crosswalks": truth, "found": hits, "missed": truth - hits, "false_alarms": false,
            "recall": hits / truth if truth else None, "precision": hits / (hits + false) if hits + false else None,
            "mean_iou": float(np.mean(ious)) if ious else None,
            "false_alarm_pictures_without_crosswalk": sum(1 for r in empty if r["false"]), "pictures_without_crosswalk": len(empty)}


def buckets(row: dict) -> list[str]:
    if row.get("truth_n", 0) == 0:
        return ["no crosswalk painted"]
    how, look = row["how"], row["look"]
    out = ["night" if how["night"] else "day", "rain" if how["rain"] else "dry", "blurred" if how["blur"] else "sharp",
           "worn paint" if look["wear"] >= 0.4 else "fresh paint", "small / far" if look["area"] < 0.02 else "big / near",
           "vehicles on it" if row["covered"] > 0.05 else "clear", "flat white" if not look["realistic"] else "filmed look",
           "steep view" if look["slant"] > 40 else "low view"]
    return out


def pct(v) -> str:
    return "-" if v is None else f"{100 * v:.0f}%"


def write_report(syn: dict, by: dict, real: dict | None, args, seconds: float) -> Path:
    REPORTS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = REPORTS / f"crosswalk_{args.finder_used}_{stamp}"
    lines = [f"# Crosswalk finder report ({stamp})", "",
             f"Finder: engine/crosswalk_finder.py, method **{args.finder_used}**. Found = overlap with the true shape >= {IOU_OK:.0%}.",
             f"Synthetic set: {syn['pictures']} pictures from the TEST videos (every 4th video of {args.videos}; the model never trains on them), "
             f"seed {args.seed}, made in {seconds:.0f} s.", "",
             "## Synthetic (known answers)", "",
             "| | crosswalks | found | missed | false alarms | recall | precision | mean overlap |", "|---|---|---|---|---|---|---|---|",
             f"| all | {syn['crosswalks']} | {syn['found']} | {syn['missed']} | {syn['false_alarms']} | {pct(syn['recall'])} | "
             f"{pct(syn['precision'])} | {pct(syn['mean_iou'])} |"]
    for name in sorted(by):
        s = by[name]
        lines.append(f"| {name} | {s['crosswalks']} | {s['found']} | {s['missed']} | {s['false_alarms']} | {pct(s['recall'])} | "
                     f"{pct(s['precision'])} | {pct(s['mean_iou'])} |")
    lines += ["", f"Pictures with NO painted crosswalk that still got a false alarm: {syn['false_alarm_pictures_without_crosswalk']} of "
              f"{syn['pictures_without_crosswalk']}. (A background picture may hold a REAL crosswalk; it then counts as a false alarm here.)", ""]
    if real:
        lines += ["## Real frames (hand-marked)", "", "| crosswalks | found | missed | false alarms | recall | precision | mean overlap |",
                  "|---|---|---|---|---|---|---|",
                  f"| {real['crosswalks']} | {real['found']} | {real['missed']} | {real['false_alarms']} | {pct(real['recall'])} | "
                  f"{pct(real['precision'])} | {pct(real['mean_iou'])} |", ""]
    else:
        lines += ["## Real frames", "", "Not scored yet (no --real folder). The synthetic score only shows the finder finds crosswalks painted like",
                  "the overlays. Mark 20-50 real crosswalk frames and run again with --real to back the claim.", ""]
    lines += ["## What this does NOT show", "", "- A crosswalk found in one picture is not yet a zone: detect mode also needs it found again in "
              f"{crosswalk_finder.CONFIRM} of {crosswalk_finder.KEEP_LOOKS} looks.",
              "- The vehicles here are flat blocks, not real cars; real traffic can hide more of the paint."]
    base.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    base.with_suffix(".json").write_text(json.dumps({"finder": args.finder_used, "synthetic": syn, "by_condition": by, "real": real, "seed": args.seed}, indent=2),
                                         encoding="utf-8")
    return base.with_suffix(".md")


def score_real(folder: Path) -> dict:
    truth = json.loads((folder / "truth.json").read_text(encoding="utf-8"))
    rows = []
    for name, polys in truth.items():
        img = cv2.imread(str(folder / name))
        if img is None:
            print(f"[skip] cannot read {name}")
            continue
        rows.append(score_picture(crosswalk_finder.find(img), polys))
    return summary(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--count", type=int, default=300)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--keep", type=int, default=30, help="pictures to keep with truth and result drawn on")
    ap.add_argument("--real", type=Path, default=None, help="folder with hand-marked real frames + truth.json")
    ap.add_argument("--videos", type=Path, default=VIDEOS, help="folder of road videos for the backgrounds")
    ap.add_argument("--finder", choices=["auto", "model", "classic"], default="auto",
                    help="auto = the model when models/Crosswalk Models/crosswalk_detector.onnx exists, else classic")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    files = backgrounds(rng, args.videos, args.count, "test")
    finder = {"model": lambda f: crosswalk_finder.find_with_model(f, crosswalk_finder._model()),
              "classic": crosswalk_finder.find_classic}.get(args.finder, crosswalk_finder.find)
    if args.finder == "model" and crosswalk_finder._model() is None:
        raise SystemExit(f"No crosswalk model at {crosswalk_finder.MODEL_PATH}")
    args.finder_used = crosswalk_finder.method() if args.finder == "auto" else args.finder
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "images").mkdir(parents=True)
    rows, truth_all, t0 = [], {}, time.time()
    for i, frame in frames_in_order(files, SIZE):
        truth, look, covered = [], {}, 0.0
        if rng.random() >= EMPTY_SHARE:
            poly, look = paint_crosswalk(frame, rng)
            covered = park_vehicles(frame, poly, rng)
            truth = [poly]
        frame, how = make_hard(frame, rng)
        found = finder(frame)
        row = {**score_picture(found, truth), "truth_n": len(truth), "how": how, "look": look, "covered": covered}
        rows.append(row)
        name = f"cw_{i:05d}.jpg"
        truth_all[name] = [[[round(x, 1), round(y, 1)] for x, y in p] for p in truth]
        if i < args.keep:
            view = frame.copy()
            for p in truth:
                cv2.polylines(view, [np.int32(p)], True, (0, 220, 0), 2)
            for f in found:
                cv2.polylines(view, [np.int32(f["polygon"])], True, (0, 0, 255), 2)
            cv2.imwrite(str(OUT / "images" / name), view, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if (i + 1) % 50 == 0:
            print(f"[{i + 1}/{args.count}] recall so far {pct(summary(rows)['recall'])}")
    (OUT / "truth.json").write_text(json.dumps(truth_all), encoding="utf-8")
    groups = defaultdict(list)
    for r in rows:
        for b in buckets(r):
            groups[b].append(r)
    by = {k: summary(v) for k, v in groups.items()}
    real = score_real(args.real) if args.real else None
    report = write_report(summary(rows), by, real, args, time.time() - t0)
    s = summary(rows)
    print(f"[done] recall {pct(s['recall'])}, precision {pct(s['precision'])}, mean overlap {pct(s['mean_iou'])} -> {report}")


if __name__ == "__main__":
    main()
