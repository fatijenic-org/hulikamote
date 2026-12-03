"""
repair_pose_points.py - put back pose keypoints that a box edit erased (the 2026-12-03 crosswalk bug).

The Datasets tab's label editor wrote boxes only, so a crosswalk label lost its 4 corner points. The viewer's action log
(dataset_viewer_cache/actions.jsonl) still holds every label as it was BEFORE the first edit. For each picture whose label has a
box but no points now, this puts back the oldest logged label in full (box + points): the boxes were shrunk only because the
viewer SHOWED them too big (it read the points as an outline), so the original box was the right one.

    python training_lab/data_tools/repair_pose_points.py crosswalk_detector            (dry run: shows what it would do)
    python training_lab/data_tools/repair_pose_points.py crosswalk_detector --apply
Never run --apply while that dataset trains.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from data_tools import location                                        # noqa: E402
from data_tools.common import DATASETS, LAB, load_yaml, read_yolo, read_yolo_tails, write_yolo   # noqa: E402

ACTIONS = LAB / "dataset_viewer_cache" / "actions.jsonl"


def oldest_points(model: str) -> dict[tuple[str, str], str]:
    """(split, picture) -> its oldest logged label text, when that one had keypoints."""
    out: dict[tuple[str, str], str] = {}
    if not ACTIONS.exists():
        return out
    tmp = Path(tempfile.gettempdir()) / "hk_repair_label.txt"           # never write inside a dataset just to parse
    for line in ACTIONS.read_text(encoding="utf-8").splitlines():
        try:
            act = json.loads(line)
        except ValueError:
            continue
        if act.get("model") != model or act.get("type") != "box":
            continue
        key = (act["split"], act["name"])
        if key in out:
            continue                                   # the log is in time order: the first one is the oldest
        tmp.write_text(act.get("before") or "", encoding="utf-8")
        tails = read_yolo_tails(tmp)
        if any(tails):
            out[key] = act["before"]
    tmp.unlink(missing_ok=True)
    return out


def repair(model: str, apply: bool = False) -> dict:
    if load_yaml(DATASETS / model / "data.yaml").get("kpt_shape") is None:
        raise SystemExit(f"{model} is not a pose dataset")
    if apply and model in location.busy():
        raise SystemExit(f"{model} is training right now: run this when it is finished")
    found = oldest_points(model)
    fixed, no_record, ok = [], [], 0
    for lbl in sorted((DATASETS / model / "labels").glob("*/*.txt")):
        boxes, tails = read_yolo(lbl), read_yolo_tails(lbl)
        if not boxes or all(tails):
            ok += 1
            continue
        key = (lbl.parent.name, lbl.stem + ".jpg")
        original = found.get(key)
        fixed.append(f"{key[0]}/{lbl.name}")
        if original:
            if apply:
                lbl.write_text(original, encoding="utf-8")
            continue
        # never logged with points (a box drawn new): the box's 4 corners, a guess to check by eye
        guess = [" ".join(f"{x:.6f} {y:.6f} 2" for x, y in ((cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2),
                                                             (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)))
                 for _c, cx, cy, w, h in boxes]
        no_record.append(f"{key[0]}/{lbl.name}")
        if apply:
            write_yolo(lbl, boxes, [t or guess[i] for i, t in enumerate(tails)])
    return {"model": model, "labels_ok": ok, "restored": len(fixed), "corners_guessed_from_box": no_record, "applied": apply,
            "sample": fixed[:5]}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit(1)
    print(json.dumps(repair(sys.argv[1], "--apply" in sys.argv), indent=2))
