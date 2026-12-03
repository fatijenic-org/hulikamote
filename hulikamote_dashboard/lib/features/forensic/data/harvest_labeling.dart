import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/widgets.dart';
import 'package:http/http.dart' as http;

import '../domain/harvest_labeling_models.dart';
import '../domain/harvest_models.dart';
import 'harvest_source.dart';

/// Thrown when the harvest helper cannot be reached or refuses; [message] is safe to show.
class HarvestLabelingException implements Exception {
  HarvestLabelingException(this.message);

  final String message;

  @override
  String toString() => message;
}

/// What the Harvest tab and the labeler need from the harvest tool: what can be harvested, the pictures to check, and
/// saving a person's answer. The pictures are read from disk; the answers go through the tool's own helper, so the tool
/// stays the only thing that writes its inbox and its dataset.
abstract class HarvestLabeling {
  /// The harvest of one analysis, or of every analysis when [taskId] is null.
  Future<LabelSession> session(String? taskId);

  /// Gathers the pictures of one analysis (or of all of them) and returns when that is finished.
  Future<LabelSession> collect(String? taskId);

  /// The pictures that still need a person, most likely wrong first.
  Future<LabelQueue> queue(String model, {String? taskId});

  ImageProvider image(String model, String id, {int? width});

  /// A person decided: these boxes (an empty list = "nothing here").
  /// [blur] = the areas to blur in the saved picture (the Labeller's own layer; null = leave what is stored).
  Future<void> save(String itemId, List<HarvestBox> boxes, {List<HarvestBox>? blur});

  /// A person was not sure: the picture stays out of training.
  Future<void> skip(String itemId);

  /// The "same car?" questions still open, likeliest first.
  Future<PairQueue> pairs({String? taskId});

  /// A person's answer about two cars. Same and different teach the car matcher; not sure only closes the question.
  Future<void> answerPair(String pairId, PairAnswer answer);

  /// One of the two pictures of a question; [side] is `a` or `b`.
  ImageProvider pairImage(String pairId, String side);

  /// The ticketed cars of one analysis, by number, with where each stands.
  Future<CarList> cars(String taskId);

  /// One car with all its photos in the order they were taken.
  Future<CarDetail> car(String taskId, String uid);

  /// A person walked along a car's photos: [different] are the ones that show another car than the first photo.
  /// An empty list = all one car. Nothing about the ticket changes; this only makes training data.
  Future<void> checkCar(String taskId, String uid, List<String> different);

  /// "The rest are fine": every car nobody opened is filed as one car (the tracker was right). Returns how many.
  Future<int> fillCars(String taskId);

  /// A photo of a car; [width] makes a small copy for the strip.
  ImageProvider carPhoto(String evidenceDir, String file, {int? width});
}

/// What the Labeller page needs on top of the labelling screen: list every picture of a folder for one model, pre-draw
/// the deployed model's boxes, and write the finished pictures as a clean dataset (moving them) to any folder.
abstract class FolderLabelling extends HarvestLabeling {
  /// Queues every picture under [folder] for [model]. Returns when the listing is done (a big folder can take a minute).
  Future<LabellerStatus> scanFolder(String model, String folder);

  /// How the pictures of one folder stand, and the last job.
  Future<LabellerStatus> folderStatus(String model, String taskId);

  /// Pre-draws the deployed model's boxes on the next [n] pictures that have none, and, when asked, first-guess blur areas over the heads of
  /// people ([heads]) and over number plates ([plates]). Returns how many pictures got boxes.
  Future<int> predraw(String model, String taskId, {int n = 40, bool heads = false, bool plates = false});

  /// Writes the finished pictures of the folder as a dataset under [dest]/[model] and, with [move], moves them there.
  Future<LabellerStatus> exportFolder(String model, String taskId, String dest, {bool move = true});

  /// "Send each picture right away": from now on every picture finished in the labelling screen is written to [dest]/[model]
  /// and (with [move]) moved there at once, instead of waiting for [exportFolder].
  Future<void> startLive(String model, String taskId, String dest, {bool move = true});

  /// Stops sending. Returns the totals of what was sent (the same numbers an export reports).
  Future<LabellerStatus> stopLive(String model, String taskId);
}

/// "Harvest a video": one video is read in the background and cut into pictures to label for one model (training_lab/harvest_tool/video_harvest.py).
/// The pictures land in the same queue as the Labeller's, so [HarvestLabeling.queue] with [VideoStatus.task] shows them.
abstract class VideoHarvesting {
  /// What each model is short of, shortest first.
  Future<VideoNeeds> videoNeeds();

  /// Starts reading [videos] (paths on this computer), one after the other, for every model in [models]. Every video is cut into batches of pictures.
  /// Throws [HarvestLabelingException] with a reason.
  Future<VideoStatus> startVideo(List<String> models, List<String> videos);

  /// The batches of [model] that still hold pictures to label or to send.
  Future<List<VideoBatch>> videoBatches(String model);

  Future<VideoStatus> videoStatus();

  /// The pictures of this video that a person already finished (not yet sent to a dataset), to look at them again or change them.
  Future<LabelQueue> finishedQueue(String model, String task);

  /// Stops after the batch it is on; the pictures made so far stay.
  Future<VideoStatus> stopVideo();
}

class _Helper {
  const _Helper(this.base, this.token, [this.pid]);

  final String base;
  final String token;
  final int? pid;
}

/// Talks to `harvest.py serve` on this computer: reuses a helper that is already running, or starts one that stops by
/// itself when it has been idle for a while.
class LocalHarvestLabeling implements FolderLabelling, VideoHarvesting {
  LocalHarvestLabeling({LocalHarvestSource? lab, http.Client? client, this.startTimeout = const Duration(seconds: 30)})
      : _lab = lab ?? LocalHarvestSource(),
        _client = client ?? http.Client();

  final LocalHarvestSource _lab;
  final http.Client _client;
  final Duration startTimeout;
  _Helper? _live;

  static const _idleMinutes = 30;

  /// What the helper must know: 8 = Harvest a video, 7 = Labeller-only targets (side mirror), 6 = send each picture right away, 5 = the Labeller (folders), 4 = "the rest are fine" (3 = the cars one by one, 2 = the "same car?" questions and the clip's own pictures).
  static const _apiNeeded = 12;

  String _labDir() {
    try {
      return _lab.requireLab();
    } on HarvestException catch (e) {
      throw HarvestLabelingException(e.message);
    }
  }

  _Helper? _readInfo(String lab) {
    final file = File('$lab/harvest_inbox/server.json');
    if (!file.existsSync()) return null;
    try {
      final j = jsonDecode(file.readAsStringSync()) as Map;
      final token = Uri.parse('${j['url']}').queryParameters['t'];
      if (token == null || j['port'] == null) return null;
      return _Helper('http://127.0.0.1:${j['port']}', token, (j['pid'] as num?)?.toInt());
    } catch (_) {
      return null;
    }
  }

  /// On Windows a detached `python.exe` opens a black console window; `pythonw.exe` (same interpreter) does not.
  static String _windowlessPython(String repo) {
    final python = LocalHarvestSource.pythonFor(repo);
    if (!Platform.isWindows) return python;
    final windowless = python.replaceFirst(RegExp(r'python\.exe$'), 'pythonw.exe');
    return File(windowless).existsSync() ? windowless : python;
  }

  /// The helper's version (1 for one that does not say), or null when nothing answers.
  Future<int?> _ping(_Helper h) async {
    try {
      final r = await _client.get(Uri.parse('${h.base}/api/ping'), headers: {'X-Harvest-Token': h.token}).timeout(const Duration(seconds: 3));
      if (r.statusCode != 200) return null;
      final j = jsonDecode(r.body);
      return j is Map ? (j['api'] as num?)?.toInt() ?? 1 : 1;
    } catch (_) {
      return null;
    }
  }

  Future<bool> _alive(_Helper h) async => await _ping(h) != null;

  /// A helper from before an update would not know the newer questions: stop it, a fresh one starts next.
  Future<void> _retire(_Helper h) async {
    final pid = h.pid;
    if (pid == null) return;
    Process.killPid(pid);
    for (var i = 0; i < 15 && await _alive(h); i++) {
      await Future<void>.delayed(const Duration(milliseconds: 200));
    }
  }

  Future<_Helper> _helper() async {
    final cached = _live;
    if (cached != null && await _alive(cached)) return cached;
    final lab = _labDir();
    final running = _readInfo(lab);
    if (running != null) {
      final api = await _ping(running);
      if (api != null && api >= _apiNeeded) return _live = running;
      if (api != null) await _retire(running);
    }
    final repo = Directory(lab).parent.path.replaceAll('\\', '/');
    try {
      await Process.start(
        _windowlessPython(repo),
        ['$lab/harvest.py', 'serve', '--no-open', '--idle-exit', '$_idleMinutes'],
        workingDirectory: repo,
        mode: ProcessStartMode.detached,
      );
    } on ProcessException catch (e) {
      throw HarvestLabelingException('Could not start Python for the harvest helper: ${e.message}');
    }
    final deadline = DateTime.now().add(startTimeout);
    while (DateTime.now().isBefore(deadline)) {
      await Future<void>.delayed(const Duration(milliseconds: 400));
      final started = _readInfo(lab);
      if (started != null && await _alive(started)) return _live = started;
    }
    throw HarvestLabelingException('The harvest helper did not start. Open it once from the Training Lab (Harvest), then try again.');
  }

  Future<Map<String, dynamic>> _call(String method, String path, {Map<String, String>? query, Object? body}) async {
    final h = await _helper();
    final uri = Uri.parse('${h.base}$path').replace(queryParameters: query);
    final headers = {'X-Harvest-Token': h.token, if (body != null) 'Content-Type': 'application/json'};
    try {
      final r = method == 'GET'
          ? await _client.get(uri, headers: headers).timeout(const Duration(seconds: 60))
          : await _client.post(uri, headers: headers, body: jsonEncode(body ?? const {})).timeout(const Duration(seconds: 60));
      final decoded = r.body.isEmpty ? const <String, dynamic>{} : jsonDecode(r.body);
      if (r.statusCode != 200) {
        final message = decoded is Map && decoded['error'] != null ? '${decoded['error']}' : 'The harvest helper answered ${r.statusCode}.';
        throw HarvestLabelingException(message);
      }
      return Map<String, dynamic>.from(decoded as Map);
    } on TimeoutException {
      _live = null;
      throw HarvestLabelingException('The harvest helper took too long to answer.');
    } on SocketException {
      _live = null;
      throw HarvestLabelingException('The harvest helper stopped. Try again.');
    }
  }

  @override
  Future<LabelSession> session(String? taskId) async =>
      LabelSession.fromJson(await _call('GET', '/api/session', query: taskId == null ? null : {'task': taskId}));

  @override
  Future<LabelSession> collect(String? taskId) async {
    await _call('POST', '/api/collect', body: {'task': taskId});
    // Collecting runs in the helper; look every second until it says it is done (a long analysis can take minutes).
    final until = DateTime.now().add(const Duration(minutes: 20));
    while (DateTime.now().isBefore(until)) {
      await Future<void>.delayed(const Duration(seconds: 1));
      final s = await session(taskId);
      if (!s.collecting) {
        if (s.collectError != null) throw HarvestLabelingException(s.collectError!);
        return s;
      }
    }
    throw HarvestLabelingException('Getting the pictures is taking very long. Try again in a few minutes.');
  }

  @override
  Future<LabelQueue> queue(String model, {String? taskId}) async =>
      LabelQueue.fromJson(await _call('GET', '/api/queue', query: {'model': model, 'task': ?taskId}));

  @override
  Future<PairQueue> pairs({String? taskId}) async =>
      PairQueue.fromJson(await _call('GET', '/api/pairs', query: taskId == null ? null : {'task': taskId}));

  @override
  Future<void> answerPair(String pairId, PairAnswer answer) async {
    await _call('POST', '/api/pair', body: {'id': pairId, 'answer': answer.wire});
  }

  @override
  Future<CarList> cars(String taskId) async => CarList.fromJson(await _call('GET', '/api/cars', query: {'task': taskId}));

  @override
  Future<CarDetail> car(String taskId, String uid) async =>
      CarDetail.fromJson(await _call('GET', '/api/car', query: {'task': taskId, 'uid': uid}));

  @override
  Future<void> checkCar(String taskId, String uid, List<String> different) async {
    await _call('POST', '/api/car', body: {'task': taskId, 'uid': uid, 'different': different});
  }

  @override
  Future<int> fillCars(String taskId) async {
    final r = await _call('POST', '/api/cars/fill', body: {'task': taskId});
    return (r['filled'] as num?)?.toInt() ?? 0;
  }

  @override
  ImageProvider carPhoto(String evidenceDir, String file, {int? width}) {
    final provider = FileImage(File('$evidenceDir/$file'));
    return width == null ? provider : ResizeImage(provider, width: width);
  }

  @override
  ImageProvider pairImage(String pairId, String side) {
    final lab = _lab.findLab() ?? '.';
    return FileImage(File('$lab/harvest_inbox/reid_pairs/images/${pairId}_$side.jpg'));
  }

  @override
  ImageProvider image(String model, String id, {int? width}) {
    final lab = _lab.findLab() ?? '.';
    final provider = FileImage(File('$lab/harvest_inbox/$model/images/$id.jpg'));
    return width == null ? provider : ResizeImage(provider, width: width);
  }

  @override
  Future<void> save(String itemId, List<HarvestBox> boxes, {List<HarvestBox>? blur}) async {
    await _call('POST', '/api/save', body: {
      'id': itemId,
      'boxes': [for (final b in boxes) [b.cls, b.cx, b.cy, b.w, b.h]],
      if (blur != null) 'blur': [for (final b in blur) [0, b.cx, b.cy, b.w, b.h]],
    });
  }

  @override
  Future<void> skip(String itemId) async {
    await _call('POST', '/api/skip', body: {'id': itemId});
  }

  /// A Labeller job runs in the helper; look every 1.5 seconds until it says it is done.
  Future<LabellerStatus> _finishJob(String model, String taskId, {Duration limit = const Duration(minutes: 60)}) async {
    final until = DateTime.now().add(limit);
    while (DateTime.now().isBefore(until)) {
      await Future<void>.delayed(const Duration(milliseconds: 1500));
      final s = await folderStatus(model, taskId);
      if (!s.running) {
        if (s.error != null) throw HarvestLabelingException(s.error!);
        return s;
      }
    }
    throw HarvestLabelingException('This is taking very long. The helper keeps working: open this page again in a few minutes.');
  }

  @override
  Future<LabellerStatus> scanFolder(String model, String folder) async {
    final job = LabellerStatus.fromJson(await _call('POST', '/api/labeller/scan', body: {'model': model, 'folder': folder}));
    return _finishJob(model, job.task ?? '');
  }

  @override
  Future<LabellerStatus> folderStatus(String model, String taskId) async =>
      LabellerStatus.fromJson(await _call('GET', '/api/labeller', query: {'model': model, 'task': taskId}));

  @override
  Future<int> predraw(String model, String taskId, {int n = 40, bool heads = false, bool plates = false}) async {
    final r = await _call('POST', '/api/labeller/suggest',
        body: {'model': model, 'task': taskId, 'n': n, 'heads': heads, 'plates': plates});
    return (r['suggested'] as num?)?.toInt() ?? 0;
  }

  @override
  Future<LabellerStatus> exportFolder(String model, String taskId, String dest, {bool move = true}) async {
    await _call('POST', '/api/labeller/export', body: {'model': model, 'task': taskId, 'dest': dest, 'move': move});
    return _finishJob(model, taskId);
  }

  @override
  Future<void> startLive(String model, String taskId, String dest, {bool move = true}) async {
    await _call('POST', '/api/labeller/live', body: {'model': model, 'task': taskId, 'dest': dest, 'move': move});
  }

  @override
  Future<LabellerStatus> stopLive(String model, String taskId) async {
    final r = await _call('POST', '/api/labeller/live', body: {'model': model, 'task': taskId, 'dest': ''});
    final summary = r['summary'];
    return LabellerStatus(task: taskId, summary: summary is Map ? Map<String, dynamic>.from(summary) : const {});
  }

  @override
  Future<VideoNeeds> videoNeeds() async => VideoNeeds.fromJson(await _call('GET', '/api/video/needs'));

  @override
  Future<VideoStatus> startVideo(List<String> models, List<String> videos) async =>
      VideoStatus.fromJson(await _call('POST', '/api/video/start', body: {'models': models, 'videos': videos}));

  @override
  Future<List<VideoBatch>> videoBatches(String model) async {
    final j = await _call('GET', '/api/video/batches', query: {'model': model});
    return [for (final b in (j['batches'] as List? ?? const [])) VideoBatch.fromJson(Map<String, dynamic>.from(b as Map))];
  }

  @override
  Future<VideoStatus> videoStatus() async => VideoStatus.fromJson(await _call('GET', '/api/video'));

  @override
  Future<LabelQueue> finishedQueue(String model, String task) async =>
      LabelQueue.fromJson(await _call('GET', '/api/queue', query: {'model': model, 'task': task, 'done': '1'}));

  @override
  Future<VideoStatus> stopVideo() async => VideoStatus.fromJson(await _call('POST', '/api/video/stop'));
}
