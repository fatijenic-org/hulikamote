"""
illegal_u_turn - turning round where a U-turn is prohibited.

The old check read the heading of a tracker NUMBER. The trackers hand a number to another vehicle now and then (engine/track_continuity.py),
so "the heading swung 150 degrees" was often only the number jumping from one vehicle to another one going the other way. Now the PATH of each
vehicle is followed, the same way as for Crossing a solid line and Illegal turn (engine/violations/turn_watch.py, UTurnWatch):

  - the vehicle is followed picture after picture as ONE run (no long silence, no jump, no change of box size, no change from a two-wheeler
    to a four-wheeler); when the run breaks, what was learned is forgotten;
  - its way in is its first stretch of travel in the zone; it is flagged when its heading NOW (over about a box width of travel) points back
    along that way (150 degrees or more) AND it is at least 0.75 box widths off the line it came in on (a vehicle that merely reverses in a
    straight line is not turning);
  - the same verdict holds for several pictures in a row, it is really moving (a stopped car's box jitter never counts), and the colours of
    the box still look like the vehicle that came in.

Any direction of U-turn counts: the operator only draws the area where U-turns are not allowed (automatic mode: the whole picture;
ticking the rule means "no U-turns here"). Where U-turns are banned (the first that applies):
  - a NO U-TURN SIGN put on a road of the Road step: that ROAD is the banned area, wherever the sign stands (beside the road is fine).
    The sign can be found by the system itself: Live setup > Illegal U-turn > "Find the signs on the picture" runs the road-sign
    detector (engine/sign_finder.py, class `no_u_turn`), puts each sign it finds on the picture and links it to the road it stands in
    (else the nearest one; the way the sign faces breaks a tie). The operator sees each sign and can move, relink or remove it.
  - a no U-turn sign that is not on a road (placed, or found by the sign model): a wide circle around it is the area, no zone to draw
    (BoxSigns free_sign_reach, engine/violations/box_signs.py);
  - a drawn zone;
  - nothing at all: the whole picture.
The sign is an overlay: drawn on the evidence photos and the result video, never written into the video.
Where it turned is kept on the vehicle (`cross_points`), so the live evidence photo shows its path
and a ring at the turn, like the solid line does.
"""
from engine.violations.base import Violation
from engine.violations.box_signs import BoxSigns
from engine.violations.geometry import point_in_polygon
from engine.violations.illegal_turn import IllegalTurn
from engine.violations.turn_watch import UTurnWatch


def _always(_entry, _current, _side) -> bool:
    return True                       # every U-turn is banned in the zone: UTurnWatch decides whether it really was one


class IllegalUTurn(BoxSigns, Violation):
    key = "illegal_u_turn"
    zone_key = "illegal_u_turn_zones"
    whole_frame = True
    free_sign_reach = 6.0             # a sign on no road watches the junction around it (6 box sizes, at least 300 ref px): no zone needed
    sign_kind = "no_u_turn"           # engine/overlay_objects.py; the sign detector's class of the same name (engine/sign_finder.py)
    color = (0, 200, 255)

    def prepare(self, pipe, frame, detections, zones, t):
        """Once per picture: keep it, so the colours of a vehicle can be looked at when its turn is about to be believed."""
        pipe.ledger_manager.turn_frame = frame

    def evaluate(self, mgr, track_id, zones):
        """Each zone: {"polygon": [...]}. Asked for every vehicle on every picture, also for one that was not seen in it: only a NEW
        picture of the vehicle counts (UTurnWatch)."""
        if track_id not in mgr.ledgers or not zones:
            return False
        ledger = mgr.ledgers[track_id]
        if not ledger.path or not ledger.history or ledger.latest_class == "unknown":
            return False
        t, cx, cy, w = ledger.path[-1]
        sample = (t, cx, cy, w, ledger.history[-1][3][3])
        flagged = False
        for i, zone in enumerate(zones):
            watch = ledger.turn_watch.setdefault((self.key, i), UTurnWatch())
            if not point_in_polygon(cx, cy, zone["polygon"]):
                watch.leave(t)
                continue
            turn = watch.update(sample, _always, lambda: IllegalTurn._signature(mgr, ledger), ledger.latest_class)
            if turn is not None:
                ledger.cross_points.append((turn.t, turn.point[0], turn.point[1]))
                ledger.violations.add(self.key)
                flagged = True
        return flagged
