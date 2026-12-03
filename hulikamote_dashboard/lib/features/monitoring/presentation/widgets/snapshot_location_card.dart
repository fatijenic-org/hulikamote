import 'dart:async';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../../../../core/services/backend_control.dart';
import '../../../forensic/presentation/widgets/fx.dart';
import '../../data/camera_api.dart';

/// "Where photos are kept": the folder for the evidence photos (the snapshots), for example a folder on an external drive.
///
/// The choice is the DEFAULT for every later run (the backend keeps it in snapshot_location.json). It applies after the backend restarts.
/// Photos saved before can be moved to the new place in the background. When the chosen drive is not there, the backend keeps the photos on
/// this PC and this card says so, so nothing is lost and nothing stops.
class SnapshotLocationCard extends StatefulWidget {
  const SnapshotLocationCard({super.key, required this.api, this.enabled = true, this.control, this.pickFolder});

  final CameraApi api;
  final bool enabled;

  /// Restarts the backend (the sidebar's control by default; tests give their own).
  final BackendControl? control;

  /// Opens the folder chooser (the system one by default; tests give their own).
  final Future<String?> Function()? pickFolder;

  @override
  State<SnapshotLocationCard> createState() => _SnapshotLocationCardState();
}

class _SnapshotLocationCardState extends State<SnapshotLocationCard> {
  Map<String, dynamic>? _status;
  String? _loadError;
  String? _picked;                    // a folder chosen here, not yet kept as the default
  Map<String, dynamic>? _check;       // the backend's verdict on it: {ok, reason, free_gb}
  Map<String, dynamic>? _size;        // what the photos weigh now: {files, gb, complete}
  bool _move = true;
  bool _busy = false;
  String? _error;
  Timer? _timer;

  BackendControl get _control => widget.control ?? BackendControl.instance;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Map<String, dynamic> get _moveInfo => (_status?['move'] as Map?)?.cast<String, dynamic>() ?? const {};
  bool get _moving => _moveInfo['state'] == 'running';

  Future<void> _load() async {
    try {
      final s = await widget.api.snapshotLocation();
      if (!mounted) return;
      setState(() {
        _status = s;
        _loadError = null;
      });
      _watchMove();
    } catch (e) {
      if (mounted) setState(() => _loadError = '$e'.replaceFirst('Exception: ', ''));
    }
  }

  /// While photos are being moved, ask the backend how far it is (every 3 s); stop when it ends.
  void _watchMove() {
    _timer?.cancel();
    if (!_moving) return;
    _timer = Timer.periodic(const Duration(seconds: 3), (t) async {
      try {
        final s = await widget.api.snapshotLocation();
        if (!mounted) return;
        setState(() => _status = s);
        if (!_moving) t.cancel();
      } catch (_) {
        // the backend is busy or restarting: try again at the next tick
      }
    });
  }

  Future<void> _choose() async {
    final dir = await (widget.pickFolder ?? FilePicker.getDirectoryPath)();
    if (dir == null || !mounted) return;
    setState(() {
      _picked = dir;
      _check = null;
      _size = null;
      _error = null;
    });
    try {
      final check = await widget.api.checkSnapshotLocation(dir);
      if (!mounted) return;
      setState(() => _check = check);
      if (check['ok'] == true) {
        final size = await widget.api.snapshotSize();
        if (mounted) setState(() => _size = size);
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e'.replaceFirst('Exception: ', ''));
    }
  }

  Future<void> _keep(String dir, {required bool move}) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final s = await widget.api.setSnapshotLocation(dir, move: move);
      if (!mounted) return;
      setState(() {
        _status = s;
        _picked = null;
        _check = null;
        _size = null;
      });
      _watchMove();
    } catch (e) {
      if (mounted) setState(() => _error = '$e'.replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _resume() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final s = await widget.api.resumeSnapshotMove();
      if (!mounted) return;
      setState(() => _status = s);
      _watchMove();
    } catch (e) {
      if (mounted) setState(() => _error = '$e'.replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = _status;
    final canAct = widget.enabled && !_busy && !_moving;
    return FxCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('WHERE PHOTOS ARE KEPT', style: Fx.label(context)),
        const SizedBox(height: Fx.s8),
        if (_loadError != null)
          FxBanner(
            key: const ValueKey('snapshot-load-error'),
            color: Fx.warning,
            icon: Icons.info_outline,
            message: 'The backend did not answer: $_loadError',
            action: TextButton(onPressed: _load, child: const Text('Try again')),
          )
        else if (s == null)
          const LinearProgressIndicator()
        else ...[
          _where(context, s),
          if (s['using_fallback'] == true) ...[
            const SizedBox(height: Fx.s8),
            FxBanner(
              key: const ValueKey('snapshot-fallback'),
              color: Fx.warning,
              icon: Icons.usb_off,
              message: 'The folder you chose (${s['chosen']}) cannot be used now: ${s['fallback_reason']}. '
                  'Photos are kept on this PC until it is back; restart the backend after you plug it in.',
            ),
          ] else if (s['writable_now'] == false) ...[
            const SizedBox(height: Fx.s8),
            FxBanner(
              key: const ValueKey('snapshot-lost'),
              color: Fx.warning,
              icon: Icons.usb_off,
              message: 'The folder stopped answering (${s['problem_now']}). New photos are kept on this PC meanwhile.',
            ),
          ],
          if (_moving) _moveProgress(context) else ..._moveEnded(context),
          if (s['restart_needed'] == true && !_moving) ...[
            const SizedBox(height: Fx.s8),
            ListenableBuilder(
              listenable: _control,
              builder: (context, _) => FxBanner(
                key: const ValueKey('snapshot-restart'),
                color: Fx.warning,
                icon: Icons.restart_alt,
                message: 'Saved as the default. The backend uses it after it restarts.',
                action: TextButton(
                  onPressed: widget.enabled ? () => _control.restart() : null,
                  child: const Text('Restart backend'),
                ),
              ),
            ),
          ],
        ],
        const SizedBox(height: Fx.s8),
        if (_picked == null)
          Wrap(spacing: Fx.s8, runSpacing: Fx.s8, children: [
            OutlinedButton.icon(
              key: const ValueKey('snapshot-choose'),
              onPressed: canAct ? _choose : null,
              icon: const Icon(Icons.folder_open, size: 18),
              label: const Text('Choose folder…'),
            ),
            if (s != null && '${s['chosen']}'.isNotEmpty)
              OutlinedButton(
                key: const ValueKey('snapshot-back'),
                onPressed: canAct ? () => _keep('', move: false) : null,
                child: const Text('Use this PC again'),
              ),
          ])
        else
          _picker(context, canAct),
        if (_error != null) ...[const SizedBox(height: Fx.s8), FxBanner(key: const ValueKey('snapshot-error'), message: _error!)],
        const SizedBox(height: Fx.s8),
        Text(
          'The photos of flagged vehicles are saved here, one folder per run. A folder on an external drive keeps this PC free. '
          'It stays the default for the next runs. Stop the Live Monitor before you change it.',
          style: Fx.caption(context),
        ),
      ]),
    );
  }

  Widget _where(BuildContext context, Map<String, dynamic> s) {
    final free = s['free_gb'];
    return Row(children: [
      const Icon(Icons.photo_library_outlined, size: 18),
      const SizedBox(width: Fx.s8),
      Expanded(
        child: Text(
          '${s['active']}${free is num ? '   ($free GB free)' : ''}',
          key: const ValueKey('snapshot-active'),
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: Fx.body(context),
        ),
      ),
    ]);
  }

  Widget _moveProgress(BuildContext context) {
    final m = _moveInfo;
    final percent = (m['percent'] as num?)?.toInt() ?? 0;
    return Padding(
      padding: const EdgeInsets.only(top: Fx.s8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        LinearProgressIndicator(key: const ValueKey('snapshot-progress'), value: percent / 100),
        const SizedBox(height: Fx.s4),
        Text('Moving the photos… $percent %  (${m['left']} of ${m['total']} left). Keep the Live Monitor stopped until it is done.',
            style: Fx.caption(context)),
      ]),
    );
  }

  List<Widget> _moveEnded(BuildContext context) {
    final m = _moveInfo;
    if (m['state'] == 'stopped') {
      return [
        const SizedBox(height: Fx.s8),
        FxBanner(
          key: const ValueKey('snapshot-stopped'),
          color: Fx.warning,
          icon: Icons.sync_problem,
          message: 'The move stopped with ${m['left']} photos still in the old place (the drive may have dropped). Nothing was lost.',
          action: TextButton(onPressed: widget.enabled && !_busy ? _resume : null, child: const Text('Carry on')),
        ),
      ];
    }
    if (m['state'] == 'done') {
      return [
        const SizedBox(height: Fx.s8),
        Text('The photos were moved.', key: const ValueKey('snapshot-done'), style: Fx.caption(context)),
      ];
    }
    return const [];
  }

  Widget _picker(BuildContext context, bool canAct) {
    final ok = _check?['ok'] == true;
    final files = (_size?['files'] as num?)?.toInt();
    final gb = _size?['gb'];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(_picked!, key: const ValueKey('snapshot-picked'), style: Fx.body(context), maxLines: 2, overflow: TextOverflow.ellipsis),
      if (_check == null && _error == null) ...[const SizedBox(height: Fx.s4), const LinearProgressIndicator()],
      if (_check != null && !ok) ...[
        const SizedBox(height: Fx.s4),
        FxBanner(key: const ValueKey('snapshot-unfit'), message: '${_check!['reason']}'),
      ],
      if (ok && files != null && files > 0)
        CheckboxListTile(
          key: const ValueKey('snapshot-move'),
          contentPadding: EdgeInsets.zero,
          controlAffinity: ListTileControlAffinity.leading,
          value: _move,
          onChanged: canAct ? (v) => setState(() => _move = v ?? true) : null,
          title: Text('Move the $files photos already saved ($gb GB) to it'),
          subtitle: const Text('Recommended: the old runs stay in the library. It runs in the background.'),
        ),
      const SizedBox(height: Fx.s8),
      Wrap(spacing: Fx.s8, runSpacing: Fx.s8, children: [
        FilledButton(
          key: const ValueKey('snapshot-keep'),
          onPressed: canAct && ok ? () => _keep(_picked!, move: _move && (files ?? 0) > 0) : null,
          child: Text(_busy ? 'Saving…' : 'Use as the default'),
        ),
        TextButton(
          key: const ValueKey('snapshot-cancel'),
          onPressed: _busy ? null : () => setState(() => _picked = null),
          child: const Text('Cancel'),
        ),
      ]),
    ]);
  }
}
