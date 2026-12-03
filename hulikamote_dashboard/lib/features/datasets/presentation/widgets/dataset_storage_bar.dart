import 'dart:async';

import 'package:flutter/material.dart';
import 'package:hulikamote_dashboard/features/datasets/data/dataset_viewer_api.dart';

/// Where the datasets are stored: on the laptop or on the external hard drive.
///
/// training_lab/datasets/ stays the one folder every tool reads; a dataset on the drive is a link there
/// (training_lab/data_tools/location.py does the moving). This strip sits above the dataset list and opens a dialog with
/// a Laptop / Hard drive switch per dataset and "all" buttons. A dataset that is training is never moved.
class DatasetStorageBar extends StatefulWidget {
  final DatasetViewerApi api;
  final VoidCallback onMoved;
  const DatasetStorageBar({super.key, required this.api, required this.onMoved});

  @override
  State<DatasetStorageBar> createState() => _DatasetStorageBarState();
}

class _DatasetStorageBarState extends State<DatasetStorageBar> {
  Map<String, dynamic>? _loc;
  Timer? _poll;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final loc = await widget.api.location();
      if (!mounted) return;
      final wasRunning = _running;
      setState(() => _loc = loc);
      if (_running) {
        _poll ??= Timer.periodic(const Duration(seconds: 2), (_) => _load());
      } else {
        _poll?.cancel();
        _poll = null;
        if (wasRunning) widget.onMoved();
      }
    } catch (_) {
      if (mounted) setState(() => _loc = {'error': true});
    }
  }

  bool get _running => (_loc?['job'] as Map?)?['state'] == 'running';
  List<Map<String, dynamic>> get _rows =>
      ((_loc?['datasets'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();

  Future<void> _move(String to, {List<String>? names}) async {
    try {
      await widget.api.moveLocation(to, datasets: names);
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e')));
    }
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    final rows = _rows;
    final onDrive = rows.where((r) => r['on'] == 'drive').length;
    final connected = _loc?['drive_connected'] == true;
    final lost = rows.where((r) => r['reachable'] != true).length;
    final job = _loc?['job'] as Map?;
    final String label;
    final IconData icon;
    Color color = const Color(0xFF5B8DEF);
    if (_loc == null) {
      label = 'Checking storage…';
      icon = Icons.storage;
    } else if (_running) {
      label = 'Moving ${job?['current'] ?? ''}  (${(job?['done'] as List?)?.length ?? 0}/${(job?['todo'] as List?)?.length ?? 0})';
      icon = Icons.drive_file_move_outline;
    } else if (lost > 0) {
      label = 'Hard drive not connected: $lost unreachable';
      icon = Icons.usb_off;
      color = const Color(0xFFE5534B);
    } else {
      label = onDrive == rows.length && rows.isNotEmpty
          ? 'All on the hard drive'
          : onDrive == 0
              ? 'All on the laptop'
              : '$onDrive of ${rows.length} on the hard drive';
      icon = onDrive > 0 ? Icons.save_outlined : Icons.laptop;
    }
    return Material(
      color: color.withValues(alpha: 0.08),
      child: InkWell(
        key: const Key('dataset-storage-bar'),
        onTap: _loc == null ? null : () => _openDialog(connected),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          child: Row(children: [
            if (_running)
              const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
            else
              Icon(icon, size: 18, color: color),
            const SizedBox(width: 10),
            Expanded(child: Text(label, style: const TextStyle(fontSize: 12.5), overflow: TextOverflow.ellipsis)),
            const Icon(Icons.chevron_right, size: 18),
          ]),
        ),
      ),
    );
  }

  Future<void> _openDialog(bool connected) async {
    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(builder: (ctx, setLocal) {
        Future<void> run(String to, {List<String>? names}) async {
          await _move(to, names: names);
          setLocal(() {});
          if (_running) {
            Timer.periodic(const Duration(seconds: 2), (t) {
              if (!ctx.mounted) return t.cancel();
              setLocal(() {});
              if (!_running) t.cancel();
            });
          }
        }

        final rows = _rows;
        final busy = _running;
        final done = ((_loc?['job'] as Map?)?['done'] as List?) ?? const [];
        return AlertDialog(
          title: const Text('Where the datasets are stored'),
          content: SizedBox(
            width: 520,
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(
                connected ? 'Hard drive: ${_loc?['drive']}' : 'Hard drive ${_loc?['drive']} is NOT connected.',
                style: TextStyle(color: connected ? null : const Color(0xFFE5534B), fontSize: 12.5),
              ),
              const SizedBox(height: 10),
              Flexible(
                child: ListView(shrinkWrap: true, children: [
                  for (final r in rows)
                    ListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      leading: Icon(r['on'] == 'drive' ? Icons.save_outlined : Icons.laptop, size: 20),
                      title: Text('${r['name']}'),
                      subtitle: Text(
                        r['training'] == true
                            ? 'Training now: cannot move'
                            : r['reachable'] != true
                                ? 'Not reachable (drive unplugged?)'
                                : r['on'] == 'drive'
                                    ? 'On the hard drive'
                                    : 'On the laptop',
                        style: const TextStyle(fontSize: 11.5),
                      ),
                      trailing: SegmentedButton<String>(
                        showSelectedIcon: false,
                        segments: const [
                          ButtonSegment(value: 'laptop', label: Text('Laptop')),
                          ButtonSegment(value: 'drive', label: Text('Hard drive')),
                        ],
                        selected: {'${r['on']}'},
                        onSelectionChanged: busy || r['training'] == true || !connected
                            ? null
                            : (s) => run(s.first, names: ['${r['name']}']),
                      ),
                    ),
                ]),
              ),
              if (done.isNotEmpty) ...[
                const Divider(),
                for (final d in done.reversed.take(4))
                  Text('${(d as Map)['name']}: ${d['result']}', style: const TextStyle(fontSize: 11.5)),
              ],
              const SizedBox(height: 8),
              const Text(
                'Moving copies every file, checks the copy, then switches. The old copy is kept as a backup '
                '(laptop copies go to training_lab/_datasets_laptop_copy/). Delete it yourself when you are happy.',
                style: TextStyle(fontSize: 11.5, color: Colors.grey),
              ),
            ]),
          ),
          actions: [
            TextButton(
              onPressed: busy || !connected ? null : () => run('laptop'),
              child: const Text('All to laptop'),
            ),
            FilledButton(
              onPressed: busy || !connected ? null : () => run('drive'),
              child: const Text('All to hard drive'),
            ),
            TextButton(onPressed: () => Navigator.of(ctx).pop(), child: const Text('Close')),
          ],
        );
      }),
    );
  }
}
