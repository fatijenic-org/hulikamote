"""
pedestrian_lane - a vehicle stopped on a crosswalk (blocking pedestrians).

Shared stopped-in-a-zone rule (stopped_in_zone.py) with a 3 s default limit on the crosswalk zone.

Overlay crosswalks (engine/crosswalk_overlay.py) are for testing: the operator places a painted zebra crossing on the picture and it IS a crosswalk
zone (drawn zones and overlay crosswalks can be mixed). They are drawn on the evidence photos and the result video, never written into the video.

Detect mode (setting crosswalk_source = "detect"): an overlay crosswalk is only PAINTED INTO the picture (zone flag `detect_only`); the rule
gets the crosswalks the finder sees in the picture (engine/crosswalk_finder.py), plus any zone drawn by hand. See engine/pipeline.py
(_paint_detect_only, _get_scaled_rois).
"""
from engine import crosswalk_overlay
from engine.violations.stopped_in_zone import StoppedInZone


OCCLUDES = ("car", "motorcycle", "bus", "truck", "pickup", "tricycle", "bicycle", "person")


class PedestrianLane(StoppedInZone):
    key = "pedestrian_lane"
    zone_key = "pedestrian_lane_zones"
    color = (255, 255, 255)
    default_limit_s = 3.0

    def parse_zone(self, raw):
        zone = super().parse_zone(raw)
        if zone is not None and raw.get("overlay"):                    # a painted crosswalk: how it looks travels with the zone
            zone["overlay"] = raw["overlay"]
            zone["realistic"] = bool(raw.get("realistic", True))
        if zone is not None and raw.get("detect_only"):                # detect mode: painted into the picture, never judged on directly
            zone["detect_only"] = True
        return zone

    @staticmethod
    def detects(cfg) -> bool:
        """True when this violation's wizard settings ask to find the crosswalks in the picture."""
        return isinstance(cfg, dict) and cfg.get("crosswalk_source") == "detect"

    def from_wizard(self, cfg):
        zones = super().from_wizard(cfg)
        limit = float(cfg.get("time_limit", self.default_limit_s))
        realistic = bool(cfg.get("crosswalks_realistic", True))
        drawn = [z for z in cfg.get("rois", []) if z.get("polygon")]
        for zone, roi in zip(zones, drawn):                            # a drawn crosswalk that is "painted" (Road markings): the zebra is shown too
            paint = roi.get("paint")
            if paint:
                look = crosswalk_overlay.look_of(paint if isinstance(paint, dict) else {})
                zone["overlay"] = {"stripes": look["stripes"], "wear": look["wear"]}
                zone["realistic"] = bool(paint.get("realistic", realistic)) if isinstance(paint, dict) else realistic
        extra = self._zone_extra({"classes": cfg.get("banned_classes")})          # same vehicle filter as a drawn zone
        detect = self.detects(cfg)
        for crosswalk in crosswalk_overlay.usable(cfg.get("crosswalks")):
            zones.append({"coordinates": crosswalk_overlay.polygon(crosswalk), "time_limit": limit,
                          "overlay": {"stripes": crosswalk["stripes"], "wear": crosswalk["wear"]}, "realistic": realistic, **extra,
                          **({"detect_only": True} if detect else {})})
        return zones

    def has_overlay(self, zone):
        return bool(zone.get("overlay"))

    def draw_overlay(self, pipe, frame, index, zone):
        if zone.get("overlay"):
            boxes = [d.bbox for d in getattr(pipe, "_draw_dets", ()) if getattr(d, "cls", None) in OCCLUDES]
            crosswalk_overlay.draw(frame, zone["polygon"], zone["overlay"], zone.get("realistic", True), occluders=boxes)

    def draw_zone(self, pipe, frame, index, zone):
        if zone.get("overlay"):                                        # painted on the road: no outline, just the zebra
            boxes = [d.bbox for d in getattr(pipe, "_draw_dets", ()) if getattr(d, "cls", None) in OCCLUDES]    # vehicles drive over the paint
            crosswalk_overlay.draw(frame, zone["polygon"], zone["overlay"], zone.get("realistic", True), occluders=boxes)
            return
        super().draw_zone(pipe, frame, index, zone)
