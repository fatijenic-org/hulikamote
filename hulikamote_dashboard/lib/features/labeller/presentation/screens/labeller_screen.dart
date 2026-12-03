import 'dart:async';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../../../forensic/data/harvest_labeling.dart';
import '../../../forensic/domain/harvest_labeling_models.dart';
import '../../../forensic/presentation/widgets/fx.dart';
import '../../../forensic/presentation/widgets/harvest_labeler.dart';

/// What each model gets cut out of a video (training_lab/harvest_tool/video_harvest.py decides; this is the sentence on the screen).
const _gets = {
  'primary_anchor': 'The whole picture: box every vehicle and rider.',
  'plate_specialist': 'Every vehicle, cut out: box the plate.',
  'helmet_specialist': 'Motorcycles, cut out: box each rider, helmet on or off.',
  'side_mirror': 'Motorcycles, cut out: box each side mirror.',
  'cabin_specialist': 'Cars, trucks and jeepneys, cut out: box what is inside.',
};

/// The Labeller, in three steps:
///
///  1. Tick the models you want to train (one or several). Continue.
///  2. Add videos. They are read in the background, one after the other, and cut into batches of about 30 pictures for each model.
///  3. Label a batch (the model's own boxes are already drawn). Finished labels can be changed as long as they are not sent.
///
/// Nothing is sent while you work. The finished pictures go to the dataset folder only when you leave, after a question that also
/// lets you keep editing. Every answer is saved the moment you give it, so leaving without sending loses nothing.
/// The reading of the videos is training_lab/harvest_tool/video_harvest.py; the labelling screen is the Harvest one.
class LabellerScreen extends StatefulWidget {
  const LabellerScreen({super.key, this.labeling, this.video, this.pickVideos, this.pickFolder});

  final FolderLabelling? labeling;

  /// The video reader (the helper again unless a stand-in is given).
  final VideoHarvesting? video;

  /// Asks the person for videos / for a folder (tests pass stand-ins).
  final Future<List<String>> Function()? pickVideos;
  final Future<String?> Function()? pickFolder;

  @override
  State<LabellerScreen> createState() => _LabellerScreenState();
}

enum _Exit { send, keep, leave }

class _LabellerScreenState extends State<LabellerScreen> {
  late final FolderLabelling _l = widget.labeling ?? LocalHarvestLabeling();
  VideoHarvesting? get _video => widget.video ?? (_l is VideoHarvesting ? _l as VideoHarvesting : null);

  VideoNeeds _needs = const VideoNeeds();
  List<LabelModelInfo> _labelModels = const [];
  final Set<String> _picked = {}; // ticked on the list
  List<VideoNeed> _chosen = const []; // the models of the page that is open (empty = the list)
  Map<String, List<VideoBatch>> _batchesBy = {}; // model -> its batches that still hold pictures
  VideoStatus _status = const VideoStatus();
  String _dest = '';
  Timer? _poll;
  bool _busy = false;
  String? _error;

  bool get _inSession => _chosen.isNotEmpty;
  int _finishedOf(String model) => (_batchesBy[model] ?? const []).fold(0, (a, b) => a + b.finished);
  int get _finished => _chosen.fold(0, (a, m) => a + _finishedOf(m.model));

  @override
  void initState() {
    super.initState();
    _load();
    _poll = Timer.periodic(const Duration(seconds: 2), (_) => _tick());
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    final video = _video;
    if (video == null) return;
    try {
      final needs = await video.videoNeeds();
      final status = await video.videoStatus();
      final session = await _l.session(null);
      if (!mounted) return;
      setState(() {
        _applyNeeds(needs);
        _status = status;
        _labelModels = session.models;
      });
      await _refreshBatches();
    } on HarvestLabelingException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  void _applyNeeds(VideoNeeds needs) {
    _needs = needs;
    if (_dest.isEmpty) _dest = needs.defaultDest;
  }

  /// The batches of the open models, or of every model while the list shows (for the little chips on the tiles).
  Future<void> _refreshBatches() async {
    final video = _video;
    if (video == null) return;
    try {
      final keys = _inSession ? [for (final m in _chosen) m.model] : [for (final m in _needs.models) m.model];
      final by = Map<String, List<VideoBatch>>.of(_batchesBy);
      for (final k in keys) {
        by[k] = await video.videoBatches(k);
      }
      if (mounted) setState(() => _batchesBy = by);
    } on HarvestLabelingException {
      // the chips are only a hint
    }
  }

  Future<void> _tick() async {
    final video = _video;
    if (video == null || _busy) return;
    try {
      if (!_needs.ready) {
        final needs = await video.videoNeeds(); // the helper is still counting the datasets
        if (mounted) setState(() => _applyNeeds(needs));
      }
      if (_status.running) {
        final s = await video.videoStatus();
        if (mounted) setState(() => _status = s);
        await _refreshBatches();
      }
    } catch (_) {
      // the next tick tries again
    }
  }

  // ── step 1: tick models ──
  void _toggle(String model) => setState(() => _picked.contains(model) ? _picked.remove(model) : _picked.add(model));

  Future<void> _continue() async {
    final chosen = [for (final m in _needs.models) if (_picked.contains(m.model)) m];
    if (chosen.isEmpty) return;
    setState(() {
      _chosen = chosen;
      _error = null;
    });
    try {
      final s = await _video?.videoStatus();
      if (s != null && mounted) setState(() => _status = s);
      await _refreshBatches();
    } on HarvestLabelingException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  // ── step 2: add videos ──
  Future<List<String>> _pickVideos() async {
    if (widget.pickVideos != null) return widget.pickVideos!();
    final r = await FilePicker.pickFiles(type: FileType.video);
    return [for (final f in r) if (f.path != null) f.path!];
  }

  Future<void> _addVideos() async {
    final video = _video;
    if (!_inSession || video == null) return;
    final paths = await _pickVideos();
    if (paths.isEmpty || !mounted) return;
    setState(() => _error = null);
    try {
      final s = await video.startVideo([for (final m in _chosen) m.model], paths);
      if (mounted) setState(() => _status = s);
    } on HarvestLabelingException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _stopReading() async {
    try {
      final s = await _video?.stopVideo();
      if (s != null && mounted) setState(() => _status = s);
    } on HarvestLabelingException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _clearRun() async {
    final s = await _video?.stopVideo(); // on a finished run this only clears it from the page
    if (s != null && mounted) setState(() => _status = s);
  }

  // ── step 3: label a batch ──
  Future<void> _label(VideoNeed m, VideoBatch b, {bool finished = false}) async {
    final video = _video;
    if (video == null || _busy) return;
    final info = _labelModels.where((x) => x.key == m.model).firstOrNull;
    if (info == null) {
      setState(() => _error = 'This model is not known to the harvest helper.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final queue = finished ? await video.finishedQueue(m.model, b.task) : null;
      if (!mounted) return;
      await openHarvestLabeler(context, labeling: _l, model: info, taskId: b.task, preload: queue);
      if (mounted) await _refreshBatches();
    } on HarvestLabelingException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  // ── leaving: the only place where pictures are sent ──
  Future<void> _leave() async {
    if (!_inSession || _busy) return;
    if (_finished == 0) {
      _close();
      return;
    }
    final choice = await _askExit();
    if (!mounted) return;
    switch (choice) {
      case _Exit.send:
        await _send();
      case _Exit.leave:
        _close();
      case _Exit.keep || null:
        break;
    }
  }

  void _close() {
    setState(() {
      _chosen = const [];
      _error = null;
    });
    _refreshBatches();
  }

  Future<_Exit?> _askExit() {
    final count = _finished;
    return showDialog<_Exit>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, setLocal) => AlertDialog(
          key: const Key('labeller-exit'),
          title: Text('Send $count finished ${count == 1 ? 'picture' : 'pictures'} to the dataset?'),
          content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            for (final m in _chosen)
              if (_finishedOf(m.model) > 0) Text('${m.title}: ${_finishedOf(m.model)}  →  $_dest/${m.model}', key: Key('labeller-exit-${m.model}')),
            const SizedBox(height: Fx.s8),
            TextButton.icon(
              key: const Key('labeller-exit-change'),
              onPressed: () async {
                final p = widget.pickFolder != null ? await widget.pickFolder!() : await FilePicker.getDirectoryPath();
                if (p != null) setLocal(() => _dest = p.replaceAll('\\', '/'));
              },
              icon: const Icon(Icons.folder_open, size: 18),
              label: const Text('Change folder'),
            ),
            const SizedBox(height: Fx.s8),
            Text(
              'Each model gets a clean dataset ready for training. After sending, you cannot change those pictures here. '
              'Pictures you have not labelled yet stay in their batches.\n'
              '"Keep editing" lets you change any label first. "Leave" sends nothing: everything stays saved here.',
              style: Fx.caption(context),
            ),
          ]),
          actions: [
            TextButton(key: const Key('labeller-exit-leave'), onPressed: () => Navigator.pop(context, _Exit.leave), child: const Text('Leave without sending')),
            OutlinedButton(key: const Key('labeller-exit-keep'), onPressed: () => Navigator.pop(context, _Exit.keep), child: const Text('Keep editing')),
            FilledButton(key: const Key('labeller-exit-send'), onPressed: () => Navigator.pop(context, _Exit.send), child: const Text('Send')),
          ],
        ),
      ),
    );
  }

  Future<void> _send() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    var exported = 0;
    try {
      for (final m in _chosen) {
        for (final b in (_batchesBy[m.model] ?? const <VideoBatch>[]).where((b) => b.finished > 0)) {
          final r = await _l.exportFolder(m.model, b.task, _dest, move: true);
          exported += r.exported;
        }
      }
      if (!mounted) return;
      _close();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Sent $exported ${exported == 1 ? 'picture' : 'pictures'} to $_dest')),
      );
    } on HarvestLabelingException catch (e) {
      if (mounted) setState(() => _error = e.message); // stays on the page: nothing is lost
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  // ── looks ──
  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: !_inSession,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _leave();
      },
      child: Scaffold(
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(Fx.s24),
          child: Align(
            alignment: Alignment.topCenter,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 920),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                if (_error != null) _errorBox(),
                if (!_inSession) ..._list(context) else ..._session(context),
              ]),
            ),
          ),
        ),
      ),
    );
  }

  Widget _errorBox() => Padding(
        padding: const EdgeInsets.only(bottom: Fx.s16),
        child: Container(
          key: const Key('labeller-error'),
          padding: const EdgeInsets.all(Fx.s12),
          decoration: BoxDecoration(color: Colors.red.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(Fx.radiusSm)),
          child: Text(_error!, style: const TextStyle(color: Colors.redAccent)),
        ),
      );

  Widget _card(BuildContext context, String title, List<Widget> children, {String? caption}) => Padding(
        padding: const EdgeInsets.only(bottom: Fx.s16),
        child: Material(
          color: Fx.raised(context),
          borderRadius: BorderRadius.circular(Fx.radius),
          child: Padding(
            padding: const EdgeInsets.all(Fx.s16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: Fx.heading(context)),
              if (caption != null) ...[const SizedBox(height: 4), Text(caption, style: Fx.caption(context))],
              const SizedBox(height: Fx.s12),
              ...children,
            ]),
          ),
        ),
      );

  // Step 1: the models
  List<Widget> _list(BuildContext context) => [
        Text('Labeller', style: Fx.title(context)),
        const SizedBox(height: Fx.s8),
        Text('Tick the models you want to train. Then add videos: pictures for each model appear for you to label.', style: Fx.caption(context)),
        const SizedBox(height: Fx.s24),
        if (_needs.models.isEmpty && _error == null) Text('Starting the helper…', key: const Key('labeller-wait'), style: Fx.caption(context)),
        Wrap(spacing: Fx.s16, runSpacing: Fx.s16, children: [for (final m in _needs.models) _tile(context, m)]),
        const SizedBox(height: Fx.s24),
        Row(children: [
          FilledButton.icon(
            key: const Key('labeller-continue'),
            onPressed: _picked.isEmpty ? null : _continue,
            icon: const Icon(Icons.arrow_forward),
            label: Text(_picked.isEmpty ? 'Tick at least one model' : 'Continue with ${_picked.length} ${_picked.length == 1 ? 'model' : 'models'}'),
            style: FilledButton.styleFrom(minimumSize: const Size(0, 48)),
          ),
          const SizedBox(width: Fx.s12),
          if (_needs.models.isNotEmpty)
            TextButton(
              key: const Key('labeller-select-all'),
              onPressed: () => setState(() {
                if (_picked.length == _needs.models.length) {
                  _picked.clear();
                } else {
                  _picked.addAll(_needs.models.map((m) => m.model));
                }
              }),
              child: Text(_picked.length == _needs.models.length ? 'Clear' : 'Select all'),
            ),
        ]),
      ];

  Widget _tile(BuildContext context, VideoNeed m) {
    final batches = _batchesBy[m.model] ?? const <VideoBatch>[];
    final toLabel = batches.fold(0, (a, b) => a + b.waiting);
    final finished = batches.fold(0, (a, b) => a + b.finished);
    final on = _picked.contains(m.model);
    final scheme = Theme.of(context).colorScheme;
    return SizedBox(
      width: 290,
      child: Material(
        color: on ? scheme.primaryContainer : Fx.raised(context),
        borderRadius: BorderRadius.circular(Fx.radius),
        child: InkWell(
          key: Key('labeller-model-${m.model}'),
          borderRadius: BorderRadius.circular(Fx.radius),
          onTap: () => _toggle(m.model),
          child: Padding(
            padding: const EdgeInsets.all(Fx.s16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(child: Text(m.title, style: Fx.heading(context))),
                Icon(on ? Icons.check_circle : Icons.circle_outlined, key: Key('labeller-ticked-${m.model}'), size: 22),
              ]),
              const SizedBox(height: Fx.s8),
              Text(_gets[m.model] ?? m.does, style: Fx.caption(context)),
              if (m.need.isNotEmpty) ...[const SizedBox(height: Fx.s8), Text(m.need, style: Fx.caption(context))],
              if (batches.isNotEmpty) ...[
                const SizedBox(height: Fx.s12),
                Text('$toLabel to label · $finished finished, not sent', key: Key('labeller-chip-${m.model}'), style: Fx.label(context)),
              ],
            ]),
          ),
        ),
      ),
    );
  }

  // Steps 2 and 3: the chosen models
  List<Widget> _session(BuildContext context) {
    final reading = _status.running;
    return [
      Row(children: [
        IconButton(key: const Key('labeller-back'), tooltip: 'Back to the models', onPressed: _busy ? null : _leave, icon: const Icon(Icons.arrow_back)),
        const SizedBox(width: Fx.s8),
        Flexible(child: Text(_chosen.map((m) => m.title).join(' · '), style: Fx.title(context))),
      ]),
      const SizedBox(height: Fx.s24),
      _card(context, 'Videos', [
        Row(children: [
          FilledButton.icon(
            key: const Key('labeller-add-videos'),
            onPressed: (reading || _busy) ? null : _addVideos,
            icon: const Icon(Icons.video_library_outlined),
            label: const Text('Add videos…'),
          ),
          const SizedBox(width: Fx.s12),
          if (reading) OutlinedButton(key: const Key('labeller-stop'), onPressed: _stopReading, child: const Text('Stop reading')),
          if (!reading && _status.state != 'idle') TextButton(key: const Key('labeller-clear'), onPressed: _clearRun, child: const Text('Clear this list')),
        ]),
        if (_status.videos.isEmpty) ...[
          const SizedBox(height: Fx.s8),
          Text('Choose one or more videos. They are read in the background; pictures for every model above appear below.', style: Fx.caption(context)),
        ],
        for (final v in _status.videos) _videoRow(context, v),
      ]),
      for (final m in _chosen) _modelCard(context, m, reading),
      if (_finished > 0)
        Text('Nothing is sent yet. When you go back, you are asked whether to send the $_finished finished pictures.', style: Fx.caption(context)),
    ];
  }

  Widget _modelCard(BuildContext context, VideoNeed m, bool reading) {
    final batches = _batchesBy[m.model] ?? const <VideoBatch>[];
    return _card(
      context,
      m.title,
      caption: _gets[m.model] ?? m.does,
      [
        if (batches.isEmpty)
          Text(reading ? 'The first batch appears in a moment…' : 'No batches yet. Add videos to make some.', key: Key('labeller-no-batches-${m.model}'), style: Fx.caption(context))
        else
          for (final b in batches) _batchRow(context, m, b),
      ],
    );
  }

  Widget _videoRow(BuildContext context, VideoFileStatus v) {
    final text = switch (v.state) {
      'reading' => 'Reading… ${v.percent}% · ${v.pictures} pictures so far',
      'done' => 'Done · ${v.pictures} pictures',
      'stopped' => 'Stopped · ${v.pictures} pictures',
      'failed' => v.error ?? 'Could not be read',
      _ => 'Waiting',
    };
    return Padding(
      padding: const EdgeInsets.only(top: Fx.s12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(v.name, overflow: TextOverflow.ellipsis),
        const SizedBox(height: 4),
        if (v.state == 'reading') LinearProgressIndicator(value: v.percent / 100),
        Text(text, style: v.state == 'failed' ? const TextStyle(color: Colors.redAccent) : Fx.caption(context)),
      ]),
    );
  }

  Widget _batchRow(BuildContext context, VideoNeed m, VideoBatch b) {
    final fraction = b.total == 0 ? 0.0 : b.done / b.total;
    return Padding(
      padding: const EdgeInsets.only(top: Fx.s12),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Batch ${b.number}${b.video.isEmpty ? '' : ' · ${b.video}'}', key: Key('labeller-batch-${b.task}-${m.model}'), overflow: TextOverflow.ellipsis),
            const SizedBox(height: 4),
            LinearProgressIndicator(value: fraction),
            const SizedBox(height: 4),
            Text('${b.done} of ${b.total} labelled', style: Fx.caption(context)),
          ]),
        ),
        const SizedBox(width: Fx.s12),
        if (b.waiting > 0)
          FilledButton(key: Key('labeller-label-${b.task}-${m.model}'), onPressed: _busy ? null : () => _label(m, b), child: Text('Label ${b.waiting}'))
        else
          OutlinedButton(key: Key('labeller-edit-${b.task}-${m.model}'), onPressed: _busy ? null : () => _label(m, b, finished: true), child: const Text('Edit labels')),
        if (b.waiting > 0 && b.finished > 0)
          TextButton(key: Key('labeller-editdone-${b.task}-${m.model}'), onPressed: _busy ? null : () => _label(m, b, finished: true), child: const Text('Edit finished')),
      ]),
    );
  }
}
