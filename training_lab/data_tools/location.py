"""
location.py - Where each dataset is stored: on the laptop or on the external hard drive.

training_lab/datasets/ always stays the one folder every tool reads (trainers, Labeller, Datasets tab, harvest).
A dataset kept on the drive is a Windows junction there:  training_lab/datasets/<name>  ->  A:/huli-kamote/datasets/<name>.
Programs and git cannot tell a junction from a normal folder, so no other code needs to know where the pictures really are.

Moving a dataset:
  1. copy every file to the other place (robocopy), 2. check that file count and bytes match,
  3. switch training_lab/datasets/<name> to the new place, 4. KEEP the old copy as a backup:
       laptop -> drive: the laptop copy goes to training_lab/_datasets_laptop_copy/<name>/  (delete it yourself when happy)
       drive -> laptop: the drive copy stays where it was (A:/huli-kamote/datasets/<name>)
A dataset that is training right now is skipped (its trainer reads those files).

CLI:  python training_lab/data_tools/location.py [show | drive | laptop] [names ...]
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
DATASETS = LAB / "datasets"
DRIVE = Path(os.environ.get("HK_DRIVE_DATASETS", "A:/huli-kamote/datasets"))
LAPTOP_COPY = LAB / "_datasets_laptop_copy"

# trainer script -> the datasets it reads (train.py names its dataset with --model <name>)
_TRAINER_READS = {"train_reid.py": ("reid", "reid_public"), "train_crosswalk.py": ("crosswalk_detector", "crosswalk_synth"),
                  "train_ocr.py": ("plate_ocr",), "train_realesrgan.py": ("sr_plates",)}


def is_junction(p: Path) -> bool:
    try:
        return p.is_junction() if hasattr(p, "is_junction") else bool(os.readlink(p))
    except (OSError, ValueError):
        return False


def target_of(p: Path) -> Path | None:
    try:
        return Path(os.readlink(p)) if is_junction(p) else None
    except OSError:
        return None


def drive_ok() -> bool:
    return DRIVE.anchor != "" and Path(DRIVE.anchor).exists()


def names() -> list[str]:
    return sorted(p.name for p in DATASETS.iterdir() if (p.is_dir() or is_junction(p)) and not p.name.startswith(".")) if DATASETS.is_dir() else []


def busy() -> set[str]:
    """Datasets a running trainer reads right now."""
    try:
        import psutil
    except ImportError:
        return set()
    out: set[str] = set()
    for proc in psutil.process_iter(["cmdline"]):
        cmd = " ".join(proc.info.get("cmdline") or [])
        if "train.py" in cmd and "--model" in cmd:
            parts = cmd.split()
            if "--model" in parts and parts.index("--model") + 1 < len(parts):
                out.add(parts[parts.index("--model") + 1])
        for script, reads in _TRAINER_READS.items():
            if script in cmd:
                out.update(reads)
    return out


def where(name: str) -> dict:
    p = DATASETS / name
    t = target_of(p)
    if t is None:
        return {"name": name, "on": "laptop", "path": str(p), "reachable": p.is_dir()}
    return {"name": name, "on": "drive", "path": str(t).replace("\\", "/"), "reachable": t.is_dir()}


def show() -> dict:
    b = busy()
    return {"drive": str(DRIVE).replace("\\", "/"), "drive_connected": drive_ok(),
            "datasets": [{**where(n), "training": n in b} for n in names()]}


def _count(folder: Path) -> tuple[int, int]:
    n = size = 0
    for root, _dirs, files in os.walk(folder):
        for f in files:
            n += 1
            try:
                size += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return n, size


def _copy(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["robocopy", str(src), str(dst), "/E", "/COPY:DAT", "/DCOPY:T", "/R:2", "/W:2", "/MT:8",
                        "/NFL", "/NDL", "/NP", "/NJH", "/NJS"], capture_output=True, text=True)
    if r.returncode >= 8:                              # robocopy: 0-7 = success (with or without copies), 8+ = failure
        raise OSError(f"copy failed (robocopy {r.returncode}): {(r.stdout + r.stderr).strip()[-300:]}")


def _check_same(src: Path, dst: Path) -> None:
    a, b = _count(src), _count(dst)
    if a != b:
        raise OSError(f"copy check failed: {a[0]} files / {a[1]} bytes there, {b[0]} files / {b[1]} bytes here")


def move(name: str, to: str, log=print) -> dict:
    """Move one dataset to 'drive' or 'laptop'. Returns what happened."""
    if to not in ("drive", "laptop"):
        raise ValueError("to must be 'drive' or 'laptop'")
    link = DATASETS / name
    now = where(name)
    if now["on"] == to:
        return {"name": name, "result": f"already on the {to}"}
    if name in busy():
        return {"name": name, "result": "skipped: it is training right now"}
    if not drive_ok():
        raise OSError(f"the hard drive {DRIVE.anchor} is not connected")
    if to == "drive":
        dst = DRIVE / name
        if dst.exists() and any(dst.iterdir()):
            raise OSError(f"{dst} already exists and is not empty: move or rename it first")
        log(f"[{name}] copying to {dst} ...")
        try:
            _copy(link, dst)
            _check_same(link, dst)
        except Exception:
            shutil.rmtree(dst, ignore_errors=True)      # only the half copy we just made; the laptop folder is untouched
            raise
        LAPTOP_COPY.mkdir(parents=True, exist_ok=True)
        backup = LAPTOP_COPY / name
        if backup.exists():
            backup = LAPTOP_COPY / f"{name}_{time.strftime('%Y%m%d_%H%M%S')}"
        try:
            os.replace(link, backup)                    # same disk: instant; the laptop copy is kept as a backup
        except OSError as e:                            # a program has a file open in it: leave everything as it was
            shutil.rmtree(dst, ignore_errors=True)
            raise OSError(f"{name} is in use by another program (close the Datasets tab / helpers and try again): {e}") from e
        try:
            _junction(link, dst)
        except Exception:
            os.replace(backup, link)                    # put it back as it was
            raise
        return {"name": name, "result": "moved to the drive", "laptop_copy": str(backup)}
    src = target_of(link)
    if src is None or not src.is_dir():
        raise OSError(f"{name}: the drive copy is not reachable")
    tmp = DATASETS / f".{name}_incoming"
    log(f"[{name}] copying to the laptop ...")
    _copy(src, tmp)
    _check_same(src, tmp)
    os.rmdir(link)                                      # removes only the junction, never the drive files
    os.replace(tmp, link)
    return {"name": name, "result": "moved to the laptop", "drive_copy_kept": str(src)}


def _junction(link: Path, target: Path) -> None:
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    if r.returncode != 0 or not is_junction(link):
        raise OSError(f"could not make the link: {(r.stdout + r.stderr).strip()}")


# ── background job (the Datasets tab starts it and polls it) ──
_job: dict = {"state": "idle"}
_job_lock = threading.Lock()


def job() -> dict:
    with _job_lock:
        return dict(_job)


def start(to: str, which: list[str] | None = None) -> dict:
    with _job_lock:
        if _job.get("state") == "running":
            raise RuntimeError("a move is already running")
        todo = [n for n in (which or names()) if where(n)["on"] != to]
        _job.clear()
        _job.update(state="running", to=to, todo=todo, done=[], current=None, error=None, started=time.time())

    def work():
        for n in todo:
            with _job_lock:
                _job["current"] = n
            try:
                res = move(n, to, log=lambda *_: None)
            except Exception as e:                      # one failed dataset does not stop the others
                res = {"name": n, "result": f"failed: {e}"}
            with _job_lock:
                _job["done"].append(res)
        with _job_lock:
            _job.update(state="finished", current=None, finished=time.time())

    threading.Thread(target=work, daemon=True, name="dataset-move").start()
    return job()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    if cmd == "show":
        s = show()
        print(f"drive {s['drive']} connected={s['drive_connected']}")
        for d in s["datasets"]:
            print(f"  {d['name']:<22} {d['on']:<7} {'TRAINING ' if d['training'] else ''}{'' if d['reachable'] else 'NOT REACHABLE '}{d['path']}")
    elif cmd in ("drive", "laptop"):
        for n in (sys.argv[2:] or names()):
            print(move(n, cmd))
    else:
        print(__doc__)
