# HULI-KAMOTE - MASTER HANDOVER
================================
LAST UPDATED: 2026-11-30 by Claude Opus 5.5 / Sonnet 5.5 (Session 019: wrap-up of about 100 parallel conversations, work of 2026-11-02 .. 2026-11-29)

WHERE THINGS ARE (read this first)
The docs moved on 2026-11-08 (commit 07eb6f7). The ledger now lives in docs/agentic_workflows/ (HANDOVER.md, SESSION_LOG.md, PROJECT_CONTEXT.md, ORCHESTRATION_*.md,
ledger/handovers/). The ORCHESTRATION_* files and the old CLAUDE.md still said "docs/HANDOVER.md": read them as docs/agentic_workflows/... (CLAUDE.md was fixed in Session 019;
the ORCHESTRATION_* files are NOT edited: user rule, so their repository-map section is out of date).
Other doc folders: docs/final_documents (defense papers, checklists, violation lists, consultation Q&A, TO_UPDATE.md), docs/documentation_site (generated site, `tools/doc_site`),
docs/code_city (3D code review side project), docs/maybe_useful_files (THESIS_REVISIONS.md), docs/dumps (DESIGN_SYSTEM.md). Maps: docs/project_map (UNTRACKED on purpose, see PROJECT MAPS).

PROJECT LOCATION
hulikamote_visualizer: C:\Users\nekol\desktop\istqm_framework\k_dev\huli-kamote\hulikamote_visualizer   (not touched since Session 014)
hulikamote_backend:    C:\Users\nekol\desktop\istqm_framework\k_dev\huli-kamote\hulikamote_backend
hulikamote_dashboard:  C:\Users\nekol\desktop\istqm_framework\k_dev\huli-kamote\hulikamote_dashboard
hulikamote_app:        C:\Users\nekol\desktop\istqm_framework\k_dev\huli-kamote\hulikamote_app       (motorist portal, rebuilt in Session 019)
hulikamote_camera:     C:\Users\nekol\desktop\istqm_framework\k_dev\huli-kamote\hulikamote_camera    (NEW: phone as a CCTV camera)
training_lab:          C:\Users\nekol\desktop\istqm_framework\k_dev\huli-kamote\training_lab

NEW IN SESSIONS 015-018 (short): Progress Report/ deck; training_lab/harvest_tool + lab_tui.py (terminal Training Lab); engine/violations/ (one module per violation);
flow_field / flow_prescan (learned traffic direction); camera_source (RTSP / HTTP / webcam); Benchmark tab + tools/benchmark; Code Reference tab; dataset library + native Dataset Viewer
with Relabel tab; ReID tools. Details are in the archived handovers (ledger/handovers/HANDOVER_SESSION_016..019.md).

NEW IN SESSION 019 (the ORCHESTRATION_* files were again NOT edited: user rule)
  Top level:     hulikamote_camera/ (Android app, phone = CCTV, live camera or gallery video, `Connect Phone.bat`), supabase/ (schema.sql + README: online mode),
                 benchmarks/ (now filled: registry, settings/labeled_*.json, reports/, public_clips/, CLIP_CHECKLIST.md), docs/{agentic_workflows,final_documents,documentation_site,code_city}.
  Backend:       25 violation modules (was 20). New routers: appeals, demerit, registry, notify, mailbox, dev, pair, trimmer. New engine modules by job:
                 live feed    - live_run, live_calibrator, frame_grabber, playout, segment_writer, video_clock, video_window, video_fingerprint, stage_timer, start_log, system_stats,
                                box_stabilizer, demo_replay, replay_run, phone_link
                 road / zones - road_edges, road_lines, road_flow, road_presets, auto_lines, intersection_finder, line_paint, crosswalk_overlay, scene_overlays, overlay_objects,
                                lane_signs, loading_signs, parking_reasons, sign_finder, sign_reader, setup_presets, setup_scan
                 tracking     - track_guard, track_continuity, track_stitcher, incoming, parking_lock
                 plates       - plate_ocr, plate_reader, plate_reread, plate_service, plate_worker (own OS process), plate_vote, specialists, specialist_jobs
                 other        - privacy (blur before saving), model_hub, ticket_photos; also emailer.py, cloud.py, demerit_points.py, passwords.py, snapshot_location.py, clip_cutter.py, setup_presets.json
  Dashboard:     lib/features/{appeals,demerit,registry,overview,models_hub,trimmer,labeller,wiki,docs} + a rebuilt Live Monitor, Live Setup wizard and Forensic Analyzer;
                 sidebar Backend tile (start / force restart / shut down); officer view (Overview, Live tickets, Appeals, Demerit Points, Motorists).
  Tools:         tools/git_workflow.py (one-command commit / merge / tag / push for the private repo AND ../huli-kamote-public), tools/doc_site, tools/model_compare.py,
                 tools/find_road_lines.py, tools/class_flip_report.py, tools/tests_index.py, tools/benchmark (labeler.py, fetch_public_clips.py, ...).
  training_lab:  runs for the 6- and 7-class vehicle models (train-3, train-4), VEHICLE_MODEL_STEPS.md, harvest tool "Harvest a video" (pick a video + a model), labeller undo / redo.

STACK
Flutter desktop (Windows primary target); Flutter Android (hulikamote_app, hulikamote_camera)
Dependencies: flutter_math_fork, provider, shared_preferences, go_router, file_picker, web_socket_channel, http, media_kit (VLC-based video player)
Backend: FastAPI, SQLite, YOLOv8/11/26, ONNX, DeepSORT, EasyOCR, OpenCV, FFmpeg, MediaMTX; notices by Gmail (app password) or an offline laptop mailbox; Supabase (online mode) + Firebase push
Training Lab: Ultralytics, textual + textual-plotext (terminal UI), roboflow (dataset download, user's own key), psutil
Custom AI Models: Real-ESRGAN / LPSRGAN (Image Enhancement), YOLO vehicle / plate / helmet / cabin models

CURRENT PHASE DEFAULT
home_screen.dart currentPhase = 3 (Modern AI is the default focus)  [visualizer]

DETECTION STATUS - BACKEND (Session 019; 25 violations in engine/violations/, one module each; a test guards the count)
Two switches (engine/violations/base.py) decide if a rule needs a drawn zone: whole_frame = 13 rules use the whole picture when no zone is drawn (blocking_intersection, counterflow, double_parking,
illegal_loading, illegal_parking, illegal_turn, illegal_u_turn, overtaking_on_right, restricted_lane, signal_light, swerving, tricycle_on_highway, truck_ban); needs_flow = 4 of them also need the
learned traffic flow (blocking_intersection, counterflow, illegal_loading, illegal_parking).
road rules   counterflow (drawn zone, learned flow, or flow from "Detect road"; recall fix 2026-11-19, never re-scored), illegal_parking (zone or NO PARKING signs / hydrant / corner / driveway reasons; blinking lights exempt;
             one ticket per parked vehicle), restricted_lane (lane signs overlay, 7 presets; zone optional; default allowed = bus), pedestrian_lane (crosswalk zone or overlay),
             illegal_turn (path watch + turn signs + banned turns), illegal_u_turn (path watch, no tracker-number jumps), swerving, red_light (camera colour or SIMULATED light),
             disregarding_signs (per-sign zones), signal_light (heuristic, EXPERIMENTAL: may over-flag), blocking_intersection, crossing_solid_line (no ROI; lines optional / many / bendable;
             footprint overlap; lines from the Road step count too), overtaking_on_right
class rules  illegal_loading (bus / jeepney / tricycle / truck stopped in a no-loading zone or box signs), truck_ban (whole picture is the banned road unless a zone is drawn; ban hours;
             time of the video from typed > screen OCR > file tag > name > day/night hint, ticket shows the source), tricycle_on_highway (no zone needed), sidewalk_driving (moving only, 1.5 s),
             double_parking (EXPERIMENTAL)
frame checks overloading (riders per motorcycle, vote, max 2; demo limit 1), passenger_outside (ONE rule replaced pickup bed / roof-hanging / kuliglig passengers on 2026-11-17)
model checks no_plate (decided when the vehicle leaves), no_helmet (helmet model), no_seatbelt (cars + trucks), distracted_driving (extra, not in the thesis list),
             missing_side_mirror (cabin model; NO verified mirror data: cannot work yet; the Labeller has a "Mirrors" target to make data)
Incoming two-wheelers (bikes / tricycles coming toward the camera) are not judged for rear-plate rules; a wizard demo switch overrides (judge_incoming_two_wheelers).
HOW MUCH WAS SEEN ON REAL FOOTAGE: very little. Most Session 019 rules were checked with scripted scenes, `flutter analyze` and syntax checks only (user rule: no testing, see below).
Real-clip checks done by notes: solid line (1 flag per real clip after 3 passes), passenger_outside (real 4K jeepney clip), parking blink, counterflow recall (~50% before the 11-19 fix).
SCORING: benchmarks/registry.yaml lists 87 clips / 2047 events (no_helmet 1121, overloading 733, counterflow 136, passenger_outside 28, tricycle_on_highway 19, crossing_solid_line 8, truck_ban 2),
mostly public evaluation clips. Since 2026-11-22 the runner reads ONLY videos in A:/huli-kamote/benchmark-videos (other entries are ignored). The only saved report is trial-1 (2026-11-22,
4 clips, 1.3 min): Caught 4, False alarms 4, Missed 0; no violation has the 10 events needed for a verdict. 22 violations are "not benchmarked yet".
FIRST REAL FINDINGS: overloading recall 2% on 150 HELMET clips (14% at person cutoff 0.2): the cause is person detection, not the rule. no_helmet finds almost nothing on rear / top-down
CCTV crops (8% of crops reach 0.4). Both need data, not threshold tuning.

VIOLATION STATUS TABLE (VISUALIZER teaching phases - this is the educational app, NOT the backend; unchanged since Session 014)
Counterflow, Illegal Parking, No Plate, Swerving, Illegal Turn, No Helmet, Missing Side Mirror, Overloading, Red Light, No Seatbelt, Crosswalk Obstruction, Distracted Driving,
Over-speeding: all DONE in all four teaching phases (p0 old way, p1 concept, p2 setup, p3 modern AI). No visualizer work since Session 014. The built exe is old (the app warns).

ACTIVE CHECKLIST
See TODO.md at the root of the project; the defense papers are in docs/final_documents (CHECKLISTS.md, TO_UPDATE.md, EVALUATION_MASTERLIST.md, DEFEND.md).

MODELS - one ACTIVE model per job, shown in the dashboard Models hub (versions per job, "Use this"; training no longer auto-deploys)
vehicles: primary_anchor_train-4_20261111.onnx ACTIVE since 2026-11-11 (7 classes: motorcycle, car, bus, truck, person, tricycle, jeepney; its own validation split: best epoch 39/40,
          mAP50 0.738, mAP50-95 0.531). train-3 (6 classes, 0.712 / 0.497) is kept, not active. A model without a `.classes.txt` next to it now shows a warning.
          KNOWN: train-4 finds almost no people in traffic (best score 0.19), so a SECOND detector (stock COCO yolov8n.onnx) supplies people for the whole system (commit 9d09bf4);
          motorcycles use a lower cutoff (0.25). It has not been compared with the stock model on a held-out real clip in the notes.
helmet: helmet_specialist_train-2_20261005 (val mAP50 0.978)   plate: plate_specialist_train2_20260924 (v1, Vietnamese data, NOT retrained; val mAP50 0.765)
cabin:  cabin_specialist_train_20261013 (val mAP50 0.788; no tinted-window / mirror data)
All scores are each dataset's OWN validation split at imgsz 640 (the app feeds 320), NOT field accuracy. Saved best.pt is chosen by fitness = 0.1*mAP50 + 0.9*mAP50-95.
engine/model_catalog.py and lab_tui.py may still show the max-mAP50 epoch: check.
The input mismatch of Session 015 is FIXED (RGB + letterbox + whole vehicle + NMS, commit 2ae2d04). Plate reading runs in its OWN process (plate_service / plate_worker).

BACKEND STATUS
Tests: pytest collects 1224 backend tests (2026-11-30). Wrap-up run (2026-11-30, with coverage, 2 min 49 s): 1220 passed, 4 failed, 1 skipped. The 4 failures were seen but not investigated: tests/engine/test_marks.py::test_marks_only_drawn_while_violation_flagged_and_fresh; tests/routers/test_stream.py::test_websocket_video_feed_returns_json_frame (first message is 'buffer', test expects 'frame'); tests/test_cloud.py::test_without_settings_it_is_not_configured_and_refuses_to_call (got 'Cannot reach Supabase': the test may read the real backend/.env settings); tests/test_yolo_inference.py::test_small_people_mode_adds_people_from_tiles_only (1 != 1+6). Fix or update them first.
Dashboard / app / training_lab tests were NOT re-run at wrap-up (user rule: no testing). Last known: dashboard 284 pass (2026-10-29), app 114 pass (2026-11-01), training_lab 91 pass (2026-10-27);
the Forensic and Live Monitor screens changed a lot since (some old widget tests may fail).
Backend start: from the dashboard sidebar Backend tile (starts uvicorn WITHOUT --reload, `hulikamote_backend/backend_run.log`), or `venv/Scripts/python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000`.
Code edits need "Force restart" in that tile. The backend listens on 0.0.0.0 so a phone can reach it.
Harvest helper (training_lab/harvest.py serve, pythonw.exe, stops after 30 idle minutes) is at API 9; the dashboard replaces an older helper by itself.

DEFENSE READINESS (re-assessed 2026-11-30 from the repo and notes; the 2026-10-27 list is in the archived handover)
1. REAL ACCURACY: still almost none. See SCORING above: one 4-clip report, no violation with 10 events. Claim only violations with ~10+ real events; say "implemented, not scored" for the rest.
2. PLATES: model is still the Vietnamese v1. Plate reading was rebuilt (own process, re-read tools, vote, privacy gate) but the read rate on local clips was NOT re-measured. Set plate_format ph_standard.
3. PROMISED FEATURES, now built: demerit points (1 confirmed ticket = 1 point, derived on read, no invented legal weights), plate -> owner registry (made-up demo plates), notices by Gmail or the
   offline laptop mailbox, PII blur at save time (engine/privacy.py), officer Appeals page, phone portal (plate sign-in, appeals, demerit card, notices), Supabase online mode + push.
   NOT proven here: a real Supabase project (the user must paste keys; the "Test cloud" button is the proof), real Gmail send, FCM delivery, the APK on a real phone, the camera app on a phone.
   Blur does NOT cover photos saved before 2026-10-31, forensic evidence_replay.mp4, or uploaded originals.
4. LIVE DEMO: still not rehearsed by the notes. The Live Monitor was rebuilt (first visit = "Set up violations" only; setup wizard with frame picker, Detect road, saved roads, sign overlays;
   flow arrows + Reverse flow demo switch; live box sync with Forensic; upload / file card; Connect phone; timeline + pause / replay + "Save this run"; demo replay; early release with a Holding tab).
   Everything in that list was built to the user's spec and checked by analyze / scripts only: the USER checks each step.
5. LEGAL BASES TO CONFIRM: signal light (hand signals, motorcycles exempt), red light / disregarding signs (JAO 2014-01 + local codes), side mirror (LTO AO AHS-2008-015), tricycle ban
   (DILG MC 2020-036 / 2023-195, Zamboanga caveat), truck-ban hours (real Zamboanga hours NOT known), sidewalk, double parking, overtaking on the right, loading. Fines from news are unverified.
6. BACKUP: dev is 25 commits ahead of origin/dev (2026-11-27 .. 2026-11-29). v0.0.93 (2026-11-27) is pushed to the private repo AND ../huli-kamote-public. Firebase key rotation is NOT confirmed
   and the key is still in remote git history (hulikamote_backend/firebase-service-account.json, project hulikamote-001; the file itself is untracked since bb61819).
7. The evaluation by one LTO officer was due 2026-11-02: no notes say how it went. Ask.
8. Traps: the wizard default tracker was ByteTrack (58% of detections untracked): choose DeepSORT. Missing Side Mirror cannot work. Signal light is experimental.

KNOWN ISSUES AND QUIRKS
- **[CRITICAL] Memory Rule:** Never implement new modules or execute training runs without explicit instruction from the user. (Wait for commands after fixes).
- **Force restart / any write under hulikamote_backend kills a training started from Training Studio** (Studio's Start trains inside the backend). Trainings from the terminal Training Lab
  (lab_tui.py) or with Continue run detached and survive. Check first: Get-CimInstance Win32_Process for train.py / uvicorn. Never pip install into the backend venv while one runs.
- **Another session's work is in the tree and NOT committed (not mine):** hulikamote_backend/routers/forensic.py (8 lines) and
  hulikamote_dashboard/lib/features/forensic/presentation/widgets/plate_reads_panel.dart (rework). Local state also stays uncommitted on purpose: hulikamote_backend/camera_config.json,
  hulikamote.db, live_record.json, training_lab/scripts/export_ocr.py (old), training_lab/runs/mirror_probe/ (scratch), docs/project_map/.
- **Detection is the weak link, not the rules** (overloading, no_helmet): the next gain is data from the user's own footage (Harvest > Helmet, rider counter, plates), not thresholds.
  HELMET public clips are evaluation only: never train on them.
- **ByteTrack default (wizard):** use DeepSORT. Tracker numbers JUMP between vehicles: track_guard (strict same-vehicle gate: behind / ahead / sideways / size / colour) starts a new ledger
  (#1,000,000+) on a jump; live track numbers restart each run, so NEVER look a live ticket up by track_id alone.
- **External drive A: (Seagate)** dropped off USB twice during a clip pull (NTFS delayed-write failures). Verify clips before trusting them; do not run chkdsk /f first.
  Benchmark videos are read only from A:/huli-kamote/benchmark-videos.
- **Plate process:** env HK_PLATE_PROCESS=0 (inline), HK_PLATE_GPU=1 | 0 | auto, HK_PLATE_THREADS, HK_PLATE_IDLE_S, HK_PLATE_JOB_TIMEOUT_S, HK_PLATE_GPU_MEM_MB; log hulikamote_backend/plate_worker.log.
  HK_PIPELINE_OVERLAP=0 turns the detect / judge overlap off. A step timer logs every 5 s and /settings/live/timing shows it.
- **Training data is NOT Zamboanga and mostly not Philippine:** plate sets show Vietnamese plates, helmet / cabin sets are foreign stock-like photos. Never call them Philippine without
  qualification. The train-3 / train-4 vehicle models were trained on mixed-country photos plus some harvest.
- **Photos of confirmed tickets go into notices unblurred if saved before the blur existed**; new photos are blurred (head of every person, other vehicles' plates; the violator's plate stays).
- **Online mode:** Confirm email must be OFF in Supabase (plate sign-in uses a made-up e-mail `<plate>@plates.hulikamote.app`). Service key only in backend/.env, never in chat or git.
- **Docs paths:** see WHERE THINGS ARE. The tracked copy of the project map at docs/agentic_workflows/project_map is OLD (2026-11-01); the live one is docs/project_map (untracked).
- **Windows: os.kill(pid, 0) TERMINATES the process.** Use psutil.pid_exists(pid).
- **Disk:** evidence photos reached ~27 GB in Session 014 (cleared). A "Where photos are kept" card (Live Setup) lets the user choose the folder. Still no retention rule / Storage panel.
- **Launcher entries (Progress Report, Visualizer) only work from a repository checkout.**
- **ONNXRuntime & CUDA Mapping:** `onnxruntime-gpu>=1.30.0` has dropped CUDA 12.x on Windows. Peg `onnxruntime-gpu==1.26.0` (PyTorch `cu121` parity).
- **BasicSR vs Torchvision Failure:** standard `basicsr` crashes on newer torchvision; build `RRDBNet` by hand to export ESRGAN `.pth` to `.onnx`.
- **Flutter UI Quirks:** changing a parent StatefulWidget's variables from a secondary tab breaks tab isolation; use distinct routes (`Navigator.push`) with their own State.
- **Tests that touch real files:** the upload / model-switch / DB tests now use temp folders (Session 016). After a manual run you can still put back: `git checkout -- hulikamote_backend/models/active_model.txt hulikamote_backend/test_hulikamote.db`
  (NOT the whole models/ folder: model_manifest.json is the deployed-model pointer). build_map.py restores `hulikamote_backend/models`, so commit model_manifest.json before a rebuild.
- **Windows import-order quirk:** importing onnxruntime before torch breaks torch's cuDNN DLL (WinError 127). tests/conftest.py imports torch first.
- **Backslashes get eaten in Bash heredocs** run through the tool. Use Write / Edit or a script file. PowerShell blocks `rd /s /q` style commands.
- **Slow Windows filesystem:** recursive ls / find / du over backend/snapshots or venv hangs. Use targeted paths.
- **ReID:** deploys only if it beats the current model on cars it never saw (8+ cars). 96x192 input is the only proven gain; harvester finalized (168 cars, candidate 88.7%, NOT deployed; ckpt.t7 is stock).
  The Market-1501 script hulikamote_backend/engine/deep_sort/deep/train.py is broken (not fixed).
- The thesis PDF (docs/final_documents/FINAL-PROPOSAL*.pdf) could not be read by earlier sessions (no PDF tool).

DESIGN RULES LOCKED IN
- **Tracker box format (Session 014):** engine/tracker.py sends CENTER [cx,cy,w,h] boxes to DeepSort.update. Hyperparameters locked: do not tune. If tracking must improve, replace the ReID model.
- **One dataset root:** training_lab/datasets/. Public sets merge in by scripts/fetch_datasets.py from configs/datasets_manifest.yaml (files named <id>__*, git-ignored). Standard layout images/{train,val,test}.
- **ReID data = review decisions; plate_ocr = Pop Quiz corrections; harvest_inbox = harvested pictures** (all git-ignored, local).
- **Review lives inside the evidence frames.** Confirm records the violation, writes a notice (e-mail / mailbox / cloud) to the plate's owner if the registry knows the plate.
- **Pending vs final decisions:** a suspicion is PENDING while the vehicle is on screen; it becomes a ticket when the vehicle leaves or the video ends. EARLY RELEASE (Session 019): some tickets
  are released while the video runs (illegal parking about 3 s after the flag); photos set aside wait in a Holding tab. Model checks use ledger.vote over recent looks, never one frame.
- **Marks follow the vehicle** (engine/marks.py), only while flagged / pending and fresh (3 s); the live overlay draws them too, with violation NUMBERS (V7) and a code guide on the live picture.
- **One active model per job** (vehicles / helmet / plate / cabin), switched in the Models hub; deployed models go to their category folder + model_manifest.json.
- **Pause = stop the training process, Continue = Ultralytics resume from weights/last.pt.** A finished run cannot be resumed.
- **Harvest tool rules (training_lab/harvest_tool/README.md):** never writes inside hulikamote_backend; never touches a dataset while that model trains; never uploads; a human checks every
  picture; benchmark clips are protected (`harvest.py protect <task_id>`); frames of one car stay on one side of the split; the test split is never written.
- **Polling:** dashboard timers use VisiblePoller; polled backend endpoints must be plain `def` or threaded and never return a whole log.
- **2D BBox spatial projection:** vehicles are anchored at the bottom-centre of the box (`cy = y + h`). Solid-line rule uses the footprint (motorcycle bottom centre, others lower corners).
- **Evidence throttler:** `pipeline.py` evidence capture is throttled but MUST guarantee a snapshot on frame 1.
- **Simulated traffic light:** red-light zones in "Virtual light" mode follow a timer cycle; the light and a countdown are drawn on every result frame and evidence photo.
- **Dataset Viewer:** the dashboard owns the native UI; the Python helper is the single authority for indexing, safe writes, quarantine and undo.
- **People come from a second detector** (stock COCO yolov8n) for the whole system; traffic model train-4 is not trusted for people. Tiles (`use_sahi` small_people) must be set on every pipeline start.
- **Track guard / one ticket per vehicle:** parking keeps a held ledger (25 s) + registry (120 s) so a parked car gets one ticket; path-based rules (turn, U-turn, solid line) cut a path where the tracker number jumps.
- **Demerit = derived on read** (1 confirmed ticket = 1 point); rejecting a ticket undoes it. No weights or thresholds are invented (the thesis defines none).
- **Privacy at save time:** blur happens BEFORE a photo is written and fails closed (nothing saved on error); detection runs on the original frame in memory.
- **Plate registry uses made-up demo plates only** (ABC 1234, DEF 5678, GHI 9012). Real plates never go into seed data.
- **User's save rule:** save user marks / labels / slices to disk from the first version; never say "restart" while unsaved work sits in memory (the Trimmer lost slices once).
- **Working rules from the user (2026-11):** ALWAYS WORK ON `dev`, never another branch, never push unless asked; merge finished work into dev yourself; do not run or write tests unless asked
  (one quick `flutter analyze` / syntax check is allowed); write replies in ASD-STE100 simple English, very few words, visual first.

PROJECT MAPS (use these to orient FAST instead of reading many files)
- docs/project_map/ (graphify + coverage, built by tools/project_map/build_map.py): GRAPH_REPORT.md, RISK_TABLE.md, graph.html, graph.json. ASK IT:
  python tools/project_map/ask.py explain|path|query "<exact name>" (CLAUDE.md at the repo root). It cannot link Flutter to Python.
  The folder is UNTRACKED on purpose (the user told the git script to skip docs/project_map). The wrap-up rebuilds it but does not commit it. The old tracked copy at
  docs/agentic_workflows/project_map is from 2026-11-01: ignore it.
- Project Mapper (feature -> action -> code): OUTSIDE this repo at ../project_mapper (own git repo). Open ../project_mapper/outputs/huli-kamote/index.html.
  Rebuild: hulikamote_backend/venv/Scripts/python.exe ../project_mapper/pm.py huli-kamote. DO NOT edit ../project_mapper during HULI-KAMOTE work.
- docs/code_city (3D code review side project) and docs/documentation_site (generated with tools/doc_site; rebuild after code / data changes) are separate helpers.

BRANCHES AND GIT (Session 019)
Everything is on local `dev` (rule: always work in dev). `main` was synced by tools/git_workflow.py with the public copy. Latest tag v0.0.93 (2026-11-27). dev is 25 commits ahead of origin/dev.
One-command workflow from the repo root: `hulikamote_backend/venv/Scripts/python.exe tools/git_workflow.py --skip docs/project_map` (`--dry-run` first; it groups work into feature branches, merges into
dev, tags, pushes the private repo and syncs ../huli-kamote-public). Run it only when the user asks to push. It always leaves out camera_config.json, hulikamote.db, files > 5 MB, and untracked
folders with 300+ files.

NEXT TASK FOR INCOMING BUILDER
USER GOAL (Session 019): none was stated at wrap-up. The last work areas were: polishing violations one at a time (counterflow, parking, restricted lane, solid line, loading),
the Live Monitor (setup wizard, road detection, plates, replay), benchmark labelling in the Trimmer, video harvest, and the defense papers. ASK for the goal and the defense date first.
WAIT FOR EXPLICIT INSTRUCTION before starting a feature (user rule). Suggested order (confirm with the user):
0. **Housekeeping (nothing may train):** Force restart the backend (Backend tile) so it runs the latest code; ask the owner of the plate_reads_panel / forensic.py work to commit it;
   when the user says so, push dev (25 ahead) with tools/git_workflow.py; rotate the Firebase key; delete the cleanup candidates the user agrees to.
1. **Hand-check the Live Monitor list** (DEFENSE READINESS item 4) with the user, one step at a time, and fix what fails before anything new.
2. **Real numbers (the long pole):** label more clips with Trimmer > "Label for benchmark" (videos must be in A:/huli-kamote/benchmark-videos), protect them, run the Benchmark tab, tune thresholds from
   Caught / False alarms / Missed. Aim for 10+ real events per violation you want to claim. Zone rules still need their zone drawn in the Forensic Analyzer / setup preset.
3. **Fix the detection causes:** helmet and rider counting (harvest ~300-500 CCTV riders: Harvest > Helmet; consider counting riders with the helmet model's boxes), plate retrain on harvested plates,
   compare train-4 with the stock vehicle model on a held-out real clip, mirror / tinted-window data, a sign detector if the sign finder is to be used.
4. **Prove the promised features once:** a real Supabase project (user keys), a real Gmail send, FCM push, the APK on a phone, the camera app on a phone, then a live rehearsal twice and a 30+ minute run.
5. **Paper work:** docs/final_documents/TO_UPDATE.md, docs/maybe_useful_files/THESIS_REVISIONS.md, confirm the TO-CONFIRM legal items with the adviser, update the deck with real numbers and limits.
   The LTO evaluators' part (FURPS / SUS form, 2-3 people) is separate from the technical benchmark.
6. **Backlog:** Storage panel + retention rule, plate / owner registry with real data handling review (RA 10173), packaging (installers or one start script), operator authentication,
   SQLite backup, tricycle / jeepney check on real clips, visualizer refresh, signed Windows builds.

SESSION LOG HISTORY
See docs/agentic_workflows/SESSION_LOG.md
