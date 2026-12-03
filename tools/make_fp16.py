"""
make_fp16.py - make half-precision (fp16) copies of the models the backend uses, for speed on the GPU.

For every active model in hulikamote_backend/models/model_manifest.json (and the people model yolov8n.onnx) it exports the model's own
training weights (best.pt) again with half=True and saves "<model>.fp16.onnx" NEXT TO the model. The backend uses such a copy only on the GPU,
only while it is newer than the model, and HK_FP16=0 turns it off (inference/providers.py). Nothing else is changed: the normal models stay.

It also writes "yolov8n_near320.onnx" (+ its .fp16 copy): the people model at 320 px with a free batch size, for the cuts around vehicles
(YoloInference.people_near runs all cuts of a picture in one call).

Run from the repo root (needs the GPU for half=True; takes about a minute per model):
    hulikamote_backend/venv/Scripts/python.exe tools/make_fp16.py            # all
    hulikamote_backend/venv/Scripts/python.exe tools/make_fp16.py --check    # also compare fp16 with fp32 boxes on one picture
"""
import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MODELS = REPO / "hulikamote_backend" / "models"
RUNS = REPO / "training_lab" / "runs"
PEOPLE_PT = REPO / "hulikamote_backend" / "yolov8n.pt"
NAME = re.compile(r"^(?P<model>.+?_(?:anchor|specialist))_(?P<run>.+)_(?P<date>\d{8})$")


def onnx_size(path: Path) -> int:
    import onnxruntime as ort
    return int(ort.InferenceSession(str(path), providers=["CPUExecutionProvider"]).get_inputs()[0].shape[-1])


def weights_for(onnx_path: Path) -> Path | None:
    """The best.pt a deployed model was exported from (category/<model>_<run>_<date>.onnx -> runs/<model>/<run>/weights/best.pt)."""
    if onnx_path.name == "yolov8n.onnx":
        return PEOPLE_PT if PEOPLE_PT.exists() else None
    m = NAME.match(onnx_path.stem)
    if not m:
        return None
    pt = RUNS / m["model"] / m["run"] / "weights" / "best.pt"
    return pt if pt.exists() else None


def export(pt: Path, out: Path, imgsz: int, half: bool, dynamic: bool = False) -> bool:
    """Export pt -> out in a temp folder (Ultralytics writes next to the .pt; the run folders are left alone)."""
    from ultralytics import YOLO
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / pt.name
        shutil.copy2(pt, src)
        try:
            made = YOLO(str(src)).export(format="onnx", imgsz=imgsz, half=half, dynamic=dynamic, simplify=True, device=0)
        except Exception as exc:
            print(f"  [skip] {out.name}: {exc}")
            return False
        shutil.move(str(made), str(out))
    print(f"  [ok] {out.relative_to(REPO)}")
    return True


def check(fp32: Path, fp16: Path, picture: Path | None) -> None:
    """Run both on one picture and print how far the strongest boxes are apart (pixels of the model input)."""
    import numpy as np
    import onnxruntime as ort
    import cv2
    size = onnx_size(fp32)
    img = cv2.imread(str(picture)) if picture else None
    if img is None:
        img = np.random.default_rng(0).integers(0, 255, (size, size, 3), dtype=np.uint8)
    blob = cv2.resize(img, (size, size))[:, :, ::-1].astype(np.float32).transpose(2, 0, 1)[None] / 255.0
    prov = [("CUDAExecutionProvider", {"device_id": 0}), "CPUExecutionProvider"]
    a = ort.InferenceSession(str(fp32), providers=prov)
    b = ort.InferenceSession(str(fp16), providers=prov)
    pa = a.run(None, {a.get_inputs()[0].name: blob})[0][0]
    pb = b.run(None, {b.get_inputs()[0].name: blob.astype(np.float16)})[0][0].astype(np.float32)
    if pa.shape[0] < pa.shape[1]:
        pa, pb = pa.T, pb.T
    top = np.argsort(-pa[:, 4:].max(1))[:20]
    box = np.abs(pa[top, :4] - pb[top, :4]).max()
    score = np.abs(pa[top, 4:].max(1) - pb[top, 4:].max(1)).max()
    print(f"  [check] {fp16.name}: strongest 20 boxes differ by at most {box:.2f} px, scores by {score:.4f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="compare fp16 with fp32 on one picture")
    ap.add_argument("--picture", type=Path, help="picture for --check (default: random pixels)")
    args = ap.parse_args()
    manifest = json.loads((MODELS / "model_manifest.json").read_text(encoding="utf-8"))
    targets = [MODELS / rel for rel in manifest.get("active_models", {}).values()]
    targets.append(MODELS / "Vehicle Detectors" / "yolov8n.onnx")
    for onnx in targets:
        if not onnx.exists():
            print(f"[skip] {onnx.name}: not found")
            continue
        pt = weights_for(onnx)
        if pt is None:
            print(f"[skip] {onnx.name}: its training weights (best.pt) were not found")
            continue
        print(f"[model] {onnx.relative_to(MODELS)}  <- {pt.relative_to(REPO)}")
        out = onnx.with_name(onnx.stem + ".fp16.onnx")
        if export(pt, out, onnx_size(onnx), half=True) and args.check:
            check(onnx, out, args.picture)
    # The people model for the cuts around vehicles: 320 px, free batch size.
    if PEOPLE_PT.exists():
        near = MODELS / "Vehicle Detectors" / "yolov8n_near320.onnx"
        print("[model] people model for the cuts around vehicles (320 px, batch)")
        if export(PEOPLE_PT, near, 320, half=False, dynamic=True):
            export(PEOPLE_PT, near.with_name("yolov8n_near320.fp16.onnx"), 320, half=True, dynamic=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
