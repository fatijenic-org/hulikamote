"""
detection_style.py - one 3-point choice for the trade-off between "never lose a car" and "never show a wrong car".

Every step that can lose a car has a limit, and the limits pull in opposite directions (see the wiki page "The track guard"). A style sets
three of them together:

  car_start   the score a car, bus, truck ... needs to start counting (yolo_inference.set_vehicle_start_conf)
  keep        the lower score a followed car keeps its box at (yolo_inference.set_keep_conf)
  looseness   how wide the "same car" limits of engine/track_guard.py are (1.0 = as written there)

The tracker settings (DeepSORT n_init, max age, max distance) are locked and are not touched here.
The numbers are first guesses: nobody has measured them on a real clip yet.
"""
from engine import track_guard
from yolo_inference import set_keep_conf, set_vehicle_start_conf

STYLES = {
    "clean": {"label": "Clean", "car_start": 0.50, "keep": 0.35, "looseness": 1.0},
    "balanced": {"label": "Balanced", "car_start": 0.40, "keep": 0.25, "looseness": 1.0},
    "catch_more": {"label": "Catch more", "car_start": 0.30, "keep": 0.20, "looseness": 1.4},
}
DEFAULT = "balanced"


def apply(name: str | None) -> dict:
    """Put a style in force. Returns {"id", "label", "car_start", "keep", "looseness"}. KeyError for a name that is not a style."""
    style_id = name or DEFAULT
    style = STYLES[style_id]
    set_vehicle_start_conf(style["car_start"])
    set_keep_conf(style["keep"])
    track_guard.set_looseness(style["looseness"])
    return {"id": style_id, **style}
