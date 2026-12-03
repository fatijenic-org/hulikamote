"""
web.py - The check & label page: a tiny local web server (127.0.0.1 only) plus page.html.

Everything stays on this computer. Every request needs the one-time token printed in the
URL, so another web page open in your browser cannot talk to it.
"""
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config, ledger
from . import folder_labeller as folders
from . import video_harvest
from .accept import TrainingBusy, accept, training_models
from .cars import car_counts, car_detail, car_list, check_car, fill_cars
from .collect import COLLECT_VERSION, collect, refresh_suggestions
from .config import AUTOMATIC, CLASS_COLORS, CLASS_HELP, FOCUS_MODELS, MODELS, Paths, active_onnx, class_names, known_model
from .frames import task_video
from .pairs import answer_pair
from .sources import load_protected, review_counts
from .store import FOLDER_SOURCE, Store, clean_boxes

API_VERSION = 12       # 12 = the Labeller sends into training_lab/datasets by default (harvest__ names, keeps data.yaml); 11 = several videos in a row, batches of pictures (video/batches); 10 = finished pictures can be listed again (queue done=1); 9 = Harvest a video, several models, counts in the background; 8 = Harvest a video (one model); 7 = Harvest a video; 7 = Labeller-only targets (side mirror); 6 = send each picture right away; 5 = the Labeller (folder scan, export); the dashboard asks /api/ping and restarts a helper that is older than it needs

PAGE = Path(__file__).with_name("page.html")
ID_RE = re.compile(r"^[0-9a-f]{16}$")
TASK_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")      # an analysis id; it becomes a folder name, so nothing else is allowed
_COUNT_CACHE: dict = {}


def _count_files(folder: Path, ttl: float = 120.0) -> int:
    hit = _COUNT_CACHE.get(str(folder))
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    n = 0
    if folder.exists():
        with os.scandir(folder) as it:
            n = sum(1 for e in it if e.is_file())
    _COUNT_CACHE[str(folder)] = (time.time(), n)
    return n


def dataset_size(paths: Paths, model: str) -> int:
    import yaml
    try:
        cfg = yaml.safe_load((paths.datasets / model / "data.yaml").read_text(encoding="utf-8"))
        total = 0
        for key in ("train", "val"):
            if cfg.get(key):
                total += _count_files(paths.datasets / model / cfg[key])
        return total
    except Exception:
        return 0


def reid_cars(paths: Paths) -> int:
    """Cars with at least 2 photos (the matcher needs 5+)."""
    root = paths.datasets / "reid" / "images"
    n = 0
    if not root.exists():
        return 0
    for task in root.iterdir():
        if task.is_dir():
            n += sum(1 for car in task.iterdir() if car.is_dir() and sum(1 for _ in car.iterdir()) >= 2)
    return n


def safe_classes(paths: Paths, model: str) -> list[str]:
    try:
        return class_names(paths, model)
    except Exception:
        return []


class HarvestApp:
    """All the logic behind the page; the HTTP layer only routes to these methods."""

    def __init__(self, paths: Paths | None = None, store: Store | None = None):
        self.paths = paths or Paths()
        self.store = store or Store(self.paths)
        self._collect = {"running": False, "summary": None, "error": None, "task": None}
        self._live: dict[str, folders.Exporter] = {}      # "model:folder task" -> the exporter that sends each finished picture right away
        self._labeller = {"running": False, "kind": None, "summary": None, "error": None, "task": None}
        self._lock = threading.Lock()
        self._video = video_harvest.VideoHarvest(self.paths, self.store)
        self._needs = None            # (when, list) of video_harvest.needs, counted in the background
        self._needs_busy = False

    def _publish(self, busy: set | None = None) -> None:
        """Keep harvest_inbox/gallery.json (what the Forensic Analyzer's Harvest tab shows) current.
        It is a derived file, so a failure here must never break the page or the Training Lab."""
        try:
            from .gallery import write_gallery
            write_gallery(self.paths, self.store, busy=busy)
        except Exception:
            pass

    def board(self) -> dict:
        busy = training_models()
        models = []
        for key, spec in MODELS.items():
            c = self.store.counts(key)
            if c["needs_eyes"]:
                nxt = f"{c['needs_eyes']} pictures need your eyes."
            elif c["ready"]:
                nxt = f"{c['ready']} pictures are ready to add to the dataset."
            else:
                nxt = "Nothing waiting. Analyze more clips, then press Collect."
            onnx = active_onnx(self.paths, key)
            models.append({
                "key": key, "title": spec["title"], "does": spec["does"], "counts": c, "next": nxt,
                "training": key in busy, "model_file": onnx.name if onnx else None,
                "dataset_images": dataset_size(self.paths, key),
                "classes": safe_classes(self.paths, key), "help": CLASS_HELP.get(key, {}),
            })
        automatic = []
        for a in AUTOMATIC:
            count = (reid_cars(self.paths) if a["key"] == "reid"
                     else _count_files(self.paths.datasets / a["folder"]))
            automatic.append({"title": a["title"], "how": a["how"], "count": count, "need": a["need"],
                              "unit": a.get("unit", "pictures")})
        rules = [{"violation": v, **c} for v, c in sorted(review_counts(self.paths.db).items())]
        return {"models": models, "automatic": automatic, "rules": rules, "colors": CLASS_COLORS,
                "protected": len(load_protected(self.paths)), "collect": dict(self._collect)}

    @staticmethod
    def _task(task: str | None) -> str | None:
        if task in (None, ""):
            return None
        if not TASK_RE.match(task):
            raise ValueError(f"not an analysis id: {task!r}")
        return task

    def queue(self, model: str, limit: int = 200, task: str | None = None, done: bool = False) -> dict:
        """The pictures waiting for a human, most likely wrong first. `task` = only that one analysis.
        `done` = the pictures a person already finished (and not yet sent to a dataset), to look at or change them."""
        if not known_model(model):
            raise KeyError(model)
        task = self._task(task)
        items = self.store.items(model, ("ready", "skipped"), limit, task) if (done and task) else self.store.queue(model, limit, task)
        if task and task.startswith("folder_"):             # the Labeller's pictures stay in their folder: make this page showable
            items = folders.prepare(self.store, items)
        classes, help_ = safe_classes(self.paths, model), dict(CLASS_HELP.get(model, {}))
        return {"model": model, "classes": classes, "help": help_,
                "total": self.store.counts(model, task)["needs_eyes"],
                "items": [{"id": i.id, "state": i.state, "reason": i.reason, "boxes": i.boxes, "blur": i.blur,
                           "suggested": i.suggested, "violation": i.violation, "decision": i.decision,
                           "source": i.source, "width": i.width, "height": i.height, "priority": i.priority,
                           "task": i.task_id, "ticket": i.ticket_uid}
                          for i in items]}

    def session(self, task: str | None = None) -> dict:
        """What can be harvested from one analysis (or from all of them when `task` is empty)."""
        task = self._task(task)
        models = []
        for key, spec in MODELS.items():
            models.append({"key": key, "title": spec["title"], "does": spec["does"], "counts": self.store.counts(key, task),
                           "classes": safe_classes(self.paths, key), "help": CLASS_HELP.get(key, {})})
        for key, spec in FOCUS_MODELS.items():              # Labeller-only targets: never a tile in the Harvest tab
            models.append({"key": key, "title": spec["title"], "does": spec["does"], "counts": self.store.counts(key, task),
                           "classes": safe_classes(self.paths, key), "help": CLASS_HELP.get(key, {}), "labeller_only": True})
        return {"task": task, "collected": True if task is None else self.store.is_collected(task, COLLECT_VERSION),
                "protected": bool(task and task in load_protected(self.paths)),
                "has_video": None if task is None else task_video(self.paths, task) is not None,
                "pairs": self.store.pair_counts(task),
                "cars": car_counts(self.paths, self.store, task) if task else {"open": 0, "checked": 0, "split": 0},
                "collect": dict(self._collect), "models": models}

    def pairs(self, task: str | None = None) -> dict:
        """The "same car?" questions still open, likeliest first."""
        task = self._task(task)
        items = self.store.open_pairs(task)
        return {"task": task, "total": len(items),
                "items": [{"id": p.id, "kind": p.kind, "reason": p.reason, "score": p.score, "task": p.task_id}
                          for p in items]}

    def cars(self, task: str | None) -> dict:
        """Every ticketed car of one analysis that has photos to walk along."""
        task = self._task(task)
        if task is None:
            raise ValueError("an analysis is needed")
        return car_list(self.paths, self.store, task)

    def car(self, task: str | None, uid: str) -> dict:
        task = self._task(task)
        if task is None or not TASK_RE.match(uid or ""):
            raise ValueError("an analysis and a car are needed")
        return car_detail(self.paths, self.store, task, uid)

    def check(self, task: str | None, uid: str, different: list) -> dict:
        task = self._task(task)
        if task is None or not TASK_RE.match(uid or "") or not isinstance(different, list):
            raise ValueError("an analysis, a car and the photos of another car are needed")
        done = check_car(self.paths, self.store, task, uid, different)
        self._publish()
        return done

    def fill(self, task: str | None) -> dict:
        """"The rest are fine": every car nobody opened is filed as one car."""
        task = self._task(task)
        if task is None:
            raise ValueError("an analysis is needed")
        done = fill_cars(self.paths, self.store, task)
        self._publish()
        return done

    def answer(self, pair_id: str, answer: str) -> dict:
        pair = answer_pair(self.paths, self.store, pair_id, answer)
        self._publish()
        return {"counts": self.store.pair_counts(pair.task_id)}

    def save(self, item_id: str, boxes: list, blur: list | None = None) -> dict:
        item = self.store.get(item_id)
        if item is None:
            raise KeyError(item_id)
        n_classes = len(safe_classes(self.paths, item.model))
        if not n_classes:
            raise ValueError(f"no dataset definition for {item.model}")
        # the Labeller's own layer: areas to blur in the saved picture. They are not labels and have no class.
        areas = clean_boxes(blur, 1) if (blur is not None and item.source == FOLDER_SOURCE) else None
        saved = self.store.save_boxes(item_id, clean_boxes(boxes, n_classes), areas)
        live = self._live.get(f"{item.model}:{item.task_id}") if item.source == FOLDER_SOURCE else None
        if item.source == FOLDER_SOURCE and item.src_path and Path(item.src_path).is_file():
            try:                                           # remember this picture as labelled for this model, outside the inbox
                ledger.record(self.paths, item.model, sha1=ledger.digest(item.src_path), name=Path(item.src_path).name,
                              folder=str(Path(item.src_path).parent), size=Path(item.src_path).stat().st_size,
                              labels=len(saved.boxes), blur=len(saved.blur), status="labelled")
            except OSError:
                pass
        if live is not None:
            live.add(saved)                                 # a failure is counted in the totals; the label itself is safe
        self._publish()
        return {"counts": self.store.counts(item.model)}

    def skip(self, item_id: str) -> dict:
        item = self.store.get(item_id)
        if item is None:
            raise KeyError(item_id)
        self.store.skip(item_id)
        self._publish()
        return {"counts": self.store.counts(item.model)}

    def accept(self, model: str) -> dict:
        result = accept(self.paths, self.store, model)
        self._publish(busy=training_models())
        return result

    # ── the Labeller: every picture of a folder, one model, a clean dataset at the end ──
    def labeller_status(self, model: str, task: str | None = None) -> dict:
        if not known_model(model):
            raise KeyError(model)
        task = self._task(task)
        return {"model": model, "task": task, "job": dict(self._labeller),
                "counts": self.store.counts(model, task) if task else None}

    def _start_job(self, kind: str, task: str | None, work) -> dict:
        with self._lock:
            if self._labeller["running"]:
                raise ValueError("another Labeller job is still running: wait until it is done")
            self._labeller.update(running=True, kind=kind, summary=None, error=None, task=task)

        def run():
            try:
                self._labeller["summary"] = work()
                self._publish()
            except Exception as e:                           # shown on the page, never crashes the server
                self._labeller["error"] = f"{type(e).__name__}: {e}"
            finally:
                self._labeller["running"] = False

        threading.Thread(target=run, daemon=True).start()
        return dict(self._labeller)

    def labeller_scan(self, model: str, folder: str) -> dict:
        """List every picture under a folder in the background; poll labeller_status for the result."""
        if not known_model(model):
            raise KeyError(model)
        if not folder or not Path(folder).is_dir():
            raise ValueError(f"not a folder: {folder!r}")
        return self._start_job("scan", folders.folder_task(folder),
                               lambda: folders.scan(self.paths, self.store, model, folder))

    def labeller_suggest(self, model: str, task: str, n: int = 40, heads: bool = False, plates: bool = False) -> dict:
        """Pre-draw the deployed model's boxes (and, when asked, first-guess blur areas over heads and plates) on the next pictures."""
        task = self._task(task)
        if not known_model(model) or task is None:
            raise ValueError("a model and a folder are needed")
        return {"suggested": folders.suggest_batch(self.paths, self.store, model, task, max(1, min(int(n), 200)),
                                                    heads=bool(heads), plates=bool(plates))}

    def labeller_live(self, model: str, task: str, dest: str = "", move: bool = True) -> dict:
        """Turn "send each picture right away" on (a destination) or off (no destination) for one folder.
        Off returns the totals so far (and writes report.json)."""
        task = self._task(task)
        if not known_model(model) or task is None:
            raise ValueError("a model and a folder are needed")
        if not dest:
            exporter = self._live.pop(f"{model}:{task}", None)
            return {"live": False, "summary": exporter.finish() if exporter else None}
        if not Path(dest).is_absolute():
            raise ValueError("choose the folder to move the finished pictures to (a full path)")
        exporter = folders.Exporter(self.paths, self.store, model, task, dest, bool(move), keep_view=True)
        self._live[f"{model}:{task}"] = exporter
        return {"live": True, "dest": str(exporter.out)}

    def labeller_export(self, model: str, task: str, dest: str, move: bool = True) -> dict:
        """Write the clean dataset to [dest] and move the finished pictures there, in the background."""
        task = self._task(task)
        if not known_model(model) or task is None:
            raise ValueError("a model and a folder are needed")
        if not dest or not Path(dest).is_absolute():
            raise ValueError("choose the folder to move the finished pictures to (a full path)")
        return self._start_job("export", task, lambda: folders.export(self.paths, self.store, model, task, dest, bool(move)))

    # ── Harvest a video: one video in, pictures to label out (see video_harvest.py) ──
    def video_needs(self) -> dict:
        """What each model is short of, shortest first. Counting a big dataset takes a while, so it runs in the background:
        the models are listed at once (without numbers) and `ready` turns true when the numbers are in."""
        with self._lock:
            fresh = self._needs is not None and time.time() - self._needs[0] < 600
            if not fresh and not self._needs_busy:
                self._needs_busy = True

                def work():
                    try:
                        self._needs = (time.time(), video_harvest.needs(self.paths))
                    finally:
                        self._needs_busy = False

                threading.Thread(target=work, daemon=True, name="video-needs").start()
            cached = self._needs
        models = cached[1] if cached else [
            {"model": k, "title": v["title"], "does": v["does"], "classes": [], "goal": video_harvest.GOAL_PER_CLASS,
             "weakest": None, "short": 0, "need": ""} for k, v in {**MODELS, **FOCUS_MODELS}.items()]
        return {"models": models, "ready": cached is not None, "default_dest": str(self.paths.datasets)}   # straight into the datasets the Datasets tab shows

    def video_status(self) -> dict:
        return self._video.status()

    def video_batches(self, model: str) -> dict:
        """The batches of pictures made from videos for one model that still hold pictures not sent to a dataset yet."""
        if not known_model(model):
            raise KeyError(model)
        out = []
        for b in self.store.batches(model):
            waiting, finished, unsure = b["check"] + b["label"], b["ready"], b["skipped"]
            if waiting + finished == 0:
                continue                                       # nothing left to label or to send ("not sure" pictures stay out of training)
            out.append({"task": b["task"], "video": video_harvest.video_name(self.paths, b["task"]),
                        "number": int(b["task"][-3:]), "total": waiting + finished + unsure,
                        "waiting": waiting, "finished": finished, "unsure": unsure, "sent": b["accepted"]})
        return {"model": model, "batches": out}

    def video_start(self, models, videos) -> dict:
        return self._video.start(models, videos)

    def video_stop(self) -> dict:
        return self._video.stop()

    def start_collect(self, task: str | None = None) -> dict:
        """Gather pictures from the saved analyses in the background: one analysis, or all of them."""
        task = self._task(task)
        with self._lock:
            if self._collect["running"]:
                return dict(self._collect)
            self._collect.update(running=True, summary=None, error=None, task=task)

        def work():
            try:
                summary = collect(self.paths, self.store, task_ids=[task] if task else None)
                refresh_suggestions(self.paths, self.store)
                self._collect.update(summary=summary)
                self._publish(busy=training_models())
            except Exception as e:                                  # shown on the page, never crashes the server
                self._collect.update(error=f"{type(e).__name__}: {e}")
            finally:
                self._collect["running"] = False

        threading.Thread(target=work, daemon=True).start()
        return dict(self._collect)


def make_server(app: HarvestApp, port: int = 8765, token: str | None = None) -> ThreadingHTTPServer:
    token = token or secrets.token_urlsafe(16)

    class Handler(BaseHTTPRequestHandler):
        server_version = "Harvest"

        def log_message(self, *args):          # quiet
            pass

        def _send(self, status: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data) -> None:
            self._send(status, json.dumps(data).encode("utf-8"))

        def _allowed(self, q: dict) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            tok = (q.get("t") or [self.headers.get("X-Harvest-Token", "")])[0]
            return host in ("127.0.0.1", "localhost") and secrets.compare_digest(tok, token)

        def _route(self, method: str) -> None:
            self.server.last_request = time.time()
            url = urlparse(self.path)
            q = parse_qs(url.query)
            if not self._allowed(q):
                return self._json(403, {"error": "forbidden"})
            try:
                body = {}
                if method == "POST":
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length) or b"{}")
                path = url.path
                if method == "GET" and path == "/":
                    return self._send(200, PAGE.read_text(encoding="utf-8").encode("utf-8"), "text/html; charset=utf-8")
                if method == "GET" and path == "/api/board":
                    return self._json(200, app.board())
                if method == "GET" and path == "/api/queue":
                    return self._json(200, app.queue((q.get("model") or [""])[0], task=(q.get("task") or [None])[0], done=(q.get("done") or ["0"])[0] == "1"))
                if method == "GET" and path == "/api/session":
                    return self._json(200, app.session((q.get("task") or [None])[0]))
                if method == "GET" and path == "/api/cars":
                    return self._json(200, app.cars((q.get("task") or [None])[0]))
                if method == "GET" and path == "/api/car":
                    return self._json(200, app.car((q.get("task") or [None])[0], (q.get("uid") or [""])[0]))
                if method == "GET" and path == "/api/pairs":
                    return self._json(200, app.pairs((q.get("task") or [None])[0]))
                if method == "GET" and path.startswith("/img/"):
                    _, _, model, name = path.split("/", 3)
                    item_id = name.removesuffix(".jpg")
                    if not known_model(model) or not ID_RE.match(item_id):
                        return self._json(404, {"error": "not found"})
                    f = app.store.image_path(model, item_id)
                    if not f.exists():
                        return self._json(404, {"error": "not found"})
                    return self._send(200, f.read_bytes(), "image/jpeg")
                if method == "POST" and path == "/api/save":
                    return self._json(200, app.save(body["id"], body.get("boxes", []), body.get("blur")))
                if method == "POST" and path == "/api/skip":
                    return self._json(200, app.skip(body["id"]))
                if method == "POST" and path == "/api/cars/fill":
                    return self._json(200, app.fill(body.get("task")))
                if method == "POST" and path == "/api/car":
                    return self._json(200, app.check(body.get("task"), str(body.get("uid", "")), body.get("different", [])))
                if method == "POST" and path == "/api/pair":
                    if not ID_RE.match(str(body.get("id", ""))):
                        return self._json(400, {"error": "bad request: not a pair id"})
                    return self._json(200, app.answer(body["id"], str(body.get("answer", ""))))
                if method == "POST" and path == "/api/accept":
                    return self._json(200, app.accept(body["model"]))
                if method == "POST" and path == "/api/collect":
                    return self._json(200, app.start_collect(body.get("task")))
                if method == "GET" and path == "/api/labeller":
                    return self._json(200, app.labeller_status((q.get("model") or [""])[0], (q.get("task") or [None])[0]))
                if method == "POST" and path == "/api/labeller/scan":
                    return self._json(200, app.labeller_scan(str(body.get("model", "")), str(body.get("folder", ""))))
                if method == "POST" and path == "/api/labeller/suggest":
                    return self._json(200, app.labeller_suggest(str(body.get("model", "")), body.get("task"), body.get("n", 40),
                                                               body.get("heads", False), body.get("plates", False)))
                if method == "POST" and path == "/api/labeller/live":
                    return self._json(200, app.labeller_live(str(body.get("model", "")), body.get("task"),
                                                             str(body.get("dest", "") or ""), body.get("move", True)))
                if method == "POST" and path == "/api/labeller/export":
                    return self._json(200, app.labeller_export(str(body.get("model", "")), body.get("task"),
                                                               str(body.get("dest", "")), body.get("move", True)))
                if method == "GET" and path == "/api/video/needs":
                    return self._json(200, app.video_needs())
                if method == "GET" and path == "/api/video":
                    return self._json(200, app.video_status())
                if method == "GET" and path == "/api/video/batches":
                    return self._json(200, app.video_batches((q.get("model") or [""])[0]))
                if method == "POST" and path == "/api/video/start":
                    videos = body.get("videos") or [str(body.get("video", ""))]
                    return self._json(200, app.video_start(body.get("models") or [str(body.get("model", ""))], [str(v) for v in videos]))
                if method == "POST" and path == "/api/video/stop":
                    return self._json(200, app.video_stop())
                if method == "GET" and path == "/api/ping":
                    return self._json(200, {"ok": True, "api": API_VERSION})
                return self._json(404, {"error": "not found"})
            except TrainingBusy as e:
                self._json(409, {"error": str(e)})
            except (KeyError, ValueError) as e:
                self._json(400, {"error": f"bad request: {e}"})
            except Exception as e:
                self._json(500, {"error": f"{type(e).__name__}: {e}"})

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.token = token
    server.last_request = time.time()
    return server


def serve(paths: Paths | None = None, port: int = 8765, open_browser: bool = True, idle_exit_min: float = 0) -> None:
    """Run until Ctrl+C. Writes harvest_inbox/server.json so the Training Lab and the dashboard can find / reuse it.
    `idle_exit_min` > 0 = stop by itself after that many minutes without a request (the dashboard starts it that way)."""
    paths = paths or Paths()
    app = HarvestApp(paths)
    try:
        server = make_server(app, port)
    except OSError:
        server = make_server(app, 0)                    # port taken: any free port
    host, real_port = server.server_address
    url = f"http://127.0.0.1:{real_port}/?t={server.token}"
    info = paths.inbox / "server.json"
    info.write_text(json.dumps({"url": url, "port": real_port, "pid": os.getpid()}))
    print(f"Harvest page: {url}\n(Ctrl+C to stop. Everything stays on this computer.)")
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    if idle_exit_min > 0:
        def watch():
            while True:
                time.sleep(15)
                if time.time() - server.last_request > idle_exit_min * 60:
                    server.shutdown()
                    return
        threading.Thread(target=watch, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        info.unlink(missing_ok=True)
        server.server_close()
