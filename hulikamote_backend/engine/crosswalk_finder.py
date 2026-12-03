"""
crosswalk_finder.py - finds crosswalks (zebra bars) in the picture itself, so "Pedestrian lane" can run on what it SEES instead of a zone
given to it.

How it finds one:
  - MODEL (used when models/Crosswalk Models/crosswalk_detector.onnx exists): a small YOLO pose model, trained on crosswalks painted on real
    road video frames (training_lab/scripts/make_crosswalk_dataset.py + train_crosswalk.py). It gives a box and the four corners
    (far-left, far-right, near-right, near-left), which become the zone.
  - CLASSIC (fallback): engine/road_edges.find, no model: bright paint on the road, then four or more equal bars side by side. A crosswalk is only trusted when it is found again in CONFIRM of the last KEEP_LOOKS looks (one look every
FIND_EVERY_S seconds), so a white bus side or a passing shadow does not become a crosswalk.

Detect mode (wizard: Pedestrian lane > "Crosswalk: find it in the picture", setting crosswalk_source = "detect"):
  - an overlay crosswalk is PAINTED INTO the picture before the detector and the finder look at it (it stands in for a real crosswalk);
    its own corners are NOT given to the rule;
  - the rule's crosswalk zones are what the finder confirmed, plus any zone the operator drew by hand.
  Scoring how well this works: tools/benchmark/crosswalk_synth.py (synthetic set with known answers + optional hand-marked real frames).

Limits: a far crosswalk with bars 2-3 px thin, heavy rain glare or strong shadows are missed; a crosswalk fully covered by traffic in every
look is not found until the road clears.
"""
from collections import deque

import cv2
import numpy as np

from pathlib import Path

from engine import road_edges
from engine.specialists import letterbox, nms

FIND_EVERY_S = 2.0          # seconds between two looks (the finder takes about 0.1-0.3 s on a 1280 px picture)
KEEP_LOOKS = 5              # looks remembered
CONFIRM = 2                 # a crosswalk must be found in this many of them
MATCH_IOU = 0.4             # two found crosswalks with this much overlap are the same one
WORK_WIDTH = 1280           # bigger pictures are shrunk to this width for the search (results are put back in full size)
MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "Crosswalk Models" / "crosswalk_detector.onnx"
MODEL_SIZE = 640
MODEL_CONF = 0.45           # a crosswalk the model is less sure of than this is ignored

_session = None             # the loaded model (None = not tried yet, False = no model file / failed to load)


def _model():
    global _session
    if _session is None:
        _session = False
        if MODEL_PATH.exists():
            try:
                from inference.providers import make_session
                _session = make_session(str(MODEL_PATH))
            except Exception as exc:                                   # a broken model must not stop the analysis: classic finder
                print(f"[crosswalk_finder] model not loaded ({exc}); using the classic finder")
                _session = False
    return _session or None


def method() -> str:
    """Which finder runs: "model" or "classic"."""
    return "model" if _model() is not None else "classic"


def find_with_model(bgr: np.ndarray, session) -> list[dict]:
    """The YOLO pose model: [box 4, score 1, 4 corners x 3] per candidate, letterboxed RGB input."""
    shape = session.get_inputs()[0].shape
    size = shape[2] if isinstance(shape[2], int) else MODEL_SIZE          # the size the model was exported at
    blob, scale, px, py = letterbox(bgr, size)
    out = session.run(None, {session.get_inputs()[0].name: blob})[0][0]      # (5 + 12, N)
    out = out.T
    keep = out[:, 4] >= MODEL_CONF
    out = out[keep]
    if not len(out):
        return []
    xyxy = np.stack([out[:, 0] - out[:, 2] / 2, out[:, 1] - out[:, 3] / 2, out[:, 0] + out[:, 2] / 2, out[:, 1] + out[:, 3] / 2], 1)
    found = []
    for i in nms(xyxy, out[:, 4], 0.5):
        k = out[i, 5:17].reshape(4, 3)
        poly = [[float((x - px) / scale), float((y - py) / scale)] for x, y, _v in k]
        found.append({"polygon": poly, "stripes": 0, "score": float(out[i, 4])})
    return found


def find(bgr: np.ndarray) -> list[dict]:
    """The crosswalks in one picture: [{"polygon": [[x, y], ...], "stripes": n}] in `bgr`'s pixels (model when present, else classic)."""
    session = _model()
    if session is not None:
        return find_with_model(bgr, session)
    return find_classic(bgr)


def find_classic(bgr: np.ndarray) -> list[dict]:
    """The classic finder (engine/road_edges.find), no model."""
    h, w = bgr.shape[:2]
    k = min(1.0, WORK_WIDTH / float(w)) if w else 1.0
    small = cv2.resize(bgr, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA) if k < 1.0 else bgr
    out = []
    for c in road_edges.find(small)["crosswalks"]:
        out.append({"polygon": [[float(x) / k, float(y) / k] for x, y in c["polygon"]], "stripes": int(c.get("stripes", 0))})
    return out


def polygon_iou(a, b) -> float:
    """Overlap of two polygons (area of the overlap / area of both together), 0..1."""
    pa, pb = np.asarray(a, np.float32).reshape(-1, 2), np.asarray(b, np.float32).reshape(-1, 2)
    if len(pa) < 3 or len(pb) < 3:
        return 0.0
    x0, y0 = np.floor(np.minimum(pa.min(0), pb.min(0))).astype(int)
    x1, y1 = np.ceil(np.maximum(pa.max(0), pb.max(0))).astype(int)
    k = min(1.0, 400.0 / max(1, x1 - x0, y1 - y0))            # a small raster is enough for an overlap ratio
    size = (max(1, int((y1 - y0) * k) + 2), max(1, int((x1 - x0) * k) + 2))
    ma, mb = np.zeros(size, np.uint8), np.zeros(size, np.uint8)
    cv2.fillPoly(ma, [np.round((pa - (x0, y0)) * k).astype(np.int32)], 1)
    cv2.fillPoly(mb, [np.round((pb - (x0, y0)) * k).astype(np.int32)], 1)
    union = int(np.count_nonzero(ma | mb))
    return float(np.count_nonzero(ma & mb)) / union if union else 0.0


class CrosswalkWatch:
    """Looks for crosswalks every FIND_EVERY_S seconds and keeps the ones found again (see the module text)."""

    def __init__(self):
        self.looks: deque = deque(maxlen=KEEP_LOOKS)
        self.last_t: float | None = None
        self.confirmed: list[dict] = []          # [{"polygon", "stripes", "seen"}] in the pixels of the last picture looked at
        self.size: tuple[int, int] | None = None  # (w, h) of that picture

    def due(self, t: float) -> bool:
        return self.last_t is None or t - self.last_t >= FIND_EVERY_S or t < self.last_t     # t going back = a new video / a seek

    def look(self, bgr: np.ndarray, t: float) -> list[dict]:
        """Searches this picture if a look is due; returns the confirmed crosswalks."""
        if not self.due(t):
            return self.confirmed
        if self.last_t is not None and t < self.last_t:
            self.looks.clear()
        self.last_t = t
        h, w = bgr.shape[:2]
        if self.size not in (None, (w, h)):
            self.looks.clear()
        self.size = (w, h)
        self.looks.append(find(bgr))
        self.confirmed = self._confirm()
        return self.confirmed

    def _confirm(self) -> list[dict]:
        """Groups the crosswalks of all remembered looks by overlap; a group found in CONFIRM looks or more is kept (its newest shape)."""
        groups: list[dict] = []
        for n, found in enumerate(self.looks):
            for c in found:
                group = next((g for g in groups if polygon_iou(g["polygon"], c["polygon"]) >= MATCH_IOU), None)
                if group is None:
                    groups.append({"polygon": c["polygon"], "stripes": c["stripes"], "looks": {n}})
                else:
                    group.update(polygon=c["polygon"], stripes=c["stripes"])
                    group["looks"].add(n)
        need = min(CONFIRM, len(self.looks))
        return [{"polygon": g["polygon"], "stripes": g["stripes"], "seen": len(g["looks"])} for g in groups if len(g["looks"]) >= need]

    def zones(self, frame_w: int, frame_h: int, template: dict) -> list[dict]:
        """The confirmed crosswalks as Pedestrian lane zones on a `frame_w` x `frame_h` picture; `template` gives time limit / vehicle types."""
        if not self.confirmed or not self.size:
            return []
        sx, sy = frame_w / self.size[0], frame_h / self.size[1]
        return [{**template, "polygon": [[int(x * sx), int(y * sy)] for x, y in c["polygon"]], "found": True} for c in self.confirmed]
