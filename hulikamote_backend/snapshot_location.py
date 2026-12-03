"""
snapshot_location.py - where the snapshots folder (the evidence photos) lives.

Default: hulikamote_backend/snapshots on this PC. The operator can choose another folder (for example a folder on an external drive) in the
Live Setup. The choice is kept in snapshot_location.json next to the backend, so it is the default for every later run.

Every process that needs the folder (the backend, the plate worker) reads that file when it STARTS, so a new location applies after the next
backend restart. The photos that were saved before can be moved to the new place in the background (robocopy /MOVE: it can be repeated, a
photo is only removed from the old place after it is copied, and a drive that drops in the middle leaves the rest where it was).

When the chosen folder cannot be used (drive unplugged, read-only, no right to write) the backend uses this PC's folder instead and says
so (status()["using_fallback"]). Nothing crashes and nothing is lost; the dashboard shows the reason.
"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
LOCAL_ROOT = BACKEND_DIR / "snapshots"
CONFIG_PATH = BACKEND_DIR / "snapshot_location.json"          # {"dir": "<folder>"}; "" or missing = this PC
MOVE_PATH = BACKEND_DIR / "snapshot_move.json"                # the photo move that runs (or ran last): {pid, src, dst, started, total, finished}
MOVE_LOG = BACKEND_DIR / "snapshot_move.log"
MIN_FREE_GB = 2.0                                             # a folder with less room than this is refused
_DETACHED = 0x00000008 | 0x00000200                           # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: the move survives a closed terminal


def configured() -> str:
    """The folder the operator chose ('' = this PC's own folder)."""
    try:
        return str(json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("dir") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""


def usable(folder: Path) -> tuple[bool, str]:
    """Can photos be written in [folder]? (made when missing; a write test, because a drive can be mounted and still read-only)."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".write_test_{os.getpid()}"
        probe.write_bytes(b"ok")
        probe.unlink()
    except OSError as exc:
        return False, f"{exc.strerror or exc}"
    return True, ""


def _resolve() -> tuple[Path, str]:
    """(the folder in use, why the chosen one was not used or '')."""
    chosen = configured()
    if not chosen:
        return LOCAL_ROOT, ""
    ok, why = usable(Path(chosen))
    return (Path(chosen), "") if ok else (LOCAL_ROOT, why or "the folder cannot be used")


ACTIVE_ROOT, FALLBACK_REASON = _resolve()                     # decided once per process start (a restart applies a change)


def root() -> Path:
    """The snapshots folder this process uses."""
    return ACTIVE_ROOT


def evidence_dir() -> Path:
    """Where the evidence photos are written (and where the forensic runs live)."""
    return ACTIVE_ROOT / "evidence"


def read_roots() -> list[Path]:
    """The folders the /snapshots address looks in: the one in use, then this PC's own (photos from before the location changed)."""
    return [ACTIVE_ROOT] if ACTIVE_ROOT == LOCAL_ROOT else [ACTIVE_ROOT, LOCAL_ROOT]


def _free_gb(folder: Path) -> float | None:
    probe = folder
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        return round(shutil.disk_usage(probe).free / 1024 ** 3, 1)
    except OSError:
        return None


def folder_stats(folder: Path, cap_seconds: float = 25.0) -> dict:
    """{files, gb, complete}: what is in [folder] (the walk stops after [cap_seconds] on a very slow disk: complete is False then)."""
    start, files, size = time.time(), 0, 0
    complete = True
    stack = [str(folder)]
    while stack:
        if time.time() - start > cap_seconds:
            complete = False
            break
        try:
            with os.scandir(stack.pop()) as entries:
                for e in entries:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    else:
                        files += 1
                        try:
                            size += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
        except OSError:
            continue
    return {"files": files, "gb": round(size / 1024 ** 3, 2), "complete": complete}


def status() -> dict:
    """What the dashboard shows: where photos go now, what was chosen, and whether the chosen folder answers right now."""
    chosen = configured()
    now_ok, now_why = usable(ACTIVE_ROOT)
    return {
        "chosen": chosen,
        "active": str(ACTIVE_ROOT),
        "local": str(LOCAL_ROOT),
        "using_fallback": bool(chosen) and ACTIVE_ROOT == LOCAL_ROOT,
        "fallback_reason": FALLBACK_REASON,
        "restart_needed": Path(chosen or LOCAL_ROOT) != ACTIVE_ROOT,   # the choice differs from what this running backend uses
        "writable_now": now_ok,
        "problem_now": now_why,
        "free_gb": _free_gb(ACTIVE_ROOT),
        "moving": move_progress().get("state") == "running",
    }


def check(folder: str) -> dict:
    """Is [folder] fit to keep the photos? {ok, reason, free_gb}."""
    folder = (folder or "").strip()
    if not folder:
        return {"ok": True, "reason": "", "free_gb": _free_gb(LOCAL_ROOT), "this_pc": True}
    path = Path(folder)
    if not path.is_absolute():
        return {"ok": False, "reason": "Use the full path of a folder, like D:\\snapshots.", "free_gb": None}
    ok, why = usable(path)
    free = _free_gb(path)
    if not ok:
        return {"ok": False, "reason": f"This folder cannot be used: {why}.", "free_gb": free}
    if free is not None and free < MIN_FREE_GB:
        return {"ok": False, "reason": f"Only {free} GB are free there. At least {MIN_FREE_GB:g} GB are needed.", "free_gb": free}
    return {"ok": True, "reason": "", "free_gb": free}


def set_location(folder: str) -> dict:
    """Keep the choice ('' = this PC). A folder that cannot be used is a ValueError and nothing changes. Applies after a backend restart."""
    info = check(folder)
    if not info["ok"]:
        raise ValueError(info["reason"])
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"dir": (folder or "").strip()}, indent=2), encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)                              # a crash in the middle never leaves a half-written choice
    return status()


# ── moving the photos already saved ───────────────────────────────────────────────────────────────────────────────

def _pid_running(pid: int) -> bool:
    try:
        import psutil
        return psutil.pid_exists(pid) and "robocopy" in psutil.Process(pid).name().lower()
    except Exception:
        return False


def _read_move() -> dict:
    try:
        return json.loads(MOVE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def start_move(src_root: Path, dst_root: Path) -> dict:
    """Move [src_root]/evidence to [dst_root]/evidence in the background. ValueError when it cannot start."""
    src, dst = src_root / "evidence", dst_root / "evidence"
    if src.resolve() == dst.resolve():
        raise ValueError("The photos are already there.")
    if move_progress().get("state") == "running":
        raise ValueError("A move is already running.")
    if not src.is_dir():
        return {"state": "nothing"}                           # no photos yet: nothing to move
    ok, why = usable(dst_root)
    if not ok:
        raise ValueError(f"The new folder cannot be used: {why}.")
    dst.mkdir(parents=True, exist_ok=True)
    stats = folder_stats(src)
    free = _free_gb(dst_root)
    if free is not None and stats["complete"] and stats["gb"] + MIN_FREE_GB > free:
        raise ValueError(f"The photos need {stats['gb']} GB but only {free} GB are free in the new folder.")
    cmd = ["robocopy", str(src), str(dst), "/E", "/MOVE", "/R:2", "/W:3", "/MT:8", "/NP", "/NFL", "/NDL", "/NJH", f"/LOG:{MOVE_LOG}"]
    try:
        proc = subprocess.Popen(cmd, creationflags=_DETACHED, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise ValueError(f"The move could not start: {exc}") from exc
    MOVE_PATH.write_text(json.dumps({"pid": proc.pid, "src": str(src), "dst": str(dst), "started": time.time(),
                                     "total": stats["files"], "finished": None}), encoding="utf-8")
    return move_progress()


_progress_cache: dict = {"at": 0.0, "left": None}


def move_progress() -> dict:
    """{state: none | running | done | stopped, total, left, percent, src, dst}. 'stopped': it ended with photos still in the old place
    (drive dropped, disk full): starting the move again carries on where it stopped."""
    info = _read_move()
    if not info:
        return {"state": "none"}
    running = _pid_running(int(info.get("pid") or 0))
    src = Path(info["src"])
    if running and time.time() - _progress_cache["at"] < 8.0 and _progress_cache["left"] is not None:
        left = _progress_cache["left"]                         # counting 150,000 files is slow: not more often than every 8 seconds
    else:
        left = folder_stats(src, cap_seconds=6.0)["files"] if src.exists() else 0
        _progress_cache.update(at=time.time(), left=left)
    total = max(int(info.get("total") or 0), left)
    percent = 100 if total == 0 else int(round(100 * (total - left) / total))
    if running:
        state = "running"
    else:
        state = "done" if left == 0 else "stopped"
        if info.get("finished") is None:
            info["finished"] = time.time()
            try:
                MOVE_PATH.write_text(json.dumps(info), encoding="utf-8")
            except OSError:
                pass
    return {"state": state, "total": total, "left": left, "percent": percent, "src": info["src"], "dst": info["dst"]}


def resume_move() -> dict:
    """Carry on a move that stopped with photos left in the old place (the same source and target). ValueError when there is none."""
    info = _read_move()
    if not info or move_progress().get("state") != "stopped":
        raise ValueError("There is no stopped move to continue.")
    return start_move(Path(info["src"]).parent, Path(info["dst"]).parent)


# ─── One folder per monitoring run ──────────────────────────────────────────────────────────────────────────────────────────
# Every photo is still saved in evidence/ (all screens find it there). While the Live Monitor runs, each photo ALSO gets a second name in
# runs/<date time> <source>/ : a hard link, the same file on the disk, so it takes no extra room. Deleting it in one place leaves the other.
# A restart of the same source within RUN_REJOIN_S (Apply, Refresh, a short drop) goes on in the same folder.
RUN_REJOIN_S = 180.0
_run: dict = {"folder": None, "label": "", "ended": 0.0}


def _safe_name(text: str) -> str:
    keep = "".join(c if c.isalnum() or c in " -_." else "_" for c in str(text or "").strip())
    return " ".join(keep.split())[:60] or "camera"


def begin_run(label: str) -> Path | None:
    """Start (or go on with) the folder of this monitoring run. Returns it, or None when it cannot be made (photos still save normally)."""
    name = _safe_name(label)
    folder = _run["folder"]
    if folder is not None and _run["label"] == name and time.time() - _run["ended"] <= RUN_REJOIN_S:
        _run["ended"] = float("inf")                                    # running again
        return folder
    folder = ACTIVE_ROOT / "runs" / f"{time.strftime('%Y-%m-%d %H%M%S')} {name}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        _run.update(folder=None, label="", ended=0.0)
        return None
    _run.update(folder=folder, label=name, ended=float("inf"))
    return folder


def end_run() -> None:
    """The monitoring stopped: a restart of the same source soon after goes on in the same folder."""
    if _run["folder"] is not None:
        _run["ended"] = time.time()


def file_into_run(photo: Path) -> None:
    """Give a saved evidence photo its second name in the current run's folder (only while a run is on; never raises)."""
    folder = _run["folder"]
    if folder is None or _run["ended"] != float("inf"):
        return
    try:
        if photo.parent.name != "evidence":                             # only evidence photos (not road pictures, references ...)
            return
        os.link(photo, folder / photo.name)
    except (OSError, ValueError):
        pass                                                            # another drive, a file system without links: the photo is still in evidence/
