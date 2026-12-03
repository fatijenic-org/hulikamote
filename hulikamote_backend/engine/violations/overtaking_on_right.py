"""
overtaking_on_right - passing another moving vehicle on its right side.

Legal basis (RA 4136 Sec. 39): a driver who overtakes a vehicle going the same way must pass on its LEFT.
Passing on the right is legal on a road with two or more lanes for traffic in one direction, and beside a vehicle
that is turning left. The lane count cannot be seen by the system, so the operator states it ("one_way_lanes" in the rule's settings, 1 by
default): a zone with "one_way_lanes" of 2 or more is never judged. Exact wording of the exceptions: TO CONFIRM with the adviser.

How a pass is judged (engine/violations/pass_watch.py): every vehicle A is watched against every other vehicle B near it, in B's own frame
of reference and in BOX WIDTHS of B (so far and near vehicles, and any speed of the feed, are treated alike):
  - the two paths are each ONE vehicle (a tracker number that jumps from one car to another is cut off, engine/violations/run_mark.py);
  - both drive the same way (within 35 deg) and really move (a crawl counts, a parked or stopped vehicle does not);
  - A was clearly BEHIND B and is now clearly AHEAD of it (at least 0.9 widths each way, held for several pictures); it may take up to 14 s;
  - while the two were beside each other, A was on B's RIGHT (as B's driver sees it), 0.35 to 3.2 widths away (nearer is the same lane,
    farther is another road); the side is the middle value of the whole time beside B;
  - B did not turn left during the pass.
The light path line of A, with a ring where it was flagged, is drawn on the live evidence photos; B is boxed "passed on its right".

VIEW REQUIRED: both vehicles visible during the whole pass, seen from the front or the rear at a moderate height.
A side view cannot tell left from right (one vehicle hides the other).
"""
from engine import marks
from engine.violations.base import Violation
from engine.violations.geometry import point_in_polygon
from engine.violations.pass_watch import NEAR_W, STALE_S, PairWatch
from engine.violations.run_mark import run_start

MIN_PATH = 6                      # pictures of a vehicle before it is judged


class OvertakingOnRight(Violation):
    key = "overtaking_on_right"
    zone_key = "overtaking_zones"
    whole_frame = True
    color = (180, 105, 255)

    def parse_zone(self, raw):
        zone = super().parse_zone(raw)
        if zone is not None:
            zone["one_way_lanes"] = int(raw.get("one_way_lanes", 1))
        return zone

    def from_wizard(self, cfg):
        lanes = int(cfg.get("one_way_lanes", 1))
        return [{**z, "one_way_lanes": lanes} for z in super().from_wizard(cfg)]

    def whole_frame_zone(self, cfg, polygon, frame_size, flow):
        return {**super().whole_frame_zone(cfg, polygon, frame_size, flow), "one_way_lanes": int(cfg.get("one_way_lanes", 1))}

    def evaluate(self, mgr, track_id, zones):
        """Each zone: {"polygon": [...], "one_way_lanes": 1}. Two or more one-way lanes: passing on the right is legal there.
        Asked for every vehicle on every picture, also for one that was not seen in it: only a NEW picture of the vehicle counts."""
        ledger = mgr.ledgers.get(track_id)
        if ledger is None or not zones or len(ledger.path) < MIN_PATH or self.key in ledger.violations:
            return False
        if "person" in (ledger.vclass, ledger.latest_class):
            return False
        now, cx, cy, cw = ledger.path[-1]
        a_from = run_start(ledger)
        for zone in zones:
            if zone.get("one_way_lanes", 1) >= 2 or not point_in_polygon(cx, cy, zone["polygon"]):
                continue
            for other_id, other in mgr.ledgers.items():
                if other_id == track_id or len(other.path) < MIN_PATH or "person" in (other.vclass, other.latest_class):
                    continue
                ot, ox, oy, ow = other.path[-1]
                if ot < now - STALE_S:
                    continue                                 # B is gone from the picture
                reach = NEAR_W * max(ow, 1.0)
                if abs(cx - ox) > reach or abs(cy - oy) > reach or not point_in_polygon(ox, oy, zone["polygon"]):
                    continue
                watch = ledger.pass_watch.get(other_id)
                if watch is None:
                    watch = ledger.pass_watch[other_id] = PairWatch()
                found = watch.update(ledger.path, other.path, a_from, run_start(other))
                if found is not None:
                    ledger.cross_points.append((now, cx, cy))      # a ring on the live evidence photo
                    ledger.violations.add(self.key)
                    if ledger.history and other.history:
                        marks.set_marks(ledger, self.key, ledger.history[-1][3],
                                        [(other.history[-1][3], "passed on its right", marks.YELLOW)],
                                        note="OVERTOOK ON THE RIGHT")
                    return True
        if len(ledger.pass_watch) > 40:                      # forget the vehicles that are gone
            for gone in [k for k in ledger.pass_watch if k not in mgr.ledgers]:
                del ledger.pass_watch[gone]
        return False
