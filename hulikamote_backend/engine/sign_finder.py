"""
sign_finder.py - finds the road signs of the Live setup on the setup picture, each with its own box, so the setup can propose them
(the operator confirms; nothing is added without being shown).

It needs a trained sign detector. There is none in the project yet (the stock COCO model only knows STOP signs, see sign_reader.py).
Put one here and it is used at once, no code change:

    models/Sign Detectors/<name>.onnx                 a YOLO detector (any size); the one chosen on the Models page (Road signs) is used
    models/Sign Detectors/<name>.onnx.classes.txt     one class name per line, in the model's class order

Class names it understands (the rest are ignored):
    restricted_lane   bus_only, puv_only, motorcycle_only, bicycle_only, no_motorcycles  (engine/lane_signs.py)
    truck_ban         no_trucks
    tricycle_on_highway   no_tricycles
    illegal_turn      no_left_turn, no_right_turn   (linked to its road: that road's arrow is "ahead", see engine/violations/illegal_turn.py)
    illegal_u_turn    no_u_turn      (the road the sign stands on becomes the no-U-turn area, see engine/violations/illegal_u_turn.py)
    illegal_loading   no_loading     (linked to its road: the stretch of road near the sign, see engine/violations/box_signs.py)
    illegal_parking   no_parking
Add the suffix `_back` for a sign seen from behind (`bus_only_back`): its plate faces away from the camera, so it is read by traffic that
comes toward the camera. A sign seen from the front is read by traffic that drives away from it.

A big picture is searched whole and in four overlapping tiles (a sign on a CCTV picture is small), then the boxes are merged.
"""
import json
import logging
from pathlib import Path

import numpy as np

from engine import lane_signs, specialists

log = logging.getLogger(__name__)

FOLDER = Path(__file__).resolve().parent.parent / "models" / "Sign Detectors"
MIN_CONF = 0.35
TILE_OVERLAP = 0.2

# which classes a rule's signs come from
RULE_CLASSES = {
    "restricted_lane": set(lane_signs.SIGNS) - {"no_trucks", "no_tricycles"},       # those two are the Truck ban and Tricycle ban signs
    "truck_ban": {"no_trucks"},
    "tricycle_on_highway": {"no_tricycles"},
    "illegal_turn": {"no_left_turn", "no_right_turn"},    # the class says the banned side; the road the sign is on gives "ahead"
    "illegal_u_turn": {"no_u_turn"},
    "illegal_loading": {"no_loading"},        # a found plate becomes a no-loading box, linked to its road by the setup
    "illegal_parking": {"no_parking"},
}

_cache: dict = {"key": None, "session": None, "names": []}


def _model() -> tuple:
    """(session, class names) of the detector chosen on the Models page (Road signs > Use this), else the newest one in the folder."""
    files = sorted(FOLDER.glob("*.onnx"), key=lambda p: p.stat().st_mtime, reverse=True) if FOLDER.exists() else []
    try:
        from engine import model_catalog
        chosen = model_catalog.active_model("signs")
        files = [p for p in files if p.name == chosen] + [p for p in files if p.name != chosen]
    except Exception:
        pass
    if not files:
        return None, []
    path = files[0]
    key = (str(path), path.stat().st_mtime)
    if _cache["key"] == key:
        return _cache["session"], _cache["names"]
    names_file = Path(str(path) + ".classes.txt")
    names = [line.strip() for line in names_file.read_text(encoding="utf-8").splitlines() if line.strip()] if names_file.exists() else []
    try:
        from inference.providers import make_session
        session = make_session(str(path))
    except Exception as exc:                                  # a broken file must not break the setup
        log.warning("[SignFinder] could not load %s: %s", path.name, exc)
        return None, []
    _cache.update(key=key, session=session, names=names)
    log.info("[SignFinder] signs are found with %s (%d classes)", path.name, len(names))
    return session, names


def available() -> bool:
    return _model()[0] is not None


def _tiles(w: int, h: int):
    """The whole picture, then four overlapping quarters (x0, y0, x1, y1)."""
    yield 0, 0, w, h
    if w >= 960 and h >= 540:
        tw, th = int(w * (0.5 + TILE_OVERLAP / 2)), int(h * (0.5 + TILE_OVERLAP / 2))
        for x0 in (0, w - tw):
            for y0 in (0, h - th):
                yield x0, y0, x0 + tw, y0 + th


def find(frame: np.ndarray, rule: str, min_conf: float = MIN_CONF) -> list[dict]:
    """The signs of `rule` in the picture: [{"type", "facing": "front"|"back", "confidence", "box": [x, y, w, h]}] (frame pixels), best
    first. `type` is the class name without `_back`. Raises RuntimeError with the reason when there is no detector."""
    session, names = _model()
    if session is None:
        raise RuntimeError("There is no sign detector yet. Put a trained one in models/Sign Detectors (see engine/sign_finder.py).")
    wanted = RULE_CLASSES.get(rule)
    if wanted is None:
        raise RuntimeError("Signs are found for Restricted lane, Truck ban, Tricycle ban, Illegal turn, Illegal U-turn, Illegal loading and Illegal parking.")
    h, w = frame.shape[:2]
    found: list[dict] = []
    for x0, y0, x1, y1 in _tiles(w, h):
        for d in specialists.detect(session, frame[y0:y1, x0:x1], min_conf):
            name = names[d["class_id"]] if d["class_id"] < len(names) else ""
            back = name.endswith("_back")
            base = name[:-5] if back else name
            if base not in wanted:
                continue
            bx, by, bw, bh = d["box"]
            found.append({"type": base, "facing": "back" if back else "front", "confidence": d["confidence"], "box": [bx + x0, by + y0, bw, bh]})
    return _merge(found)


def _iou(a: list, b: list) -> float:
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = min(ax2, bx2) - max(a[0], b[0]), min(ay2, by2) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter)


def _merge(found: list[dict]) -> list[dict]:
    """The same sign seen by the whole picture and by a tile is one sign: keep the surest box of each overlapping group."""
    kept: list[dict] = []
    for d in sorted(found, key=lambda d: -d["confidence"]):
        if all(_iou(d["box"], k["box"]) < 0.4 or d["type"] != k["type"] for k in kept):
            kept.append(d)
    return kept


def as_signs(found: list[dict], frame_size: tuple[int, int]) -> list[dict]:
    """The boxes as the setup places a sign: the spot the sign stands on (the middle of the bottom edge), in the 1920x1080 reference space."""
    fw, fh = frame_size
    sx, sy = lane_signs.REF[0] / fw, lane_signs.REF[1] / fh
    return [{"type": d["type"], "facing": d["facing"], "confidence": round(d["confidence"], 3),
             "x": round((d["box"][0] + d["box"][2] / 2) * sx, 1), "y": round((d["box"][1] + d["box"][3]) * sy, 1),
             "w": round(d["box"][2] * sx, 1), "h": round(d["box"][3] * sy, 1)} for d in found]
