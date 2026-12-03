"""
train_crosswalk.py - trains the crosswalk model (YOLO pose: box + 4 corners) on datasets/crosswalk_detector, exports it to ONNX and puts it
where the backend looks for it (hulikamote_backend/models/Crosswalk Models/crosswalk_detector.onnx; the old one is kept as *.bak.onnx).

    python scripts/train_crosswalk.py [--epochs 40] [--batch 8] [--wait-pid 1234 ...]      (run from training_lab/, backend venv)

--wait-pid: start only after these processes ended (e.g. another training on the GPU).
Starts from the local yolo11n.pt weights (repo root): nothing is downloaded. The backend picks the new model up after a restart.
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
DATA = ROOT / "datasets" / "crosswalk_detector" / "data.yaml"
DEST = REPO / "hulikamote_backend" / "models" / "Crosswalk Models" / "crosswalk_detector.onnx"


def wait_for(pids: list[int]) -> None:
    import psutil                                         # os.kill(pid, 0) would END the process on Windows
    while any(psutil.pid_exists(p) for p in pids):
        time.sleep(30)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--wait-pid", type=int, nargs="*", default=[])
    args = ap.parse_args()
    if not DATA.exists():
        raise SystemExit("Make the dataset first: python scripts/make_crosswalk_dataset.py")
    if args.wait_pid:
        print(f"[wait] for {args.wait_pid}", flush=True)
        wait_for(args.wait_pid)
    from ultralytics import YOLO
    model = YOLO("yolo11n-pose.yaml").load(str(REPO / "yolo11n.pt"))      # pose head, backbone from the local detection weights
    model.train(data=str(DATA), epochs=args.epochs, imgsz=args.imgsz, batch=args.batch, workers=0, plots=False,
                project=str(ROOT / "runs" / "crosswalk_detector"), name="train", exist_ok=False, patience=15)
    best = Path(model.trainer.best)
    onnx = Path(YOLO(str(best)).export(format="onnx", imgsz=args.imgsz, opset=12, simplify=False))
    DEST.parent.mkdir(parents=True, exist_ok=True)
    if DEST.exists():
        shutil.copy2(DEST, DEST.with_suffix(".bak.onnx"))
    shutil.copy2(onnx, DEST)
    print(f"[done] {best} -> {DEST}", flush=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
