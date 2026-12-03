"""
make_mirror_dataset.py - the first training set for the side-mirror model (Models > Side mirrors).

    python scripts/make_mirror_dataset.py            (run from training_lab/; adds only what is missing, never deletes)

Source: the motorcycle crops in datasets/cabin_specialist that have side_mirror boxes (class 4). Each picture is COPIED (the cabin set is
not changed) with only its mirror boxes, renumbered to class 0. The cabin set kept all of them in train, so the cabin model could never be
scored on mirrors; here each photo goes to train / val / test (80 / 10 / 10) by its name, the same way every time, so near-copies of one
photo never sit on both sides.

New mirror pictures come from the Labeller ("Side mirror (motorcycles)"), which now sends straight into datasets/mirror_specialist.
Pictures of motorcycles with NO mirror are worth adding too (an empty label file = "no mirror here").
"""
import shutil
import sys
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LAB))
from data_tools.common import DATASETS, IMAGE_EXT, group_key, read_yolo, split_for, write_yolo   # noqa: E402

SRC = DATASETS / "cabin_specialist"
OUT = DATASETS / "mirror_specialist"
MIRROR = 4                                            # side_mirror in the cabin dataset

DATA_YAML = """# Side-mirror detector (Models > Side mirrors). Motorcycle crops; box each mirror (glass and housing, not the stalk).
# Missing Side Mirror counts the mirrors found on a motorcycle. First set: the mirror boxes of the cabin dataset
# (scripts/make_mirror_dataset.py); the Labeller's "Side mirror (motorcycles)" target adds to it.

path: datasets/mirror_specialist
train: images/train
val: images/val
test: images/test

nc: 1
names:
  0: side_mirror
"""


def main() -> None:
    for split in ("train", "val", "test"):
        (OUT / "images" / split).mkdir(parents=True, exist_ok=True)
        (OUT / "labels" / split).mkdir(parents=True, exist_ok=True)
    if not (OUT / "data.yaml").exists():
        (OUT / "data.yaml").write_text(DATA_YAML, encoding="utf-8")
    added = {"train": 0, "val": 0, "test": 0}
    skipped = 0
    for lbl in sorted((SRC / "labels").glob("*/*.txt")):
        mirrors = [(0, *b[1:]) for b in read_yolo(lbl) if b[0] == MIRROR]
        if not mirrors:
            continue
        img = next((p for p in (SRC / "images" / lbl.parent.name).glob(lbl.stem + ".*") if p.suffix.lower() in IMAGE_EXT), None)
        if img is None:
            continue
        split = split_for(group_key(img.name))
        dst = OUT / "images" / split / img.name
        if dst.exists():
            skipped += 1
            continue
        shutil.copy2(img, dst)
        write_yolo(OUT / "labels" / split / f"{lbl.stem}.txt", mirrors)
        added[split] += 1
    print(f"added {sum(added.values())} pictures {added}, already there {skipped} -> {OUT}")


if __name__ == "__main__":
    main()
