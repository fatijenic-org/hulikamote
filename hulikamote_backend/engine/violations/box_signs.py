"""
box_signs.py - overlay boxes (engine/loading_signs.py + engine/overlay_objects.py) for any rule that works on drawn zones.

An operator places a real-looking object (a sign on a pole, a hydrant ...) on the picture and sizes the box around it: the box IS a zone of
the rule, made exactly like a zone the operator would have drawn there (same time limit, same vehicle types, same ban hours), so the rule
judges it with no new logic. The box is drawn as its object (and a faint patch for the area) on the evidence photos and the result video,
never written into the video, and belongs to the analysis. Drawn zones and boxes can be mixed.

Use: `class MyRule(BoxSigns, StoppedInZone): sign_kind = "double_parking"` (a key of overlay_objects.KINDS). Put BoxSigns first.

A rule with `sign_reach` (a number) does not watch the WHOLE road a sign was put on, only the part near the sign: a circle around where
the sign stands, `sign_reach` times the sign box's longer side across (wizard setting "sign_reach" overrides it), at least
MIN_REACH reference pixels. The circle goes with the zone as `near_area` (scaled like the zone; stopped_in_zone.py checks it).
So "no loading here" covers the stretch of road beside the sign, not the whole street.
"""
import math

from engine import loading_signs, overlay_objects

MIN_FREE_REACH = 300.0     # reference pixels: the smallest radius of a free sign's circle (free_sign_reach)
MIN_REACH = 120.0          # reference pixels (1920x1080): the smallest radius of a sign's near area


def near_area(sign: dict, reach: float, sides: int = 24, minimum: float = MIN_REACH) -> list[list[float]]:
    """The circle (as a polygon) around where the sign's object stands, in the 1920x1080 reference space: `reach` x the box's longer side
    across, at least `minimum` reference pixels."""
    cx, cy = float(sign.get("ax", sign["x"])), float(sign.get("ay", sign["y"]))
    r = max(minimum, reach * max(float(sign["w"]), float(sign["h"])))
    return [[cx + r * math.cos(2 * math.pi * i / sides), cy + r * math.sin(2 * math.pi * i / sides)] for i in range(sides)]


class BoxSigns:
    sign_kind = "sign"
    sign_reach: float | None = None      # None: a road-linked sign watches its whole road
    free_sign_reach: float | None = None  # a number: a sign on NO road watches a circle this many box sizes around it (not only its box)

    def parse_zone(self, raw):
        zone = super().parse_zone(raw)
        if zone is not None and raw.get("sign"):
            zone["sign"] = True                      # drawn as an object, not as a plain outline
            if raw.get("sign_linked"):
                zone["sign_linked"] = True           # the zone is a road the sign was put on: only the object is drawn, not the road
            if raw.get("near_area"):
                zone["near_area"] = raw["near_area"]  # only this part of the road counts (the stretch beside the sign)
            zone.update(overlay_objects.parsed_fields(raw, zone["polygon"], self.sign_kind))
        return zone

    def _reach(self, cfg) -> float | None:
        try:
            value = float(cfg.get("sign_reach", self.sign_reach)) if (cfg.get("sign_reach") or self.sign_reach) else None
        except (TypeError, ValueError):
            value = self.sign_reach
        return value if value and value > 0 else None

    def from_wizard(self, cfg):
        signs = loading_signs.usable_signs(cfg.get("signs"))
        rois = [r for r in cfg.get("rois", []) if r.get("polygon")]
        by_marking = {r["marking"]: r for r in rois if r.get("marking")}
        linked = {s["road"] for s in signs if s.get("road") in by_marking}
        # a road a sign was put on becomes the sign's zone below (once, with its object): not also a plain zone
        zones = super().from_wizard({**cfg, "rois": [r for r in cfg.get("rois", []) if r.get("marking") not in linked]})
        reach = self._reach(cfg)
        for sign in signs:
            road = by_marking.get(sign.get("road"))
            if road is not None:                                       # the sign stands beside the road; the road is its zone
                near = {"near_area": near_area(sign, reach)} if reach else {}
                for zone in super().from_wizard({**cfg, "rois": [road]}):
                    zones.append({**zone, "sign": True, "sign_linked": True, **near, **overlay_objects.zone_fields(sign, self.sign_kind, cfg)})
                continue
            if self.free_sign_reach:                 # no road: a wide circle around the sign (the junction past it), no zone to draw
                area = near_area(sign, self.free_sign_reach, minimum=MIN_FREE_REACH)
                for zone in super().from_wizard({**cfg, "rois": [{"polygon": area}]}):
                    zones.append({**zone, "sign": True, "sign_linked": True, **overlay_objects.zone_fields(sign, self.sign_kind, cfg)})
                continue
            drawn_like = {**cfg, "rois": [{"polygon": loading_signs.polygon(sign)}]}      # the box, as if it had been drawn
            for zone in super().from_wizard(drawn_like):
                zones.append({**zone, "sign": True, **overlay_objects.zone_fields(sign, self.sign_kind, cfg)})
        return zones

    def has_overlay(self, zone):
        return bool(zone.get("sign"))

    def draw_overlay(self, pipe, frame, index, zone):
        if zone.get("sign"):
            overlay_objects.draw_zone_object(frame, zone, self.sign_kind)

    def draw_zone(self, pipe, frame, index, zone):
        if zone.get("sign"):
            overlay_objects.draw_zone_object(frame, zone, self.sign_kind)
        else:
            super().draw_zone(pipe, frame, index, zone)
