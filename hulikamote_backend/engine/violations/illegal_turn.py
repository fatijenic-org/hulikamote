"""
illegal_turn - turning into a prohibited direction.

What counts as a turn (engine/violations/turn_watch.py): the vehicle is followed picture after picture as ONE vehicle (the trackers hand a
number to another vehicle now and then; the old rule read such a jump as a turn and flagged random vehicles, coming and going). Its way
in is its first stretch of travel in the zone; it is flagged when its heading NOW has swung 45 to 150 degrees from that way in (wider is
a U-turn), toward a banned side or into a banned arrow, for several pictures in a row, with the colours of the same vehicle. A vehicle
that goes straight on is not a turn; a long gentle bend of the road is not a turn.

Four kinds of zone:
  - Whole picture (nothing drawn, no sign): the whole picture is the zone and the enforcer sets which turns are banned at this camera
    (banned_turns: "left" and / or "right", as the driver sees them). Both switched off: the rule does not apply.
  - Sign on no road (placed by hand, or found by the road-sign model: "Find the signs on the picture", engine/sign_finder.py): NO zone is
    needed. The sign watches a wide circle around where it stands (the junction just past it: SIGN_REACH x its box, at least
    MIN_SIGN_REACH reference pixels), and "ahead" is the LEARNED traffic flow next to the sign (engine/flow_field.py): only vehicles
    that came in along that flow count. The way the sign faces picks the side of a two-way road (front: traffic driving away from the
    camera reads it; back: traffic coming toward it). Until the flow is learned, every vehicle in the circle is judged.
    The sign says which turn is banned. Drawn on the evidence photos and the result video only.
  - Sign on a road (Live setup): a no-left / no-right turn sign linked to a road with a direction. Found by the sign detector
    ("Find the signs on the picture", engine/sign_finder.py classes no_left_turn / no_right_turn) or placed by hand. The ROAD is the zone,
    the road's arrow is "ahead" (only traffic that came in along it counts), and the sign's class is the banned side. The camera only
    sees ahead / left / right, so nothing else is judged.
  - Road marking (Live Monitor setup): a marked road with a direction. Its area is the zone, the banned sides come from the same
    switches, and only vehicles that came in ALONG the road's arrow count ("approach"): the incoming and the outgoing road each judge
    their own traffic. The zone also carries the turn arrows (turn_arrow_left / turn_arrow_right) that the live picture can show.
  - Drawn zone with arrows: the arrows are the PROHIBITED turn directions (one zone can ban several turns); a vehicle is flagged when its
    heading ends up along one of them and did not point that way on entry.
"""
import math

from engine import loading_signs, overlay_objects
from engine.track_stitcher import compute_signature
from engine.violations.base import Violation
from engine.violations.box_signs import near_area
from engine.violations.geometry import TURN_ALIGN_COS, dot, point_in_polygon, unit, vectors_of
from engine.violations.turn_watch import TurnWatch

SIGN_SIDES = {"no_left_turn": "left", "no_right_turn": "right"}     # sign kind -> the turn it bans
DEFAULT_SIGN = "no_left_turn"
APPROACH_COS = math.cos(math.radians(60.0))     # it came in along the road's arrow: within 60 degrees of it
TURN_ARROW_FIELDS = ("turn_arrow_left", "turn_arrow_right")
SIGN_REACH = 6.0                # a sign on no road watches a circle of 6 sign-box sizes around it
MIN_SIGN_REACH = 300.0          # reference pixels (1920x1080)
FLOW_REFRESH_S = 2.0            # how often the flow next to a free sign is read again


def sides_of(raw, default=("left",)) -> list[str]:
    """The banned sides of a setting. Missing: the default (left). A list: its "left" / "right" entries; an empty list means "no turn is
    banned" (the rule is off); a list with nothing readable falls back to the default."""
    if raw is None:
        return list(default)
    items = [s for s in raw if s in ("left", "right")] if isinstance(raw, (list, tuple)) else []
    if not items and isinstance(raw, (list, tuple)) and len(raw) == 0:
        return []
    return list(dict.fromkeys(items)) or list(default)


class IllegalTurn(Violation):
    key = "illegal_turn"
    zone_key = "illegal_turn_zones"
    color = (0, 128, 255)
    whole_frame = True

    def whole_frame_zone(self, cfg, polygon, frame_size, flow):
        banned = sides_of(cfg.get("banned_turns"))
        if not banned:                                   # both turns switched off: nothing to judge
            return None
        return {"polygon": polygon, "whole_frame": True, "banned_turns": banned}

    # ── zones ──
    def parse_zone(self, raw):
        if not raw.get("coordinates"):
            return None
        zone = {"polygon": raw["coordinates"]}
        if raw.get("sign") or raw.get("banned_turns") is not None:
            banned = sides_of(raw.get("banned_turns"), default=())
            if not banned:
                return None
            zone["banned_turns"] = banned
            approach = raw.get("approach")
            if isinstance(approach, dict):
                a = unit(float(approach.get("x_dir", 0.0)), float(approach.get("y_dir", 0.0)))
                if a != (0.0, 0.0):
                    zone["approach"] = a
            for field in TURN_ARROW_FIELDS:
                if raw.get(field):
                    zone[field] = raw[field]
            if raw.get("sign"):
                kind = raw.get("sign_kind") if raw.get("sign_kind") in SIGN_SIDES else DEFAULT_SIGN
                zone["sign"] = True                      # drawn as an object, not as a plain outline
                zone["sign_kind"] = kind
                if raw.get("sign_linked"):
                    zone["sign_linked"] = True           # the zone is the road the sign was put on: only the sign is drawn, not the road
                if raw.get("flow_approach"):
                    zone["flow_approach"] = True         # a sign on no road: "ahead" is read from the learned traffic flow (prepare)
                    zone["facing"] = raw.get("facing")
                zone.update(overlay_objects.parsed_fields(raw, zone["polygon"], kind))
            return zone
        vectors = vectors_of(raw) or [(0.0, 0.0)]
        zone.update(vector=vectors[0], vectors=vectors)
        return zone

    def from_wizard(self, cfg):
        zones = []
        signs = loading_signs.usable_signs(cfg.get("signs"))
        # a no-turn sign put on a road with a direction (Road step): that road is the zone, its arrow is "ahead", the sign gives the side
        roads = {z["marking"]: z for z in cfg.get("rois", []) if z.get("polygon") and z.get("marking") and z.get("approach")}
        on_road: dict[str, list] = {}
        for sign in signs:
            if sign.get("road") in roads:
                on_road.setdefault(sign["road"], []).append(sign)
        for z in cfg.get("rois", []):
            if not z.get("polygon"):
                continue
            if z.get("marking") in on_road:
                road_signs = on_road[z["marking"]]
                kind = road_signs[0].get("kind") if road_signs[0].get("kind") in SIGN_SIDES else DEFAULT_SIGN
                banned = list(dict.fromkeys(SIGN_SIDES.get(s.get("kind"), SIGN_SIDES[DEFAULT_SIGN]) for s in road_signs))
                zone = {"coordinates": z["polygon"], "banned_turns": banned, "approach": z["approach"],
                        "sign": True, "sign_linked": True, "sign_kind": kind, **overlay_objects.zone_fields(road_signs[0], kind, cfg)}
                for field in TURN_ARROW_FIELDS:
                    if z.get(field):
                        zone[field] = z[field]
                zones.append(zone)
                continue
            if z.get("banned_turns") is not None:        # a road of the Live setup (its marking says which sides are banned)
                banned = sides_of(z["banned_turns"], default=())
                if banned:
                    zone = {"coordinates": z["polygon"], "banned_turns": banned}
                    for field in ("approach", *TURN_ARROW_FIELDS):
                        if z.get(field):
                            zone[field] = z[field]
                    zones.append(zone)
            elif z.get("vector"):                        # the arrows are the PROHIBITED turn directions; zones without one are skipped
                zones.append({"coordinates": z["polygon"], "prohibited_vector": z["vector"],
                              **({"prohibited_vectors": z["vectors"]} if z.get("vectors") else {})})
        for sign in signs:
            if sign.get("road") in on_road:
                continue                                 # already the road's zone above
            kind = sign.get("kind") if sign.get("kind") in SIGN_SIDES else DEFAULT_SIGN
            # no road: a wide circle around the sign is watched and the learned flow says "ahead" (no zone to draw)
            zones.append({"coordinates": near_area(sign, SIGN_REACH, minimum=MIN_SIGN_REACH),
                          "banned_turns": [SIGN_SIDES[kind]], "sign": True, "sign_kind": kind, "sign_linked": True,
                          "flow_approach": True, "facing": sign.get("facing"), **overlay_objects.zone_fields(sign, kind, cfg)})
        return zones

    # ── judging ──
    def prepare(self, pipe, frame, detections, zones, t):
        """Once per picture: keep it, so the colours of a vehicle can be looked at when its turn is about to be believed."""
        pipe.ledger_manager.turn_frame = frame
        flow = getattr(pipe, "flow", None)
        if flow is None:
            return
        h, w = frame.shape[:2]
        cache = self.__dict__.setdefault("_flow_cache", {})
        for zone in zones:
            if not zone.get("flow_approach") or not zone.get("sign_points"):
                continue
            sx, sy = zone["sign_points"][0]
            key = (round(sx), round(sy), zone.get("facing"))
            when, approach = cache.get(key, (None, None))
            if when is None or t - when >= FLOW_REFRESH_S or t < when:
                approach = self._flow_near(flow, zone["polygon"], (sx, sy), zone.get("facing"), w, h)
                cache[key] = (t, approach)
            if approach is not None:
                zone["approach"] = approach
            else:
                zone.pop("approach", None)

    @staticmethod
    def _flow_near(flow, polygon, at, facing, w, h):
        """The direction traffic drives in next to the sign: the learned cell nearest the sign inside its circle. On a road with one
        clear direction that direction; on a two-way road the side the sign's facing picks (front = away from the camera, up the
        picture; back = toward it). None while nothing near the sign is learned."""
        xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
        best = None
        for i in range(7):
            for j in range(7):
                x = min(xs) + (max(xs) - min(xs)) * i / 6
                y = min(ys) + (max(ys) - min(ys)) * j / 6
                if not (0 <= x < w and 0 <= y < h) or not point_in_polygon(x, y, polygon):
                    continue
                d = flow.dominant(x, y, w, h)
                axis = flow.road_axis(x, y, w, h)
                if d is None and axis is None:
                    continue
                if d is not None and d["share"] >= 0.70:
                    direction = d["direction"]                # one clear direction here: that is the way in
                elif axis is not None:
                    direction = axis
                    want_up = facing != "back"               # front (or unknown): the traffic that reads it drives away = up
                    if (direction[1] < 0) != want_up:
                        direction = (-direction[0], -direction[1])
                else:
                    continue
                dist = (x - at[0]) ** 2 + (y - at[1]) ** 2
                if best is None or dist < best[0]:
                    best = (dist, direction)
        return best[1] if best else None

    @staticmethod
    def _signature(mgr, ledger):
        frame = getattr(mgr, "turn_frame", None)
        if frame is None or not ledger.history:
            return None
        return compute_signature(frame, ledger.history[-1][3])

    @staticmethod
    def _judge(zone):
        """The test a swing from `entry` to `current` must pass in this zone."""
        banned = zone.get("banned_turns")
        if banned:
            approach = zone.get("approach")
            return lambda entry, current, side: side in banned and (approach is None or dot(entry, approach) >= APPROACH_COS)
        arrows = [unit(*v) for v in (zone.get("vectors") or [zone.get("vector")]) if v]
        return lambda entry, current, side: any(
            a != (0.0, 0.0) and dot(current, a) >= TURN_ALIGN_COS and dot(entry, a) < TURN_ALIGN_COS for a in arrows)

    def evaluate(self, mgr, track_id, zones):
        """Asked for every vehicle on every picture, also for one that was not seen in it: only a NEW picture of the vehicle counts
        (engine/violations/turn_watch.py decides whether it really turned)."""
        if track_id not in mgr.ledgers or not zones:
            return False
        ledger = mgr.ledgers[track_id]
        if not ledger.path or not ledger.history or ledger.latest_class == "unknown":
            return False
        t, cx, cy, w = ledger.path[-1]
        sample = (t, cx, cy, w, ledger.history[-1][3][3])
        flagged = False
        for i, zone in enumerate(zones):
            watch = ledger.turn_watch.setdefault((self.key, i), TurnWatch())
            if not point_in_polygon(cx, cy, zone["polygon"]):
                watch.leave(t)
                continue
            turn = watch.update(sample, self._judge(zone), lambda: self._signature(mgr, ledger), ledger.latest_class)
            if turn is not None:
                ledger.cross_points.append((turn.t, turn.point[0], turn.point[1]))
                ledger.violations.add(self.key)
                flagged = True
        return flagged

    # ── drawing ──
    def has_overlay(self, zone):
        return bool(zone.get("sign"))

    def draw_overlay(self, pipe, frame, index, zone):
        if zone.get("sign"):
            overlay_objects.draw_zone_object(frame, zone, zone.get("sign_kind") or DEFAULT_SIGN)

    def draw_zone(self, pipe, frame, index, zone):
        if zone.get("sign"):
            overlay_objects.draw_zone_object(frame, zone, zone.get("sign_kind") or DEFAULT_SIGN)
        else:
            super().draw_zone(pipe, frame, index, zone)
