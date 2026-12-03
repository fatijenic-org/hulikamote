"""snapshot_location.py - where the evidence photos are kept: the choice, the fallback, the photo move, and the settings endpoints."""
import sys
import time
from pathlib import Path

import numpy as np
import pytest

import snapshot_location as sl


@pytest.fixture
def loc(tmp_path, monkeypatch):
    """The module pointed at a temporary 'this PC' folder, so no test touches the real snapshots or the real choice."""
    local = tmp_path / "local"
    local.mkdir()
    monkeypatch.setattr(sl, "CONFIG_PATH", tmp_path / "choice.json")
    monkeypatch.setattr(sl, "MOVE_PATH", tmp_path / "move.json")
    monkeypatch.setattr(sl, "MOVE_LOG", tmp_path / "move.log")
    monkeypatch.setattr(sl, "LOCAL_ROOT", local)
    monkeypatch.setattr(sl, "ACTIVE_ROOT", local)
    monkeypatch.setattr(sl, "FALLBACK_REASON", "")
    monkeypatch.setattr(sl, "_free_gb", lambda _p: 100.0)     # the real disk may be nearly full: the tests must not depend on it
    sl._progress_cache.update(at=0.0, left=None)
    return tmp_path


def _unusable(tmp_path) -> str:
    """A folder that can never be made: its parent is a file (stands for an unplugged drive)."""
    blocker = tmp_path / "not_a_folder"
    blocker.write_text("x")
    return str(blocker / "snapshots")


def test_default_is_this_pc(loc):
    st = sl.status()
    assert st["chosen"] == "" and st["using_fallback"] is False and st["restart_needed"] is False
    assert sl.evidence_dir() == sl.LOCAL_ROOT / "evidence"


def test_a_chosen_folder_is_kept_as_the_default_and_a_restart_is_needed(loc):
    drive = loc / "drive" / "snapshots"
    st = sl.set_location(str(drive))
    assert drive.is_dir() and sl.configured() == str(drive)
    assert st["restart_needed"] is True                       # this running backend still writes to the old place
    assert sl.set_location("")["chosen"] == ""                # back to this PC


def test_a_folder_that_cannot_be_used_is_refused_and_nothing_changes(loc):
    with pytest.raises(ValueError):
        sl.set_location(_unusable(loc))
    assert sl.configured() == ""
    assert sl.check(_unusable(loc))["ok"] is False
    assert sl.check("relative/path")["ok"] is False


def test_a_missing_drive_at_start_falls_back_to_this_pc_with_a_reason(loc):
    sl.CONFIG_PATH.write_text('{"dir": %s}' % __import__("json").dumps(_unusable(loc)), encoding="utf-8")
    folder, why = sl._resolve()
    assert folder == sl.LOCAL_ROOT and why


def test_the_snapshots_address_also_looks_in_this_pcs_folder(loc, monkeypatch):
    drive = loc / "drive"
    drive.mkdir()
    monkeypatch.setattr(sl, "ACTIVE_ROOT", drive)
    assert sl.read_roots() == [drive, sl.LOCAL_ROOT]


def test_a_full_folder_is_refused(loc, monkeypatch):
    monkeypatch.setattr(sl, "_free_gb", lambda _p: 0.5)
    assert "free" in sl.check(str(loc / "small"))["reason"]


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="the photo move uses robocopy")
def test_the_photos_are_really_moved_and_the_old_place_is_emptied(loc):
    evidence = sl.LOCAL_ROOT / "evidence" / "forensic" / "t1"
    evidence.mkdir(parents=True)
    for n in range(5):
        (evidence / f"{n}.jpg").write_bytes(b"photo" * 100)
    drive = loc / "drive"
    sl.start_move(sl.LOCAL_ROOT, drive)
    deadline = time.time() + 40
    while sl.move_progress()["state"] == "running" and time.time() < deadline:
        time.sleep(0.5)
    progress = sl.move_progress()
    assert progress["state"] == "done" and progress["percent"] == 100 and progress["left"] == 0
    assert sorted(p.name for p in (drive / "evidence" / "forensic" / "t1").iterdir()) == [f"{n}.jpg" for n in range(5)]
    assert not (sl.LOCAL_ROOT / "evidence").exists() or not any((sl.LOCAL_ROOT / "evidence").rglob("*.jpg"))


def test_moving_with_no_photos_is_not_an_error(loc):
    assert sl.start_move(sl.LOCAL_ROOT, loc / "drive") == {"state": "nothing"}


def test_a_photo_is_kept_on_this_pc_when_the_chosen_drive_stops_answering(loc, monkeypatch):
    from yolo_inference import YoloInference
    gone = Path(_unusable(loc))                               # the drive: a folder that cannot be written
    monkeypatch.setattr(sl, "ACTIVE_ROOT", gone)
    frame = np.zeros((40, 60, 3), np.uint8)
    url = YoloInference.save_snapshot(frame, gone / "evidence")
    assert url.startswith("snapshots/evidence/")
    assert (sl.LOCAL_ROOT / "evidence" / Path(url).name).is_file()


@pytest.mark.anyio
async def test_the_dashboard_can_read_check_and_set_the_location(ac, loc, monkeypatch):
    monkeypatch.setattr("routers.settings._snapshots_busy", lambda: "")
    body = (await ac.get("/settings/snapshots")).json()
    assert {"chosen", "active", "using_fallback", "restart_needed", "free_gb", "move"} <= set(body)
    assert (await ac.post("/settings/snapshots/check", json={"dir": _unusable(loc)})).json()["ok"] is False
    bad = await ac.post("/settings/snapshots", json={"dir": _unusable(loc)})
    assert bad.status_code == 400 and sl.configured() == ""
    drive = str(loc / "drive")
    good = await ac.post("/settings/snapshots", json={"dir": drive})
    assert good.status_code == 200 and good.json()["chosen"] == drive and sl.configured() == drive


@pytest.mark.anyio
async def test_the_location_cannot_change_while_a_run_is_going(ac, loc, monkeypatch):
    monkeypatch.setattr("routers.settings._snapshots_busy", lambda: "The Live Monitor is running. Stop it first.")
    r = await ac.post("/settings/snapshots", json={"dir": str(loc / "drive")})
    assert r.status_code == 409 and "Live Monitor" in r.json()["detail"] and sl.configured() == ""
