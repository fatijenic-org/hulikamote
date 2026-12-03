"""
yolo_inference.py
-----------------
Encapsulated YOLOv8 ONNX inference class.
Handles preprocessing, inference, NMS, and postprocessing.

Phase A: Uses pre-trained YOLOv8n ONNX (COCO 80 classes).
Phase B: Swap MODEL_PATH for your custom Roboflow .onnx file and
         update VIOLATION_CLASS_NAMES to match your trained classes.
"""
import base64
import os
import random
import time
from collections import deque
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import onnxruntime as ort

from concurrent.futures import ThreadPoolExecutor, wait as _futures_wait

from engine import marks, specialists
from engine.stage_timer import TIMER
from inference.providers import make_session, active_provider, get_providers

# ─── Config ──────────────────────────────────────────────────────────────────

MODELS_DIR = Path(__file__).parent / "models"
ACTIVE_MODEL_FILE = MODELS_DIR / "active_model.txt"

def _resolve_model_path(name: str) -> Path:
    if (MODELS_DIR / name).exists():
        return MODELS_DIR / name
    for p in MODELS_DIR.rglob("*.onnx"):
        if p.name == name:
            return p
    return MODELS_DIR / name

def _get_persisted_model_name() -> str:
    if ACTIVE_MODEL_FILE.exists():
        name = ACTIVE_MODEL_FILE.read_text().strip()
        if name and _resolve_model_path(name).exists():
            return name
    return "yolov8n.onnx"

def _load_classes_for_model(model_name: str) -> Optional[list[str]]:
    model_path = _resolve_model_path(model_name)
    classes_file = model_path.with_name(f"{model_name}.classes.txt")
    if classes_file.exists():
        lines = [line.strip() for line in classes_file.read_text().splitlines() if line.strip()]
        if lines:
            return lines
    return None

MODEL_PATH = _resolve_model_path(_get_persisted_model_name())
VIOLATION_CLASS_NAMES: Optional[list[str]] = _load_classes_for_model(MODEL_PATH.name)

def list_available_models() -> dict:
    """Return ONNX model names grouped by category."""
    if not MODELS_DIR.exists():
        return {}
    
    categories = {}
    
    # Root level (Uncategorized)
    root_models = sorted(p.name for p in MODELS_DIR.glob("*.onnx"))
    if root_models:
        categories["Uncategorized"] = root_models
        
    for d in MODELS_DIR.iterdir():
        if d.is_dir() and d.name not in ("uploads",):
            cat_models = sorted(p.name for p in d.glob("*.onnx"))
            if cat_models:
                categories[d.name] = cat_models
                
    return categories

def set_model_path(model_name: str) -> Path:
    """Switch the active ONNX model used by the live/video analysis pipeline and persist it."""
    name = (model_name or "yolov8n.onnx").strip()
    
    candidate = None
    if (MODELS_DIR / name).exists():
        candidate = MODELS_DIR / name
    else:
        for p in MODELS_DIR.rglob("*.onnx"):
            if p.name == name:
                candidate = p
                break
                
    if not candidate:
        raise FileNotFoundError(f"Model '{name}' not found in backend/models/ or its subdirectories.")

    global MODEL_PATH, VIOLATION_CLASS_NAMES, _inference
    MODEL_PATH = candidate
    VIOLATION_CLASS_NAMES = _load_classes_for_model(name)
    _inference = None  # Force reload on next frame
    
    # Persist choice
    ACTIVE_MODEL_FILE.write_text(name)
    
    return MODEL_PATH

# ── Phase A: COCO classes we treat as "violations" for testing ─────────────
# YOLOv8n pretrained on COCO 80 classes.
# We map a subset to our violation types so the full pipeline can be tested
# before the custom model is ready.
COCO_VIOLATION_MAP: dict[str, str] = {
    "person":       "no_helmet",     # any person → treat as potential violation
    "bicycle":      "wrong_lane",
    "motorcycle":   "no_helmet",
    "car":          "red_light",
    "bus":          "wrong_lane",
    "truck":        "no_seatbelt",
    "traffic light":"red_light",
    "stop sign":    "red_light",
}

CONFIDENCE_THRESHOLD = 0.45
# Classes that get their own, lower cutoff. From a CCTV angle the stock COCO model is far less sure of a motorcycle than of
# its rider (4K clip, 2026-10-29: 3 motorcycle vs 30 person boxes at 0.45), so the rider stayed and the bike was dropped.
CLASS_CONFIDENCE: dict[str, float] = {"motorcycle": 0.25}
IOU_THRESHOLD = 0.50
INPUT_SIZE = 640
# People riding ON a vehicle (jeepney roof, pickup bed, kuliglig trailer) are a few pixels tall once a 4K frame is shrunk
# to 640, and the model is unsure of them (2026-11-17 probe, 74 frames of a 4K clip: 0 people on vehicles whole-frame,
# 23 with tiles, scores mostly 0.10-0.25). A person below the normal cutoff is kept only when it stands on a vehicle box;
# the rules that use them still vote over several looks.
PERSON_ON_VEHICLE_CONFIDENCE = 0.10
# ... "stands on a vehicle" is read against vehicle boxes that are only fairly sure (a jeepney with riders on it often scores 0.25-0.45).
WEAK_VEHICLE_CONFIDENCE = 0.25
# The traffic model is a VEHICLE model: on a real 4K traffic clip (2026-11-20, jeepneys and tricycles in view) it found no person above 0.19,
# where the stock COCO model (yolov8n, in the same folder) gives pedestrians, riders and people on jeepneys 0.6-0.85. So the COCO model is
# also run for PEOPLE ONLY (nothing else of it is used) and its people join the traffic model's; the same cutoffs, the same NMS. Switch it
# off with the environment variable HK_PEOPLE_HELPER=0.
PEOPLE_HELPER_FILE = "yolov8n.onnx"
# People searched CLOSE to a vehicle (YoloInference.people_near): the vehicle classes that can carry people outside (all but the motorcycle),
# how many of the biggest vehicles of a picture are searched, and the lowest score kept (the cut is seen up close: scores are higher).
PEOPLE_NEAR_CLASSES = ("bus", "jeepney", "truck", "pickup", "car", "tricycle", "kuliglig")
PEOPLE_NEAR_VEHICLES = 6
# The heavy people search (the 3 x 2 tiles of "small people" and the cut around each vehicle, people_near) takes about 7 + 6 extra model runs.
# It runs on every HEAVY_EVERY-th detection only (HK_HEAVY_EVERY, 1 = every one): a person stays on a vehicle for seconds, the rule looks over
# seconds, and the searches between are the cheap whole-picture one. This was the biggest part of the time of a picture (about 700 of 850 ms).
HEAVY_EVERY = max(1, int(os.environ.get("HK_HEAVY_EVERY", "2")))
PEOPLE_NEAR_CONFIDENCE = 0.20
PEOPLE_NEAR_BIKE_CONFIDENCE = 0.15
# The COCO model in the people search also says whether the vehicle of the cut is a bus or a truck. The traffic model often calls a jeepney
# seen from behind (and even a box truck) a "tricycle"; the Passenger outside rule then took its back-step riders for seated passengers.
BIG_CARRIER_CONFIDENCE = 0.30
BIG_CARRIER_OVERLAP = 0.5     # IoU of the COCO bus / truck box with the vehicle box
PEOPLE_HELPER_CONFIDENCE = 0.15
# A vehicle that is tracked already stays on the screen down to this score (the start cutoffs above stay as they are): the live "keep" slider.
# 0 = off (every box needs its start cutoff on every picture). Changed while running with set_keep_conf().
KEEP_CONF = float(os.environ.get("HK_KEEP_CONF", "0.25"))
KEEP_OVERLAP = 0.3          # a low-score box counts as "the same vehicle" when it covers a tracked box of the last picture this much (IoU)
# "Small people" mode (the wizard's tile switch, use_sahi): the frame is also cut into 3 x 2 overlapping tiles and each is
# searched for people only (vehicles come from the whole frame, so a car cut by a tile edge is never counted twice).
TILE_COLS, TILE_ROWS = 3, 2
# Riders and pedestrians (class "person") are tracked apart from vehicles. A rider's box overlaps its motorcycle, and one
# shared tracker hands the motorcycle's id to the rider on any frame where the bike was missed: the track then flips
# between "motorcycle" and "person" and its box jumps to the rider. Person ids start here so the two id spaces never meet.
PERSON_ID_BASE = 1_000_000
# A tracked vehicle keeps the class most of its last looks agreed on (confidence-weighted), so one frame where the model
# says "car" or "truck" for a motorcycle does not flip the label.
CLASS_VOTES = 9
CLASS_VOTES_MAX_TRACKS = 2000

# ─── Colours per violation type ──────────────────────────────────────────────
COLORS: dict[str, tuple] = {
    "no_helmet":   (0, 165, 255),  # Orange
    "no_seatbelt": (0, 255, 255),  # Yellow
    "red_light":   (0, 0, 255),    # Red
    "wrong_lane":  (255, 0, 255),  # Purple
}
DEFAULT_COLOR = (0, 200, 0)       # Green for unknown

# ─── Bounding box appearance — tweak freely to adjust on-screen box style ────
BBOX_THICKNESS_DIVISOR = 600    # higher = thinner box lines (make box bolder)
BBOX_MIN_THICKNESS = 2          # never draw thinner than 2px
BBOX_FONT_SCALE_DIVISOR = 3000.0  # higher = smaller label text (60% smaller than 1200)
BBOX_MIN_FONT_SCALE = 0.3
PLATE_BOX_COLOR = (0, 200, 255)  # amber outline for the detected plate crop


def vehicle_label(d) -> str:
    """What a box says about the vehicle: "PLATE - CLASS", or just "CLASS" while the plate is not read. "VEHICLE" stands in
    for a class that is not known. Never an id."""
    from engine.violations.base import VEHICLE_CLASSES
    kind = d.cls.upper() if d.cls in VEHICLE_CLASSES else "VEHICLE"
    plate = getattr(d, "plate_text", None)
    return f"{plate} - {kind}" if plate else kind


VEHICLE_CLASSES = ("car", "bus", "truck", "pickup", "jeepney", "van", "tricycle")


def set_vehicle_start_conf(value) -> float:
    """The score a car, bus, truck ... needs to start counting (0.2 to 0.9). Motorcycles keep their own, lower cutoff and people keep the
    normal one. Returns the value in use. The detector picks the change up on its next picture."""
    value = max(0.2, min(0.9, float(value)))
    for name in VEHICLE_CLASSES:
        CLASS_CONFIDENCE[name] = value
    return value


def set_keep_conf(value) -> float:
    """The lowest score a vehicle that is tracked already keeps its box at (0 = off, at most 0.9). Returns the value in use."""
    global KEEP_CONF
    KEEP_CONF = max(0.0, min(0.9, float(value)))
    return KEEP_CONF


def box_specs(detections) -> list[dict]:
    """Boxes to draw, as plain data (BGR colours): vehicles only. People are drawn only through the violation marks
    (riders, passengers outside, pickup bed: engine/marks.py), never as boxes of their own."""
    from engine.violations.base import VEHICLE_CLASSES
    specs = []
    for d in detections:
        if d.cls not in VEHICLE_CLASSES:
            continue
        who = vehicle_label(d)
        if d.is_violator:
            color = COLORS.get(d.violation_type, (0, 0, 255))
            lines = d.violation_type.replace("_", " ").upper().split("+") + [who]   # the plate and type stay with a violation
        else:
            color, lines = (0, 255, 0), [who]
        plate_box = getattr(d, "plate_bbox", None)
        spec = {"box": [int(v) for v in d.bbox], "color": color, "lines": lines,
                "plate": [int(v) for v in plate_box] if plate_box else None}
        if getattr(d, "ghost", False):                     # a predicted box (engine/box_stabilizer.py): drawn fainter
            spec["fade"] = round(float(getattr(d, "fade", 0.6)), 2)
        specs.append(spec)
    return specs


def draw_specs(out: np.ndarray, specs: list[dict]) -> None:
    """Draw box_specs() on a picture in place: thin lines, labels kept inside the picture."""
    img_w = out.shape[1]
    font_scale = max(BBOX_MIN_FONT_SCALE, img_w / BBOX_FONT_SCALE_DIVISOR)
    old_thickness = max(BBOX_MIN_THICKNESS, int(img_w / BBOX_THICKNESS_DIVISOR))
    box_thickness = max(1, round(old_thickness / 2))      # half of the old line width
    text_thickness = max(1, int(old_thickness * 0.8))
    text_thickness = max(2, text_thickness) if font_scale >= 0.5 else 1   # bold enough to read, without blobs on small pictures
    for spec in specs:
        x, y, w, h = spec["box"]
        color = tuple(spec["color"])
        cv2.rectangle(out, (x, y), (x + w, y + h), color, box_thickness)
        text_color = (0, 0, 0) if color in [(0, 255, 255), (0, 255, 0)] else (255, 255, 255)
        marks.draw_label_block(out, spec["box"], spec["lines"], color, text_color, font_scale, text_thickness)
        if spec.get("plate"):                              # a thin, unobtrusive box around the plate crop
            px, py, pw, ph = spec["plate"]
            cv2.rectangle(out, (px, py), (px + pw, py + ph), (255, 255, 0), 1)


class YoloDetection:
    __slots__ = ("cls", "confidence", "bbox", "violation_type", "track_id", "is_violator", "assigned_user_id", "assigned_user_name", "plate_text", "plate_bbox", "marks", "on_bike", "big_carrier")

    def __init__(self, cls: str, confidence: float, bbox: list[int], violation_type: str, track_id: int = -1, is_violator: bool = False):
        self.on_bike = False                  # a person the people search saw ON a motorcycle or bicycle (see YoloInference.people_near): never a passenger outside
        self.big_carrier = False              # a vehicle the COCO model in the people search sees as a bus or truck (a jeepney the traffic model calls "tricycle")
        self.cls = cls
        self.confidence = confidence
        self.bbox = bbox  # [x, y, w, h] in original image coords
        self.violation_type = violation_type
        self.track_id = track_id
        self.is_violator = is_violator
        self.assigned_user_id = None
        self.assigned_user_name = None
        self.plate_text: str | None = None    # OCR'd plate number, if resolved yet
        self.plate_bbox: list[int] | None = None  # [x, y, w, h] of the plate crop, global coords
        self.marks: list[dict] = []  # boxes showing why it was flagged (engine/marks.py), for the live overlay


class YoloInference:
    def __init__(self, session_factory=None, tracker_type: str = "bytetrack", reuse: "YoloInference | None" = None):
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"ONNX model not found at {MODEL_PATH}. "
                "Run: venv/Scripts/python.exe scripts/download_model.py"
            )

        self.session_factory = session_factory or make_session
        
        # Determine architecture version for routing (e.g. YOLO11, YOLO26)
        path_lower = MODEL_PATH.name.lower()
        if "yolo26" in path_lower:
            self.model_version = "v26"
            print("[YOLO] Detected YOLO26 architecture. NMS will be bypassed.")
        elif "yolo11" in path_lower:
            self.model_version = "v11"
            print("[YOLO] Detected YOLO11 architecture.")
        else:
            self.model_version = "v8"

        self.model_path = MODEL_PATH
        self.session_reused = False
        if reuse is not None and session_factory is None and getattr(reuse, "model_path", None) == MODEL_PATH:
            # A new Apply wants fresh trackers (ids from 1) but the model is the same file: the loaded session (and the ReID networks of the
            # trackers, see _new_tracker) are used again instead of being loaded a second time - seconds of start-up, and the GPU memory.
            self._session = reuse._session
            self.session_reused = True
            print(f"[YOLO] Using the model that is loaded ({MODEL_PATH.name})")
        else:
            print(f"[YOLO] Loading model from {MODEL_PATH}")
            self._session = self.session_factory(str(MODEL_PATH))
        self._input_name = self._session.get_inputs()[0].name
        
        # Load tracker via Strategy Pattern
        self.tracker_type = tracker_type
        self.small_people = False                       # tile search for people on vehicles (see TILE_COLS)
        self._people_session = None                     # the COCO model that finds people (see PEOPLE_HELPER_FILE)
        self._people_input = ""
        self._n_classes = 0
        self.tracker = self._new_tracker(getattr(reuse, "tracker", None))               # vehicles
        self.people_tracker = self._new_tracker(getattr(reuse, "people_tracker", None))  # riders and pedestrians (see PERSON_ID_BASE)
        self._class_votes: dict[int, deque] = {}        # vehicle track id -> recent (class, confidence)

        # If using Phase B custom model, load class names from model metadata
        if VIOLATION_CLASS_NAMES is not None:
            self._classes = VIOLATION_CLASS_NAMES
            self._use_coco_map = False
        else:
            # Build class list from COCO (YOLOv8n default 80 classes)
            self._classes = self._get_coco_classes()
            self._use_coco_map = True

        self._person_index = self._classes.index("person") if "person" in self._classes else None
        self._load_people_helper(reuse)

        print(f"[YOLO] Ready. {len(self._classes)} classes. "
              f"Provider: {self._session.get_providers()[0]}")

    def _load_people_helper(self, reuse) -> None:
        """The COCO model for people (see PEOPLE_HELPER_FILE). Not used when the traffic model IS a COCO model, or has no person class.
        Never raises: without it the traffic model's own people are used, as before."""
        import os
        path = MODEL_PATH.parent / PEOPLE_HELPER_FILE
        if self._person_index is None or self._use_coco_map or MODEL_PATH.name == PEOPLE_HELPER_FILE or os.environ.get("HK_PEOPLE_HELPER") == "0":
            return
        try:
            if reuse is not None and getattr(reuse, "_people_session", None) is not None:
                self._people_session = reuse._people_session
            elif path.exists():
                print(f"[YOLO] Loading the people model {path.name}")
                self._people_session = self.session_factory(str(path))
            if self._people_session is not None:
                self._people_input = self._people_session.get_inputs()[0].name
        except Exception as exc:
            self._people_session = None
            print(f"[YOLO] The people model could not be loaded ({exc}); the traffic model's own people are used")

    def _people_in(self, img: np.ndarray, x0: int = 0, y0: int = 0):
        """The people on one image (a crop moved back into the frame by x0, y0): the COCO people model, or - when it is not there - the
        traffic model's own people. The same triple as _candidates."""
        if self._people_session is not None:
            return self._helper_candidates(img, x0, y0)
        b, c, k = self._candidates(img, x0, y0)
        people = np.array([self._is_person(i) for i in k], dtype=bool)
        return b[people], c[people], k[people]

    def people_near(self, frame: np.ndarray, found: list, max_vehicles: int = PEOPLE_NEAR_VEHICLES) -> list:
        """
        People close to each vehicle that can carry people outside (every class but the motorcycle): the picture is cut around the vehicle
        (a little wider, and well above it for people on the roof) and the people model looks at that cut alone, so a person who is a few
        pixels in the whole frame is big enough to be found. Returns NEW person detections (no track number), never one that `found`
        already has. Used while "Passenger outside" is on.
        """
        fh, fw = frame.shape[:2]
        have = [d.bbox for d in found if d.cls == "person"]
        vehicles = sorted((d for d in found if d.cls in PEOPLE_NEAR_CLASSES and d.bbox[2] >= 40 and d.bbox[3] >= 40),
                          key=lambda d: d.bbox[2] * d.bbox[3], reverse=True)[:max_vehicles]
        added: list[YoloDetection] = []
        bikes: list = []                                     # motorcycles and bicycles seen in the cuts (x1y1x2y2)
        for v in vehicles:
            vx, vy, vw, vh = v.bbox
            x0, x1 = max(0, int(vx - 0.15 * vw)), min(fw, int(vx + 1.15 * vw))
            y0, y1 = max(0, int(vy - 0.45 * vh)), min(fh, int(vy + 1.05 * vh))
            if x1 - x0 < 32 or y1 - y0 < 32:
                continue
            if self._people_session is not None:
                all_boxes, all_scores, ids = self._helper_decode(frame[y0:y1, x0:x1], x0, y0)
                bikes.extend(b for b, i, s in zip(all_boxes, ids, all_scores) if i in (1, 3) and s >= PEOPLE_NEAR_BIKE_CONFIDENCE)
                v.big_carrier = any(i in (5, 7) and s >= BIG_CARRIER_CONFIDENCE and _iou_xywh(v.bbox, [b[0], b[1], b[2] - b[0], b[3] - b[1]]) >= BIG_CARRIER_OVERLAP
                                    for b, i, s in zip(all_boxes, ids, all_scores))
                people = ids == 0
                boxes, scores = all_boxes[people], all_scores[people]
            else:
                boxes, scores, _ = self._people_in(frame[y0:y1, x0:x1], x0, y0)
            for (bx1, by1, bx2, by2), score in zip(boxes, scores):
                w, h = bx2 - bx1, by2 - by1
                if score < PEOPLE_NEAR_CONFIDENCE or w < 6 or h < 6:
                    continue
                bbox = [int(bx1), int(by1), int(w), int(h)]
                if any(_covers(bbox, other) for other in have):
                    continue                                 # that person is already in the list
                have.append(bbox)
                added.append(YoloDetection("person", float(score), bbox, "person"))
        if bikes:                                            # a person ON a bike (a rider behind or ahead of the vehicle) is no passenger
            known = [d for d in found if d.cls == "motorcycle"]
            for person in [d for d in found if d.cls == "person"] + added:
                px, py, pw, ph = person.bbox
                for bx1, by1, bx2, by2 in bikes:
                    if _on_bike(person.bbox, [bx1, by1, bx2 - bx1, by2 - by1]):
                        person.on_bike = True
                        break
        return added

    def _helper_decode(self, img: np.ndarray, x0: int = 0, y0: int = 0):
        """What the COCO model sees on one image (a crop moved back into the frame by x0, y0): boxes (x1y1x2y2), scores and COCO class ids,
        for the people (0), bicycles (1), motorcycles (3), buses (5) and trucks (7) above PEOPLE_HELPER_CONFIDENCE."""
        h, w = img.shape[:2]
        blob, sx, sy, pad_x, pad_y = self.preprocess(img)
        preds = self._people_session.run(None, {self._people_input: blob})[0][0]
        if preds.shape[0] < preds.shape[1]:
            preds = preds.T
        empty = (np.zeros((0, 4), np.float32), np.zeros(0, np.float32), np.zeros(0, int))
        if preds.shape[0] == 0 or preds.shape[1] < 5:
            return empty
        scores = preds[:, 4:]
        ids = scores.argmax(axis=1)
        best = scores[np.arange(len(ids)), ids]
        keep = np.isin(ids, (0, 1, 3, 5, 7)) & (best >= PEOPLE_HELPER_CONFIDENCE)
        if not keep.any():
            return empty
        cx, cy, bw, bh = preds[keep, 0], preds[keep, 1], preds[keep, 2], preds[keep, 3]
        boxes = np.stack([((cx - bw / 2 - pad_x) / sx).clip(0, w) + x0, ((cy - bh / 2 - pad_y) / sy).clip(0, h) + y0,
                          ((cx + bw / 2 - pad_x) / sx).clip(0, w) + x0, ((cy + bh / 2 - pad_y) / sy).clip(0, h) + y0], axis=1)
        return boxes, best[keep], ids[keep]

    def _helper_candidates(self, img: np.ndarray, x0: int = 0, y0: int = 0):
        """The people the COCO model sees on one image (a tile moved back into the frame by x0, y0): the same triple as _candidates, with the
        traffic model's person class id. People only."""
        boxes, scores, ids = self._helper_decode(img, x0, y0)
        people = ids == 0
        return boxes[people], scores[people], np.full(int(people.sum()), self._person_index, dtype=int)

    def _new_tracker(self, replaces=None):
        """A new tracker with nothing tracked. `replaces` = the tracker it takes the place of: DeepSORT keeps that one's loaded ReID network."""
        from engine.tracker import ByteTrackStrategy, DeepSortStrategy
        if self.tracker_type.lower() == "deepsort":
            print("[Tracker] Initializing DeepSORT Strategy (GPU enabled if available)")
            return DeepSortStrategy(lost_track_buffer=60, reuse=replaces)
        print("[Tracker] Initializing ByteTrack Strategy")
        return ByteTrackStrategy(lost_track_buffer=60, minimum_matching_threshold=0.2)

    def reset_tracker(self) -> None:
        """Forget every tracked vehicle (new ids from 1) without reloading the model."""
        self.tracker = self._new_tracker(self.tracker)
        self.people_tracker = self._new_tracker(self.people_tracker)
        self._class_votes = {}

    def warm_up(self) -> None:
        """Run the detector (and the ReID networks of the trackers) once on an empty picture. The first run of a CUDA model costs seconds
        (cuDNN picks its kernels, lazy start-up): pay it here, behind the setup, not on the first live picture. A model that ran once is not
        run again. Never raises: a failed warm-up only loses the head start."""
        try:
            if not getattr(self._session, "_hk_warm", False):
                try:
                    self._session._hk_warm = True
                except Exception:
                    pass
                self._session.run(None, {self._input_name: np.zeros((1, 3, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)})
            if self._people_session is not None and not getattr(self._people_session, "_hk_warm", False):
                try:
                    self._people_session._hk_warm = True
                except Exception:
                    pass
                self._people_session.run(None, {self._people_input: np.zeros((1, 3, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)})
            for tracker in (self.tracker, self.people_tracker):
                warm = getattr(tracker, "warm_up", None)
                if warm is not None:
                    warm()
        except Exception as exc:
            print(f"[YOLO] Warm-up skipped: {exc}")

    def _stable_class(self, track_id: int, cls: str, confidence: float) -> str:
        """The class this vehicle track is called: the confidence-weighted majority of its last CLASS_VOTES looks."""
        votes = self._class_votes.get(track_id)
        if votes is None:
            if len(self._class_votes) >= CLASS_VOTES_MAX_TRACKS:        # long live runs: forget the oldest half
                for old in list(self._class_votes)[:CLASS_VOTES_MAX_TRACKS // 2]:
                    del self._class_votes[old]
            votes = self._class_votes[track_id] = deque(maxlen=CLASS_VOTES)
        votes.append((cls, confidence))
        totals: dict[str, float] = {}
        for name, score in votes:
            totals[name] = totals.get(name, 0.0) + score
        return max(totals, key=totals.get)

    def _track(self, tracker, dets: list, frame: np.ndarray, id_offset: int) -> None:
        """Run `tracker` on `dets` and give each detection its track id (+ id_offset). Ids are one-to-one."""
        import supervision as sv
        if not dets:
            tracker.update_with_detections(sv.Detections.empty(), frame)
            return
        sv_dets = sv.Detections(
            xyxy=np.array([[d.bbox[0], d.bbox[1], d.bbox[0] + d.bbox[2], d.bbox[1] + d.bbox[3]] for d in dets],
                          dtype=np.float32),
            confidence=np.array([d.confidence for d in dets], dtype=np.float32),
            class_id=np.zeros(len(dets), dtype=int),            # class_id is not used by the trackers
        )
        # Pass both detections and the raw BGR frame (for DeepSORT appearance features)
        tracked = tracker.update_with_detections(sv_dets, frame)

        # Map updated tracker IDs back to our detections by IoU matching.
        # One-to-one: each detection takes at most one track id and each track id is
        # used at most once. Pairs are assigned by descending IoU so a track can never
        # overwrite the id of a detection that another track matches better.
        pairs = []
        for t_idx in range(len(tracked)):
            t_box = tracked.xyxy[t_idx]
            t_id = int(tracked.tracker_id[t_idx])
            for d_idx, d in enumerate(dets):
                dx1, dy1 = d.bbox[0], d.bbox[1]
                dx2, dy2 = dx1 + d.bbox[2], dy1 + d.bbox[3]
                ix = max(0, min(t_box[2], dx2) - max(t_box[0], dx1))
                iy = max(0, min(t_box[3], dy2) - max(t_box[1], dy1))
                inter = ix * iy
                if inter == 0:
                    continue
                union = (t_box[2]-t_box[0])*(t_box[3]-t_box[1]) + d.bbox[2]*d.bbox[3] - inter
                iou = inter / (union + 1e-6)
                if iou > 0.1:
                    pairs.append((iou, t_id, d_idx))
        pairs.sort(key=lambda p: p[0], reverse=True)
        used_tracks, used_dets = set(), set()
        for _iou, t_id, d_idx in pairs:
            if t_id in used_tracks or d_idx in used_dets:
                continue
            dets[d_idx].track_id = t_id + id_offset
            used_tracks.add(t_id)
            used_dets.add(d_idx)

    def _get_coco_classes(self) -> list[str]:
        """Returns the 80 standard COCO class names in order."""
        return [
            "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train",
            "truck", "boat", "traffic light", "fire hydrant", "stop sign",
            "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep",
            "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
            "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard",
            "sports ball", "kite", "baseball bat", "baseball glove", "skateboard",
            "surfboard", "tennis racket", "bottle", "wine glass", "cup", "fork",
            "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
            "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
            "couch", "potted plant", "bed", "dining table", "toilet", "tv",
            "laptop", "mouse", "remote", "keyboard", "cell phone", "microwave",
            "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase",
            "scissors", "teddy bear", "hair drier", "toothbrush",
        ]

    def preprocess(self, frame: np.ndarray) -> tuple[np.ndarray, float, float, int, int]:
        """Resize and normalise frame for YOLOv8 input."""
        h, w = frame.shape[:2]
        scale = min(INPUT_SIZE / w, INPUT_SIZE / h)
        nw, nh = int(w * scale), int(h * scale)

        resized = cv2.resize(frame, (nw, nh))
        padded = np.full((INPUT_SIZE, INPUT_SIZE, 3), 114, dtype=np.uint8)
        pad_x = (INPUT_SIZE - nw) // 2
        pad_y = (INPUT_SIZE - nh) // 2
        
        padded[pad_y:pad_y + nh, pad_x:pad_x + nw] = resized

        # OpenCV frames are BGR; the model was trained on RGB
        blob = np.ascontiguousarray(padded[:, :, ::-1]).astype(np.float32) / 255.0
        blob = blob.transpose(2, 0, 1)[np.newaxis]  # HWC → 1CHW

        return blob, scale, scale, int(pad_x), int(pad_y)

    def _class_thresholds(self, n_classes: int) -> np.ndarray:
        """Confidence cutoff per class id: CONFIDENCE_THRESHOLD, or the lower one in CLASS_CONFIDENCE."""
        key = (id(self._classes), n_classes, tuple(sorted(CLASS_CONFIDENCE.items())))
        if getattr(self, "_threshold_key", None) != key:
            thresholds = np.full(n_classes, CONFIDENCE_THRESHOLD, dtype=np.float32)
            for i, name in enumerate(self._classes[:n_classes]):
                if name in CLASS_CONFIDENCE:
                    thresholds[i] = CLASS_CONFIDENCE[name]
            self._threshold_key, self._thresholds = key, thresholds
        return self._thresholds

    def _is_person(self, class_id) -> bool:
        return class_id < len(self._classes) and self._classes[class_id] == "person"

    def _candidates(self, img: np.ndarray, x0: int = 0, y0: int = 0):
        """Every box the model gives on one image above the lowest cutoff in use: (x1y1x2y2 in frame pixels, score, class id)."""
        h, w = img.shape[:2]
        blob, sx, sy, pad_x, pad_y = self.preprocess(img)
        preds = self._session.run(None, {self._input_name: blob})[0][0]   # (4+num_classes, N) or (N, 4+num_classes)
        if preds.shape[0] < preds.shape[1]:
            preds = preds.T
        self._n_classes = preds.shape[1] - 4
        empty = (np.zeros((0, 4), np.float32), np.zeros(0, np.float32), np.zeros(0, int))
        if preds.shape[0] == 0:
            return empty
        class_scores = preds[:, 4:]
        class_ids = class_scores.argmax(axis=1)
        confidences = class_scores[np.arange(len(class_ids)), class_ids]
        floor = min(PERSON_ON_VEHICLE_CONFIDENCE, float(self._class_thresholds(self._n_classes).min()))
        keep = confidences >= floor
        if not keep.any():
            return empty
        cx, cy, bw, bh = preds[keep, 0], preds[keep, 1], preds[keep, 2], preds[keep, 3]
        # Undo letterbox padding + scale, then move the tile back into the frame
        boxes = np.stack([((cx - bw / 2 - pad_x) / sx).clip(0, w) + x0, ((cy - bh / 2 - pad_y) / sy).clip(0, h) + y0,
                          ((cx + bw / 2 - pad_x) / sx).clip(0, w) + x0, ((cy + bh / 2 - pad_y) / sy).clip(0, h) + y0], axis=1)
        return boxes, confidences[keep], class_ids[keep]

    @staticmethod
    def _tiles(w: int, h: int) -> list[tuple[int, int, int, int]]:
        """TILE_COLS x TILE_ROWS tiles, each about 40% wider / taller than its share so a person on a seam is whole in one."""
        tw, th = int(w / TILE_COLS * 1.4), int(h / TILE_ROWS * 1.4)
        tiles = []
        for r in range(TILE_ROWS):
            for c in range(TILE_COLS):
                x0 = min(int(c * (w - tw) / max(1, TILE_COLS - 1)), w - tw)
                y0 = min(int(r * (h - th) / max(1, TILE_ROWS - 1)), h - th)
                tiles.append((max(0, x0), max(0, y0), min(w, x0 + tw), min(h, y0 + th)))
        return tiles

    def _nms(self, boxes, scores, iou_thresh: float) -> list[int]:
        """Simple IoU-based NMS (shared with the specialist models, see engine/specialists.py)."""
        return specialists.nms(boxes, scores, iou_thresh)

    def infer(self, frame: np.ndarray, track: bool = True) -> list[YoloDetection]:
        """
        Run inference on one BGR frame.
        Returns a list of YoloDetection objects (only violation classes).
        track=False returns the boxes only and leaves the trackers alone: for a second caller (the road scan) that must not
        disturb the live tracking.
        """
        detections, ready = self.detect(frame)
        if ready and track:
            self.assign_tracks(detections, frame)
        return detections

    def detect(self, frame: np.ndarray) -> tuple[list[YoloDetection], bool]:
        """
        The boxes of one BGR frame (model, cutoffs, NMS), without track ids: (detections, ready).
        `ready` is False when the model found nothing worth tracking: the trackers are then left alone (as infer() always did).
        """
        detections: list[YoloDetection] = []
        t0 = time.perf_counter()
        self._detect_n = getattr(self, "_detect_n", 0) + 1
        self.heavy_turn = (self._detect_n % HEAVY_EVERY) == 0     # this detection also does the heavy people search (tiles, people_near)
        boxes_xyxy, confidences, class_ids = self._candidates(frame)
        parts = [(boxes_xyxy, confidences, class_ids)]
        helper = self._people_session is not None
        if helper:
            parts.append(self._helper_candidates(frame))          # people the traffic model does not see
        if self.small_people and self.heavy_turn:
            for x0, y0, x1, y1 in self._tiles(frame.shape[1], frame.shape[0]):
                if helper:
                    parts.append(self._helper_candidates(frame[y0:y1, x0:x1], x0, y0))
                    continue
                b, c, k = self._candidates(frame[y0:y1, x0:x1], x0, y0)
                people = np.array([self._is_person(i) for i in k], dtype=bool)
                parts.append((b[people], c[people], k[people]))
        if len(parts) > 1:
            boxes_xyxy = np.concatenate([p[0] for p in parts])
            confidences = np.concatenate([p[1] for p in parts])
            class_ids = np.concatenate([p[2] for p in parts])
        TIMER.add("detect", time.perf_counter() - t0)
        if len(confidences) == 0:
            return detections, False
        t1 = time.perf_counter()

        # Filter by confidence (one cutoff per class, see CLASS_CONFIDENCE); an unsure person only when on a vehicle
        thresholds = self._class_thresholds(self._n_classes)
        mask = confidences >= thresholds[class_ids]
        is_person = np.array([self._is_person(i) for i in class_ids], dtype=bool)
        weak = is_person & ~mask & (confidences >= PERSON_ON_VEHICLE_CONFIDENCE)
        if weak.any():
            vehicles = boxes_xyxy[(mask | (confidences >= WEAK_VEHICLE_CONFIDENCE)) & ~is_person]
            weak &= np.array([on_a_vehicle(b, vehicles) for b in boxes_xyxy], dtype=bool)
        mask |= weak
        recent = getattr(self, "_recent_boxes", None)
        if KEEP_CONF > 0 and recent is not None and len(recent):
            # Hysteresis: a vehicle that was tracked on the last picture keeps its box while its score is above KEEP_CONF, not only above the
            # start cutoff. A box that flickers around the cutoff (0.46, 0.41, 0.47) then stays on the screen.
            low = ~mask & ~is_person & (confidences >= KEEP_CONF)
            for i in np.flatnonzero(low):
                if _best_iou(boxes_xyxy[i], recent) >= KEEP_OVERLAP:
                    mask[i] = True
        if not mask.any():
            return detections, False

        boxes_xyxy = boxes_xyxy[mask]
        confidences = confidences[mask]
        class_ids = class_ids[mask]

        # ---------------------------------------------------------
        # YOLO26 NMS Bypass Route
        # ---------------------------------------------------------
        if getattr(self, "model_version", "v8") == "v26":
            # YOLO26 is NMS-free by design, skip filtering
            keep = list(range(len(confidences)))
        else:
            # Standard YOLOv8 / YOLO11 NMS Filtering.
            # People get their own NMS group: a rider's box overlaps the motorcycle
            # (and the other riders) heavily, and must not delete it (overloading /
            # helmet checks count them). Vehicles stay in one group so a car is not
            # reported twice as car + truck.
            is_person = np.array([self._is_person(c) for c in class_ids], dtype=bool)
            keep = []
            for group in (np.flatnonzero(is_person), np.flatnonzero(~is_person)):
                if group.size:
                    keep.extend(group[self._nms(boxes_xyxy[group], confidences[group], IOU_THRESHOLD)])

        for i in keep:
            cls_name = self._classes[class_ids[i]] if class_ids[i] < len(self._classes) else "unknown"

            if self._use_coco_map:
                violation = COCO_VIOLATION_MAP.get(cls_name)
                if violation is None:
                    continue  # Not a class we care about in Phase A
            else:
                violation = cls_name

            bx1, by1, bx2, by2 = boxes_xyxy[i].astype(int)
            # Default to the raw class name as the 'violation_type' for now. stream.py will override this if it mocks a violation.
            detections.append(YoloDetection(
                cls=cls_name,
                confidence=float(confidences[i]),
                bbox=[int(bx1), int(by1), int(bx2 - bx1), int(by2 - by1)],
                violation_type=cls_name,
            ))

        # ── Tracking ─────────────────────────────────────────────────────────
        TIMER.add("nms", time.perf_counter() - t1)
        return detections, True

    def assign_tracks(self, detections: list[YoloDetection], frame: np.ndarray) -> None:
        """
        Give every detection its track id. Riders / pedestrians and vehicles are tracked apart (see PERSON_ID_BASE): the trackers know
        nothing about classes, so in one pool a rider box takes over the motorcycle's id whenever the bike is missed.
        The two trackers are separate objects that share nothing, so when both have boxes the people tracker runs in a helper thread
        beside the vehicle tracker (the neural-net and image work in both release Python's lock).
        """
        people = [d for d in detections if d.cls == "person"]
        vehicles = [d for d in detections if d.cls != "person"]
        try:
            if people and vehicles:
                helper = _PEOPLE_TRACK_POOL.submit(self._timed_track, "trackP", self.people_tracker, people, frame, PERSON_ID_BASE)
                try:
                    self._timed_track("trackV", self.tracker, vehicles, frame, 0)
                finally:
                    _futures_wait([helper])         # the helper never runs on into the next picture
                helper.result()                     # an error in the helper surfaces here, as it did when they ran one after the other
            else:
                self._timed_track("trackV", self.tracker, vehicles, frame, 0)
                self._timed_track("trackP", self.people_tracker, people, frame, PERSON_ID_BASE)
        except (ValueError, IndexError, RuntimeError) as exc:
            # A tracker found its own numbers out of step (seen in stream_errors.log: two threads in one tracker, "operands could not be
            # broadcast together"). One picture without track ids is far better than a live feed that stops; five in a row is a real fault.
            self._track_failures = getattr(self, "_track_failures", 0) + 1
            print(f"[Tracker] one picture was left untracked ({self._track_failures}): {exc!r}")
            if self._track_failures >= 5:
                raise
            return
        self._track_failures = 0
        # the boxes that were tracked on this picture: the next picture may keep them at a lower score (KEEP_CONF)
        self._recent_boxes = np.array([[d.bbox[0], d.bbox[1], d.bbox[0] + d.bbox[2], d.bbox[1] + d.bbox[3]] for d in vehicles if d.track_id != -1],
                                      dtype=np.float32).reshape(-1, 4)
        for d in vehicles:
            if d.track_id != -1:                    # one frame of "car" on a motorcycle does not change its class
                d.cls = d.violation_type = self._stable_class(d.track_id, d.cls, d.confidence)

    def _timed_track(self, name: str, tracker, dets: list, frame: np.ndarray, id_offset: int) -> None:
        t0 = time.perf_counter()
        self._track(tracker, dets, frame, id_offset)
        TIMER.add(name, time.perf_counter() - t0)

    def draw_detections(self, frame: np.ndarray, detections: list[YoloDetection]) -> np.ndarray:
        """Draw the vehicle boxes and labels on a copy of the frame."""
        out = frame.copy()
        draw_specs(out, box_specs(detections))
        return out

    @staticmethod
    def encode_frame(frame: np.ndarray, quality: int = 75) -> str:
        """JPEG-encode a BGR frame and return as base64 string."""
        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return base64.b64encode(buf).decode("utf-8")

    @staticmethod
    def save_snapshot(frame: np.ndarray, snapshots_dir: Path, prefix: str = "") -> str:
        """Save a JPEG snapshot under snapshots_dir. Returns the path relative to
        the "snapshots" mount root, so subfolders (e.g. evidence/) resolve correctly.
        `prefix` starts the file name (e.g. "detail_helmet_": the close-ups the apps recognise by it)."""
        import snapshot_location

        def _local_twin(folder: Path) -> Path:
            """The same sub-folder on this PC: where a photo goes when the chosen drive stops answering (never lose the photo)."""
            try:
                return snapshot_location.LOCAL_ROOT / folder.relative_to(snapshot_location.root())
            except ValueError:
                return folder

        try:
            snapshots_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            snapshots_dir = _local_twin(snapshots_dir)
            snapshots_dir.mkdir(parents=True, exist_ok=True)
        # Millisecond names collide when several images are saved in the same instant
        # (evidence photo + crops): add a counter instead of overwriting.
        stamp = int(time.time() * 1000)
        filename = f"{prefix}{stamp}.jpg"
        n = 1
        while (snapshots_dir / filename).exists():
            filename = f"{prefix}{stamp}_{n}.jpg"
            n += 1
        path = snapshots_dir / filename
        saved = False
        try:
            saved = bool(cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, 85]))
        except OSError:
            pass
        if not saved:                                   # a drive that dropped answers with False, not an error
            twin = _local_twin(snapshots_dir)
            if twin != snapshots_dir:
                twin.mkdir(parents=True, exist_ok=True)
                path = twin / filename
                cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        snapshot_location.file_into_run(path)          # also into the folder of this monitoring run (a hard link: no extra room)
        try:
            rel = path.relative_to(snapshot_location.root())
        except ValueError:
            try:
                rel = path.relative_to(snapshot_location.LOCAL_ROOT)     # a photo kept on this PC while the chosen drive was away
            except ValueError:
                rel = Path(filename)
        return f"snapshots/{rel.as_posix()}"


# ─── Singleton ───────────────────────────────────────────────────────────────

_inference: Optional[YoloInference] = None


def _best_iou(box, boxes) -> float:
    """The highest IoU of one xyxy box with a list (N x 4) of xyxy boxes."""
    ix = np.minimum(box[2], boxes[:, 2]) - np.maximum(box[0], boxes[:, 0])
    iy = np.minimum(box[3], boxes[:, 3]) - np.maximum(box[1], boxes[:, 1])
    inter = np.clip(ix, 0, None) * np.clip(iy, 0, None)
    union = (box[2] - box[0]) * (box[3] - box[1]) + (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1]) - inter
    return float((inter / np.maximum(union, 1e-6)).max())


def _covers(a: list, b: list) -> bool:
    """True when two boxes [x, y, w, h] are the same person: they overlap by 40% of their union, or one holds most of the other."""
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = ix * iy
    if inter <= 0:
        return False
    smaller = min(a[2] * a[3], b[2] * b[3])
    return inter / (a[2] * a[3] + b[2] * b[3] - inter) >= 0.4 or (smaller > 0 and inter / smaller >= 0.7)


def _iou_xywh(a: list, b: list) -> float:
    """Overlap (intersection over union) of two [x, y, w, h] boxes."""
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def _on_bike(person: list, bike: list) -> bool:
    """A person [x, y, w, h] sits on a motorcycle / bicycle [x, y, w, h]: the middle of the person is over the bike's width and most of the bike's
    top half lies under the person, or the person's box covers a good part of the bike's box."""
    px, py, pw, ph = person
    bx, by, bw, bh = bike
    if pw <= 0 or ph <= 0 or bw <= 0 or bh <= 0:
        return False
    ix = max(0.0, min(px + pw, bx + bw) - max(px, bx))
    iy = max(0.0, min(py + ph, by + bh) - max(py, by))
    if ix * iy <= 0:
        return False
    centre = px + pw / 2
    return bx - 0.1 * bw <= centre <= bx + 1.1 * bw and (ix * iy / (pw * ph) >= 0.25 or ix * iy / (bw * bh) >= 0.4)


def on_a_vehicle(person_xyxy, vehicles_xyxy) -> bool:
    """A person's feet (bottom centre) lie on a vehicle box, just above its top edge (sitting on a roof) or a little off its sides and
    bottom edge (hanging on a step or the tailgate)."""
    px, py = (person_xyxy[0] + person_xyxy[2]) / 2, person_xyxy[3]
    for vx1, vy1, vx2, vy2 in vehicles_xyxy:
        w, h = vx2 - vx1, vy2 - vy1
        if vx1 - 0.15 * w <= px <= vx2 + 0.15 * w and vy1 - 0.25 * h <= py <= vy2 + 0.08 * h:
            return True
    return False


# The people tracker, when it has work beside the vehicle tracker (YoloInference.assign_tracks). One thread: it is only ever used by
# the one pipeline that tracks, one picture at a time.
_PEOPLE_TRACK_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="track-people")


import threading as _threading
_INFERENCE_LOCK = _threading.Lock()


def get_inference(force_reload: bool = False, session_factory=None, tracker_type: str = "bytetrack") -> YoloInference:
    """Return the singleton YoloInference instance (lazy-loaded). `force_reload` = fresh trackers and state (a new Apply, a new analysis):
    when the model is the same file, the loaded session and ReID networks are kept, so it takes milliseconds, not seconds. The new instance
    is warmed up (see warm_up) before it replaces the old one, so a feed that is running meanwhile never meets a cold model."""
    global _inference
    if _inference is not None and not force_reload:
        return _inference
    with _INFERENCE_LOCK:
        if _inference is not None and not force_reload:
            return _inference                      # another thread made it while this one waited
        fresh = YoloInference(session_factory=session_factory, tracker_type=tracker_type, reuse=_inference)
        if session_factory is None:
            fresh.warm_up()
        _inference = fresh
    return _inference

_reader = None
import threading
_ocr_lock = threading.Lock()

def get_easyocr_reader():
    global _reader
    if _reader is None:
        with _ocr_lock:
            if _reader is None:
                try:
                    import easyocr
                    # Initialize EasyOCR for English (you can add 'tl' if available/needed)
                    print("[OCR] Initializing EasyOCR model (this may take a moment)...")
                    _reader = easyocr.Reader(['en'], gpu=True)
                    print("[OCR] EasyOCR ready.")
                except ImportError:
                    print("[OCR] Error: 'easyocr' is not installed. Run: pip install easyocr")
                    return None
    return _reader

def _extract_plate_text(frame_crop: np.ndarray) -> str:
    """
    Real OCR plate extraction for JIT evaluation using EasyOCR.
    """
    reader = get_easyocr_reader()
    if reader is None:
        return "OCR_NOT_INSTALLED"
        
    import cv2
    import re
    import numpy as np
    
    # 1. Upscale the crop (CRITICAL)
    # License plates in a 1080p frame are tiny. EasyOCR's CNN struggles without pixel density.
    h, w = frame_crop.shape[:2]
    enlarged = cv2.resize(frame_crop, (w * 3, h * 3), interpolation=cv2.INTER_CUBIC)
    
    # 2. Grayscale and CLAHE (Contrast Limited Adaptive Histogram Equalization)
    gray = cv2.cvtColor(enlarged, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    gray = clahe.apply(gray)
    
    # 3. Sharpening filter to enhance edges of letters
    sharpen_kernel = np.array([[-1,-1,-1], [-1,9,-1], [-1,-1,-1]])
    sharpened = cv2.filter2D(gray, -1, sharpen_kernel)
    
    # 4. Read text with a strict allowlist (Philippine plates only use A-Z, 0-9)
    # mag_ratio=1.5 tells EasyOCR to do another internal upscale pass.
    results = reader.readtext(
        sharpened, 
        allowlist='ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
        mag_ratio=1.5,
        contrast_ths=0.1,
        adjust_contrast=0.5
    )
    
    if not results:
        return "unidentified"
        
    texts = []
    
    # Words drawn by our own YOLO overlay that we MUST ignore
    ignore_words = ["ID", "FLOW", "HELMET", "BELT", "LANE", "TURN", "SIGN", "RED", "LIGHT", "CAR", "MOTOR"]
    
    for (bbox, text, prob) in results:
        if prob < 0.2:  # Ignore very low confidence noise
            continue
            
        text_upper = text.upper()
        
        # 1. Reject if it's picking up the YOLO annotation bounding box label!
        if any(word in text_upper for word in ignore_words):
            continue
            
        # 2. Clean up text (strip out weird symbols OCR might guess)
        clean_text = "".join(c for c in text_upper if c.isalnum())
        
        # 3. Philippine plates are generally 4 to 7 characters (e.g., ABC1234, XY123)
        if 4 <= len(clean_text) <= 8:
            # Add a hyphen for standard 3-letter + 3/4-number formats to make it look clean
            if re.match(r"^[A-Z]{3}[0-9]{3,4}$", clean_text):
                clean_text = f"{clean_text[:3]}-{clean_text[3:]}"
            elif re.match(r"^[A-Z]{2}[0-9]{4,5}$", clean_text):
                clean_text = f"{clean_text[:2]}-{clean_text[2:]}"
                
            texts.append(clean_text)
            
    if not texts:
        return "unidentified"
        
    return "-".join(texts)


