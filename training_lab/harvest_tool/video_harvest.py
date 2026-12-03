"""
video_harvest.py - "Harvest a video": videos in, batches of pictures to label out, for one or several models at once.

  1. the video is read in the background, in small batches, at random moments (a few seconds apart)
  2. the vehicle finder (the one the app runs first) looks at each moment
  3. for the chosen model the pictures are cut the way the app cuts them (plate / helmet / cabin / mirror: the vehicle crops;
     Vehicles: the whole moment), and the model's own guess is drawn on them
  4. every batch lands in the same queue the Labeller uses (task "folder_xxxxxxxx"), so the full-screen labelling page,
     the blur layer, "send each picture right away" and the export all work unchanged

The video is only read. Pictures are written inside harvest_inbox/video_pictures/<task>/. Nothing is a verdict: a person decides.

The pictures that are asked for first are the ones that look like what the model is short of (needs()): the rarest class of its
dataset. The order is otherwise random, so a person never labels twenty frames of the same car in a row.
"""
import hashlib
import json
from collections import Counter
import os
import random
import threading
import time
from pathlib import Path

import cv2

from .collect import SUGGEST_CONF, Detectors, suggest
from .config import FOCUS_MODELS, MODELS, Paths, base_model, class_names, dataset_class_ids, dataset_key, detector_class_ids, known_model
from .frames import CROPS_FOR, FRAME_CONF, INTENT, MIN_SIDE, VEHICLES, _crop, _name, anchor_boxes, anchor_names
from .store import FOLDER_SOURCE, Item, Store, make_id

BATCH_PICTURES = 30             # pictures of one model in one batch: the unit a person labels at a time (the last batch of a video can be smaller)
SPACING_S = 2.0                 # the moments are at least this far apart in the video
MAX_MOMENTS = 400               # a long video is thinned out: this many moments at most
MAX_PER_MOMENT = 3              # crops of one moment (the biggest vehicles first)
GOAL_PER_CLASS = 500            # pictures a class should have; needs() measures against it
GROUP_SECONDS = 20              # moments within the same window share a train/val side (near-identical pictures never split)
ANCHOR_CONF = 0.10              # the Vehicles picture: a low bar, so almost every vehicle gets a box to fix (a person deletes the wrong ones)
SAME_PLACE_IOU = 0.6            # a vehicle that sits in the same place in two moments is parked: it is asked once, not again and again
CROWDED = 0.25                  # a crop where another vehicle covers more than this of it shows two vehicles: left out
PRIORITY_NEEDED = 3             # a picture that looks like the rarest class is asked first
PRIORITY_OTHER = 5

# What each target cuts out of a moment. Vehicles = the whole picture; plates = every vehicle; helmet and side mirror = motorcycles
# (a tricycle is a motorcycle with a sidecar); cabin = cars, trucks (pickups too) and jeepneys.
CROPS = {**CROPS_FOR, "side_mirror": ("motorcycle", "tricycle"), "cabin_specialist": ("car", "truck", "pickup", "jeepney")}
MIN_CROP = {**MIN_SIDE, "side_mirror": 80}
REASON = {
    "primary_anchor": "A picture from your video. Box every vehicle and rider that should be found.",
    "plate_specialist": "A vehicle from your video. Is its plate visible? Box it, or press Nothing here.",
    "helmet_specialist": "A rider from your video. Box each rider: helmet on, or no helmet.",
    "cabin_specialist": "A vehicle from your video. Box what you can see inside.",
    "side_mirror": "A motorcycle from your video. Box each side mirror. No mirror: press No mirror.",
}


def video_task(video) -> str:
    """The name that ties the pictures of one video together (the same video gives the same task, so a second run adds to it)."""
    p = Path(video).resolve()
    try:
        stamp = f"{p.stat().st_size}"
    except OSError:
        stamp = ""
    return "folder_" + hashlib.sha1(f"video|{str(p).lower()}|{stamp}".encode("utf-8")).hexdigest()[:8]


def pictures_dir(paths: Paths, task: str) -> Path:
    return paths.inbox / "video_pictures" / task


def next_batch(paths: Paths, task: str, video_name: str) -> int:
    """The number of the next batch of this video (1, 2, 3 ...). Kept in a small file next to the pictures, so it survives a restart
    and a batch that was already sent never gives its number away again."""
    meta = pictures_dir(paths, task) / "meta.json"
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    n = int(data.get("batches", 0)) + 1
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps({"video": video_name, "batches": n}), encoding="utf-8")
    return n


def video_name(paths: Paths, batch_task: str) -> str:
    """The name of the video a batch came from ('' when unknown)."""
    try:
        data = json.loads((pictures_dir(paths, batch_task.rsplit("_b", 1)[0]) / "meta.json").read_text(encoding="utf-8"))
        return str(data.get("video", ""))
    except (OSError, ValueError):
        return ""


# ── what each model is short of ──
def _class_counts(paths: Paths, model: str) -> tuple[list[str], dict[int, int]]:
    """(class names, boxes per class number) of a model's dataset: every label file of train, val and test."""
    big = dataset_key(model)
    names = class_names(paths, big)
    counts: dict[int, int] = {}
    root = paths.datasets / big / "labels"
    for txt in root.rglob("*.txt") if root.is_dir() else ():
        try:
            for line in txt.read_text(encoding="utf-8").splitlines():
                head = line.split(" ", 1)[0]
                if head.isdigit():
                    counts[int(head)] = counts.get(int(head), 0) + 1
        except OSError:
            pass
    return names, counts


def needs(paths: Paths) -> list[dict]:
    """For each model: its classes with how many boxes the dataset has, and the rarest class (what a harvest should look for).
    The model that is shortest, compared with GOAL_PER_CLASS, comes first."""
    out = []
    for key in [*MODELS, *FOCUS_MODELS]:
        try:
            names, counts = _class_counts(paths, key)
        except Exception:
            continue
        ids = dataset_class_ids(paths, key)
        classes = [{"name": names[i], "count": counts.get(i, 0)} for i in ids]
        weakest = min(classes, key=lambda c: c["count"]) if classes else None
        short = max(0, GOAL_PER_CLASS - weakest["count"]) if weakest else 0
        spec = MODELS.get(key) or FOCUS_MODELS[key]
        out.append({"model": key, "title": spec["title"], "does": spec["does"], "classes": classes, "goal": GOAL_PER_CLASS,
                    "weakest": weakest["name"] if weakest else None, "short": short,
                    "need": (f"Needs {short} more {weakest['name'].replace('_', ' ')} pictures" if short else "Has enough pictures")
                    if weakest else ""})
    out.sort(key=lambda n: -n["short"])
    return out


def _boxes_for(model: str, paths: Paths, det, picture, finder, anchor: list[str]) -> list | None:
    """The model's own guess for one picture; None when no model is deployed (the picture then needs drawing from nothing)."""
    h, w = picture.shape[:2]
    if model == "primary_anchor":
        return anchor_boxes(finder.detect(picture, conf=ANCHOR_CONF, iou=0.6), finder.names, anchor, w, h)
    if det is None:
        return None
    if model in FOCUS_MODELS:
        ids = detector_class_ids(paths, model)
        return [[ids.index(d.cls), *d.yolo(w, h)[1:]] for d in det.detect(picture, conf=SUGGEST_CONF) if d.cls in ids]
    return suggest(det, picture, INTENT[model], w, h)


def _overlap(a: tuple, b: tuple) -> float:
    """Intersection over union of two boxes (x1, y1, x2, y2)."""
    iw = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    ih = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = iw * ih
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter + 1e-9)


def _covered(d, other) -> float:
    """How much of vehicle d's box another vehicle covers (0..1)."""
    iw = max(0.0, min(d.x2, other.x2) - max(d.x1, other.x1))
    ih = max(0.0, min(d.y2, other.y2) - max(d.y1, other.y1))
    return iw * ih / max(1e-9, (d.x2 - d.x1) * (d.y2 - d.y1))


class VideoHarvest:
    """One harvest at a time. start() it, poll status(), stop() it. The pictures go into the store as each batch finishes.
    One video can feed several models at once: the vehicle finder looks at each moment once, every chosen model gets its own pictures."""

    def __init__(self, paths: Paths, store: Store, detectors: Detectors | None = None):
        self.paths, self.store = paths, store
        self.detectors = detectors or Detectors(paths)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._s = self._blank()
        self._parked: list[tuple] = []                       # where vehicles were already asked about (normalised boxes)

    @staticmethod
    def _blank() -> dict:
        return {"state": "idle", "models": [], "task": None, "video": None, "videos": [], "moments": 0, "looked": 0, "pictures": 0,
                "batches": 0, "error": None, "percent": 0, "started": 0.0}

    def status(self) -> dict:
        with self._lock:
            s = dict(self._s)
            s["videos"] = [dict(v) for v in self._s["videos"]]
        s["running"] = s["state"] == "running"
        return s

    def stop(self) -> dict:
        """Stops a run that is going (after its moment). Called on a run that is over, it clears the finished run from the page."""
        with self._lock:
            over = self._s["state"] != "running"
            if over:
                self._s = self._blank()
        if not over:
            self._stop.set()
        return self.status()

    def start(self, models, videos) -> dict:
        """Reads [videos] (one path or a list) one after the other for [models]. Every video is cut into batches of pictures."""
        models = [models] if isinstance(models, str) else list(dict.fromkeys(models))
        if not models or not all(known_model(m) for m in models):
            raise KeyError(", ".join(map(str, models)) or "no model")
        paths = [Path(v) for v in ([videos] if isinstance(videos, (str, Path)) else list(videos))]
        paths = list(dict.fromkeys(paths))
        if not paths:
            raise ValueError("choose at least one video")
        for path in paths:
            if not path.is_file():
                raise ValueError(f"not a video file: {path}")
        with self._lock:
            if self._s["state"] == "running":
                raise ValueError("videos are being read: wait until they are done, or stop them first")
            self._stop.clear()
            self._s = {**self._blank(), "state": "running", "models": models, "started": time.time(),
                       "videos": [{"name": p.name, "state": "waiting", "percent": 0, "pictures": 0, "error": None} for p in paths]}
        self._thread = threading.Thread(target=self._run, args=(models, paths), daemon=True, name="video-harvest")
        self._thread.start()
        return self.status()

    def _set(self, **kw) -> None:
        with self._lock:
            self._s.update(kw)

    def _set_video(self, index: int, **kw) -> None:
        with self._lock:
            self._s["videos"][index].update(kw)

    # ── the work ──
    def _moments(self, total: int, fps: float) -> list[int]:
        """Frame numbers at least SPACING_S apart, thinned to MAX_MOMENTS, in random order (seeded by the video's length: a repeat
        run asks the same moments again, which the store ignores)."""
        step = max(1, int(round(SPACING_S * fps)))
        frames = list(range(int(fps), max(int(fps) + 1, total - int(fps)), step)) or [max(0, total // 2)]
        if len(frames) > MAX_MOMENTS:
            frames = [frames[round(i * (len(frames) - 1) / (MAX_MOMENTS - 1))] for i in range(MAX_MOMENTS)]
        random.Random(total).shuffle(frames)
        return frames

    def _run(self, models: list, videos: list) -> None:
        try:
            finder = self.detectors.get("primary_anchor")
            if finder is None:
                raise ValueError("No vehicle finder is deployed yet, so the video cannot be cut into pictures.")
            dets = {m: (None if m == "primary_anchor" else self.detectors.get(m)) for m in models}
            anchor = anchor_names(self.paths)
            weak = {m: self._weak_index(m) for m in models}
            made = 0
            for index, path in enumerate(videos):
                if self._stop.is_set():
                    break
                task = video_task(path)
                self._parked = []                              # a new video is a new scene
                self._set(task=task, video=path.name, moments=0, looked=0, percent=0)
                self._set_video(index, state="reading")
                try:
                    made += self._read(models, path, task, index, finder, dets, anchor, weak)
                    self._set_video(index, state="stopped" if self._stop.is_set() else "done",
                                    percent=self._s["videos"][index]["percent"] if self._stop.is_set() else 100)
                except Exception as e:                         # one bad video does not stop the others
                    self._set_video(index, state="failed", error=f"{type(e).__name__}: {e}")
            failed = [v for v in self._s["videos"] if v["state"] == "failed"]
            if self._stop.is_set():
                state = "stopped"
            elif failed and len(failed) == len(videos):
                state = "failed"
            else:
                state = "done"
            self._set(state=state, pictures=made, percent=100 if state == "done" else self._s["percent"],
                      error=failed[0]["error"] if state == "failed" else None)
        except Exception as e:                               # shown on the page, never crashes the helper
            self._set(state="failed", error=f"{type(e).__name__}: {e}")

    def _read(self, models, path: Path, task: str, index: int, finder, dets, anchor, weak) -> int:
        """One video: every ~BATCH_PICTURES pictures become a batch (its own task). Returns how many pictures were made."""
        cap = cv2.VideoCapture(str(path))
        try:
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            fps = fps if 1.0 < fps <= 120.0 else 25.0
            if not cap.isOpened() or total <= 0:
                raise ValueError("The video could not be opened.")
            moments = self._moments(total, fps)
            self._set(moments=len(moments))
            out_dir = pictures_dir(self.paths, task)
            out_dir.mkdir(parents=True, exist_ok=True)
            pending: list[Item] = []
            added = 0
            for frame_no in moments:
                if self._stop.is_set():
                    break
                cap.set(cv2.CAP_PROP_POS_FRAMES, min(total - 1, frame_no))
                ok, frame = cap.read()
                if ok and frame is not None:
                    pending += self._pictures(models, task, frame, frame_no, fps, finder, dets, anchor, weak, out_dir)
                looked = self._s["looked"] + 1
                percent = round(100 * looked / max(1, len(moments)))
                self._set(looked=looked, percent=percent)
                self._set_video(index, percent=percent)
                if max(Counter(it.model for it in pending).values(), default=0) >= BATCH_PICTURES:   # a batch is full when any model has its 30
                    added += self._flush(path, task, pending)
                    pending = []
                    self._set_video(index, pictures=added)
            if pending:                                        # the rest (also after Stop: the pictures made so far stay)
                added += self._flush(path, task, pending)
                self._set_video(index, pictures=added)
            return added
        finally:
            cap.release()

    def _flush(self, video: Path, task: str, items: list) -> int:
        """Puts one batch into the queue: its own task (<video task>_bNNN), so the person can label it on its own."""
        n = next_batch(self.paths, task, video.name)
        batch_task = f"{task}_b{n:03d}"
        for it in items:
            it.task_id = batch_task
        added = self.store.add_many(items)
        with self._lock:
            self._s["batches"] += 1 if added else 0
        return added

    def _weak_index(self, model: str) -> int | None:
        """The labelling class number of the model's rarest class (None when it has one class: nothing to favour)."""
        try:
            names, counts = _class_counts(self.paths, model)
            ids = dataset_class_ids(self.paths, model)
        except Exception:
            return None
        if len(ids) < 2:
            return None
        return min(range(len(ids)), key=lambda i: counts.get(ids[i], 0))

    def _pictures(self, models, task, frame, frame_no, fps, finder, dets, anchor, weak, out_dir) -> list[Item]:
        group = f"{task}:{int(frame_no / fps // GROUP_SECONDS)}"
        found = None                                           # the vehicle finder looks at a moment once, for every model
        fresh = None                                           # the vehicles worth a picture at this moment
        items = []
        for model in models:
            pieces: list[tuple[str, object]] = []              # (name part, picture)
            if model == "primary_anchor":
                pieces.append(("f", frame))
            else:
                found = found if found is not None else finder.detect(frame, conf=FRAME_CONF)
                if fresh is None:                              # decided once per moment, so every model sees the same vehicles
                    H, W = frame.shape[:2]
                    every = [d for d in found if _name(d, finder.names) in VEHICLES]
                    fresh = []
                    for d in sorted(every, key=lambda d: -(d.x2 - d.x1) * (d.y2 - d.y1)):
                        norm = (d.x1 / W, d.y1 / H, d.x2 / W, d.y2 / H)
                        if any(_overlap(norm, p) > SAME_PLACE_IOU for p in self._parked):
                            continue                           # parked (or stopped): already asked about at the same place
                        self._parked.append(norm)
                        if any(o is not d and _covered(d, o) > CROWDED for o in every):
                            continue                           # another vehicle sits in this crop: which one is meant?
                        fresh.append(d)
                taken = 0
                for v, d in enumerate(x for x in fresh if _name(x, finder.names) in CROPS[model]):
                    if taken >= MAX_PER_MOMENT:
                        break
                    crop = _crop(frame, d)
                    if crop.size and min(crop.shape[:2]) >= MIN_CROP[model]:
                        pieces.append((f"v{v}", crop))
                        taken += 1
            for part, picture in pieces:
                item_id = make_id("video", model, task, str(frame_no), part)
                if self.store.get(item_id) is not None:
                    continue
                h, w = picture.shape[:2]
                boxes = _boxes_for(model, self.paths, dets[model], picture, finder, anchor)
                path = out_dir / f"{model}_{item_id}.jpg"
                cv2.imwrite(str(path), picture, [cv2.IMWRITE_JPEG_QUALITY, 92])
                wanted = weak[model] is not None and any(int(b[0]) == weak[model] for b in (boxes or []))
                items.append(Item(
                    id=item_id, model=model, state="check" if boxes else "label", source=FOLDER_SOURCE, reason=REASON[model],
                    boxes=boxes or [], suggested=bool(boxes), group_id=group, task_id=task,
                    priority=PRIORITY_NEEDED if wanted else PRIORITY_OTHER, width=w, height=h, src_path=str(path)))
        return items
