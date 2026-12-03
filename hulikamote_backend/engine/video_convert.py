"""
video_convert.py - make any video the Live Monitor is given readable, without the user doing anything.

Files:   check() looks at a file. When OpenCV cannot read it well (a CCTV recorder export such as Dahua .dav or raw .264,
         a broken frame count, a phone video whose frame rate changes), CONVERTER turns it into a plain H.264 .mp4 once,
         in the background, and keeps it (snapshots/converted/<fingerprint>.mp4). The same video is never converted twice.
Streams: a stream never ends, so it cannot be converted first. When OpenCV cannot open or decode a stream (an H.265
         camera, an unusual RTMP / UDP feed), FfmpegPipe lets the ffmpeg program read it and hands over plain pictures.
         camera_source.py switches to it by itself.

Only the video INPUT is touched here: what the pipeline gets is the same pictures, so detection is not affected.
"""
import json
import subprocess
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from clip_cutter import probe, progress_from_line
from engine.video_fingerprint import fingerprint

PLAIN_EXT = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
# CCTV recorder exports and other containers OpenCV often reads badly: always converted.
RECORDER_EXT = {".dav", ".264", ".h264", ".265", ".h265", ".hevc", ".ts", ".m2ts", ".mts", ".mpg", ".mpeg", ".vob",
                ".3gp", ".flv", ".wmv", ".asf", ".m4v", ".dvr", ".mod"}
ACCEPTED_EXT = PLAIN_EXT | RECORDER_EXT
CACHE_DIR = Path(__file__).resolve().parent.parent / "snapshots" / "converted"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)      # no black console window on Windows


# ─── files ───────────────────────────────────────────────────────────────────

def _frame_rates(path: Path) -> tuple[float, float]:
    """(declared fps, average fps) from ffprobe; (0, 0) when ffprobe cannot tell."""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate,avg_frame_rate",
           "-of", "json", str(path)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
        stream = (json.loads(out.stdout or "{}").get("streams") or [{}])[0]
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0.0, 0.0

    def rate(text):
        num, _, den = str(text or "0/1").partition("/")
        try:
            return float(num) / float(den or 1)
        except (ValueError, ZeroDivisionError):
            return 0.0
    return rate(stream.get("r_frame_rate")), rate(stream.get("avg_frame_rate"))


def check(path) -> str | None:
    """Why this file must be converted before the Live Monitor uses it, in plain words; None when it plays as it is."""
    file = Path(path)
    if file.suffix.lower() in RECORDER_EXT:
        return "camera recorder format"
    cap = cv2.VideoCapture(str(file))
    try:
        if not cap.isOpened():
            return "cannot be opened"
        ok, _ = cap.read()
        if not ok:
            return "pictures cannot be read"
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    finally:
        cap.release()
    if not 1.0 < fps <= 120.0 or frames <= 0:
        return "length or speed unknown"
    declared, average = _frame_rates(file)
    if declared > 0 and average > 0 and abs(declared - average) / declared > 0.05:
        return "frame rate changes (phone video)"
    return None


def convert_command(source: Path, output: Path, encoder: str, fps: float) -> list[str]:
    """Plain H.264 .mp4, picture only, steady frame rate, a keyframe every second (seeking stays quick)."""
    rate = fps if 1.0 < fps <= 120.0 else 25.0
    head = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-i", str(source),
            "-map", "0:v:0", "-an", "-fps_mode", "cfr", "-r", f"{rate:.3f}", "-g", str(max(1, round(rate))), "-pix_fmt", "yuv420p"]
    if encoder == "nvenc":
        return head + ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "21", "-movflags", "+faststart", str(output)]
    return head + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart", str(output)]


class Converter:
    """One background conversion per video. A job: {"id", "state": working | ready | failed | cancelled, "progress": 0..1 or
    None (unknown length), "source", "output", "reason", "error", "name"}."""

    def __init__(self, cache_dir: Path = CACHE_DIR, popen=subprocess.Popen):
        self._dir, self._popen = cache_dir, popen
        self._jobs: dict[str, dict] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()

    def start(self, path, reason: str) -> dict:
        source = Path(path)
        mark = fingerprint(source)
        job_id = mark["hash"] if mark else f"{abs(hash(str(source))):x}"
        output = self._dir / f"{job_id}.mp4"
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job["state"] in ("working", "ready") and (job["state"] == "working" or output.exists()):
                return dict(job)
            job = {"id": job_id, "state": "working", "progress": 0.0, "source": str(source), "output": str(output),
                   "reason": reason, "error": "", "name": source.name}
            if output.exists():                                  # converted before: nothing to do
                job.update(state="ready", progress=1.0)
            self._jobs[job_id] = job
            if job["state"] == "working":
                threading.Thread(target=self._run, args=(job_id,), name=f"convert-{job_id}", daemon=True).start()
            return dict(job)

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def cancel(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job["state"] == "working":
                job["state"] = "cancelled"
            proc = self._procs.get(job_id)
        if proc and proc.poll() is None:
            proc.kill()
        return self.get(job_id)

    def _update(self, job_id: str, **fields) -> None:
        with self._lock:
            if self._jobs[job_id]["state"] != "cancelled":
                self._jobs[job_id].update(fields)

    def _run(self, job_id: str) -> None:
        job = self.get(job_id)
        source, output = Path(job["source"]), Path(job["output"])
        partial = output.with_suffix(".part.mp4")
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            info = probe(source)
            duration, fps = info["duration"], info["fps"]
        except ValueError:
            duration, fps = 0.0, 0.0                            # raw .264 often has no length: progress stays unknown
        if duration <= 0:
            self._update(job_id, progress=None)
        error = "ffmpeg could not convert this video"
        for encoder in ("nvenc", "x264"):                       # the graphics card first; the processor when it refuses
            try:
                proc = self._popen(convert_command(source, partial, encoder, fps), stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, creationflags=NO_WINDOW)
            except OSError as exc:
                error = f"Could not start ffmpeg: {exc}"
                break
            with self._lock:
                self._procs[job_id] = proc
            for line in proc.stdout:
                share = progress_from_line(line, duration)
                if share is not None:
                    self._update(job_id, progress=round(share, 3))
            code = proc.wait()
            if self.get(job_id)["state"] == "cancelled":
                partial.unlink(missing_ok=True)
                return
            if code == 0 and partial.exists() and partial.stat().st_size > 0:
                partial.replace(output)
                self._update(job_id, state="ready", progress=1.0)
                return
            error = (proc.stderr.read() or "").strip()[-300:] or error
        partial.unlink(missing_ok=True)
        self._update(job_id, state="failed", error=error)


CONVERTER = Converter()


# ─── streams ─────────────────────────────────────────────────────────────────

def probe_stream(url: str, timeout_s: float = 8.0) -> dict | None:
    """{width, height, fps, codec} of a stream's picture, from ffprobe; None when ffprobe cannot see a picture either."""
    cmd = ["ffprobe", "-v", "error", *(["-rtsp_transport", "tcp"] if url.startswith("rtsp") else []),
           "-rw_timeout", str(int(timeout_s * 1_000_000)), "-select_streams", "v:0",
           "-show_entries", "stream=width,height,avg_frame_rate,codec_name", "-of", "json", url]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s + 4, creationflags=NO_WINDOW)
        stream = (json.loads(out.stdout or "{}").get("streams") or [{}])[0]
        width, height = int(stream.get("width") or 0), int(stream.get("height") or 0)
        if not width or not height:
            return None
        num, _, den = str(stream.get("avg_frame_rate") or "0/1").partition("/")
        fps = float(num) / float(den) if float(den or 0) else 0.0
        return {"width": width, "height": height, "fps": fps if 1.0 < fps <= 120.0 else 25.0, "codec": stream.get("codec_name", "")}
    except (OSError, subprocess.SubprocessError, ValueError, ZeroDivisionError):
        return None


class FfmpegPipe:
    """Looks like a cv2.VideoCapture to camera_source.py, but the ffmpeg program reads the stream and sends raw BGR pictures
    down a pipe. Used only when OpenCV cannot read the stream itself."""

    def __init__(self, url: str, info: dict, popen=subprocess.Popen):
        self.width, self.height, self.fps, self.codec = info["width"], info["height"], info["fps"], info.get("codec", "")
        self._size = self.width * self.height * 3
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
               *(["-rtsp_transport", "tcp"] if url.startswith("rtsp") else []),
               "-fflags", "nobuffer", "-flags", "low_delay", "-rw_timeout", "5000000", "-i", url,
               "-map", "0:v:0", "-an", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"]
        try:
            self._proc = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=self._size * 2, creationflags=NO_WINDOW)
        except OSError:
            self._proc = None

    def isOpened(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def read(self):
        if not self.isOpened():
            return False, None
        data = self._proc.stdout.read(self._size)
        if not data or len(data) < self._size:
            return False, None
        return True, np.frombuffer(data, np.uint8).reshape(self.height, self.width, 3)

    def get(self, prop) -> float:
        return {cv2.CAP_PROP_FRAME_WIDTH: self.width, cv2.CAP_PROP_FRAME_HEIGHT: self.height, cv2.CAP_PROP_FPS: self.fps}.get(prop, 0.0)

    def release(self) -> None:
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.kill()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
            self._proc = None


def open_pipe(url: str) -> FfmpegPipe | None:
    """An FfmpegPipe for `url`, or None when ffmpeg cannot see a picture in it either."""
    info = probe_stream(url)
    if info is None:
        return None
    pipe = FfmpegPipe(url, info)
    if not pipe.isOpened():
        return None
    time.sleep(0.05)
    return pipe if pipe.isOpened() else None
