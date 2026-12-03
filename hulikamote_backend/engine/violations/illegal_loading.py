"""
illegal_loading - a bus, jeepney, tricycle or truck stopping to load or unload where it is not allowed.

Shared stopped-in-a-zone rule (stopped_in_zone.py), judged only for the vehicle types that load in the road
(default: bus, jeepney, tricycle and truck). The operator draws the no-loading
area (a closed bus stop, a busy corner); one of those vehicles standing still inside it for longer than the
limit (default 8 s) is flagged. Vehicles outside the zone, other types, and a car left standing (that is
illegal_parking) are never flagged here.

Overlay signs (engine/loading_signs.py, shared code in box_signs.py) can be placed anywhere on the picture and resized:
  - a sign on no road: its box is the no-loading area (as if drawn there);
  - a sign put on a road of the Live setup's Road step (the setup links it to the road it stands in or beside, by itself when it is
    clear): the no-loading area is the stretch of THAT road near the sign (`sign_reach` x the sign box, see box_signs.py), so no
    zone has to be drawn and a sign on the curb covers the lane beside it.
Signs are drawn on the evidence photos and the result video, and belong to the analysis only. Drawn zones and signs can be mixed.
With nothing drawn and no sign, the whole picture is watched.
Legal basis: MMDA / LGU loading-and-unloading rules (to be confirmed with the Zamboanga City ordinance
before it is quoted on a ticket).
"""
from engine.violations.box_signs import BoxSigns
from engine.violations.stopped_in_zone import StoppedInZone


class IllegalLoading(BoxSigns, StoppedInZone):
    key = "illegal_loading"
    zone_key = "loading_zones"
    whole_frame = True
    needs_flow = True
    color = (0, 140, 255)
    default_limit_s = 8.0
    default_classes = ("bus", "jeepney", "tricycle", "truck")
    sign_kind = "no_loading"
    sign_reach = 3.0           # a road-linked sign watches the road within 3 sign-box sizes of it
