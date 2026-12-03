import 'package:flutter/material.dart';
import 'package:hulikamote_dashboard/features/datasets/data/dataset_viewer_api.dart';
import 'package:hulikamote_dashboard/features/datasets/presentation/widgets/dataset_quick_review.dart';

/// Bulk label changes, reached from the Gallery (the old Relabel tab is folded in here):
///  * [changeClassOfSelection] - the pictures picked in the Gallery: all their boxes, or only one class, become another class.
///  * [changeClassByRule]      - "every `class` box from `source` (in `split`)" becomes another class.
///  * [openQuickReview]        - the trucks -> pickups review, full screen.
/// Every change shows how many boxes / pictures it touches first and is one undo step (Ctrl+Z in the Gallery).

/// Returns true when labels changed.
Future<bool> changeClassOfSelection(
  BuildContext context, {
  required DatasetViewerApi api,
  required String dataset,
  required List<String> classNames,
  required List<Map<String, String>> pictures, // {'split', 'name'}
}) async {
  int? from; // null = every box
  int to = 0;
  final go = await showDialog<bool>(
    context: context,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, setLocal) => AlertDialog(
        title: Text('Change class in ${pictures.length} picture${pictures.length == 1 ? '' : 's'}'),
        content: _FromTo(
          classNames: classNames,
          from: from,
          to: to,
          fromLabel: 'Boxes',
          anyLabel: 'All boxes',
          onFrom: (v) => setLocal(() => from = v),
          onTo: (v) => setLocal(() => to = v),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Next')),
        ],
      ),
    ),
  );
  if (go != true || !context.mounted) return false;
  final items = [
    for (final p in pictures) {'split': p['split'], 'name': p['name'], 'index': null, 'from_class': from},
  ];
  return _previewAndApply(context, api: api, dataset: dataset, classNames: classNames, target: to, items: items);
}

Future<bool> changeClassByRule(
  BuildContext context, {
  required DatasetViewerApi api,
  required String dataset,
  required List<String> classNames,
  required List<String> sources,
}) async {
  if (sources.isEmpty || classNames.isEmpty) return false;
  String source = sources.first;
  String split = 'all';
  int from = 0;
  int to = classNames.length > 1 ? 1 : 0;
  final go = await showDialog<bool>(
    context: context,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, setLocal) => AlertDialog(
        title: const Text('Change class by rule'),
        content: SizedBox(
          width: 420,
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            _Field(
              label: 'Source',
              child: DropdownButton<String>(
                isExpanded: true,
                value: source,
                items: [for (final s in sources) DropdownMenuItem(value: s, child: Text(s, overflow: TextOverflow.ellipsis))],
                onChanged: (v) => setLocal(() => source = v ?? source),
              ),
            ),
            _Field(
              label: 'Split',
              child: SegmentedButton<String>(
                showSelectedIcon: false,
                segments: const [
                  ButtonSegment(value: 'all', label: Text('All')),
                  ButtonSegment(value: 'train', label: Text('Train')),
                  ButtonSegment(value: 'val', label: Text('Val')),
                  ButtonSegment(value: 'test', label: Text('Test')),
                ],
                selected: {split},
                onSelectionChanged: (s) => setLocal(() => split = s.first),
              ),
            ),
            _FromTo(
              classNames: classNames,
              from: from,
              to: to,
              fromLabel: 'Every',
              onFrom: (v) => setLocal(() => from = v ?? from),
              onTo: (v) => setLocal(() => to = v),
            ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Next')),
        ],
      ),
    ),
  );
  if (go != true || !context.mounted) return false;
  return _previewAndApply(context,
      api: api,
      dataset: dataset,
      classNames: classNames,
      target: to,
      rule: {'source': source, 'split': split, 'from_class': from});
}

Future<bool> openQuickReview(
  BuildContext context, {
  required DatasetViewerApi api,
  required String dataset,
  required List<String> classNames,
  required bool training,
}) async {
  var changed = false;
  await Navigator.of(context).push(MaterialPageRoute(
    builder: (_) => Scaffold(
      appBar: AppBar(title: const Text('Quick review: trucks or pickups')),
      body: DatasetQuickReview(
        api: api,
        dataset: dataset,
        classNames: classNames,
        training: training,
        onChanged: () async => changed = true,
      ),
    ),
  ));
  return changed;
}

Future<bool> _previewAndApply(
  BuildContext context, {
  required DatasetViewerApi api,
  required String dataset,
  required List<String> classNames,
  required int target,
  List<Map<String, Object?>>? items,
  Map<String, Object?>? rule,
}) async {
  void say(String m) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(m)));
  try {
    final preview = await api.previewRelabel(dataset, target, items: items, rule: rule);
    if (!context.mounted) return false;
    final boxes = (preview['boxes'] as num?)?.toInt() ?? 0;
    final pictures = (preview['pictures'] as num?)?.toInt() ?? 0;
    final mine = (preview['harvest_count'] as num?)?.toInt() ?? 0;
    if (boxes == 0) {
      say('Nothing to change: those boxes are already ${classNames[target]}.');
      return false;
    }
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('$boxes box${boxes == 1 ? '' : 'es'} → ${classNames[target]}'),
        content: Text('In $pictures picture${pictures == 1 ? '' : 's'}.'
            '${mine > 0 ? '\n$mine of them are your harvested pictures.' : ''}\nYou can undo it (Ctrl+Z).'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Change')),
        ],
      ),
    );
    if (ok != true || !context.mounted) return false;
    final done = await api.relabel(dataset, target, items: items, rule: rule, confirmHarvest: mine > 0);
    if (context.mounted) say('Changed ${done['boxes']} boxes in ${done['pictures']} pictures.');
    return true;
  } catch (e) {
    if (context.mounted) say('$e');
    return false;
  }
}

class _FromTo extends StatelessWidget {
  final List<String> classNames;
  final int? from;
  final int to;
  final String fromLabel;
  final String? anyLabel; // shown as the "every box" choice when set
  final ValueChanged<int?> onFrom;
  final ValueChanged<int> onTo;
  const _FromTo({
    required this.classNames,
    required this.from,
    required this.to,
    required this.fromLabel,
    this.anyLabel,
    required this.onFrom,
    required this.onTo,
  });

  @override
  Widget build(BuildContext context) => Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        _Field(
          label: fromLabel,
          child: DropdownButton<int?>(
            isExpanded: true,
            value: from,
            items: [
              if (anyLabel != null) DropdownMenuItem<int?>(value: null, child: Text(anyLabel!)),
              for (var i = 0; i < classNames.length; i++) DropdownMenuItem<int?>(value: i, child: Text(classNames[i])),
            ],
            onChanged: onFrom,
          ),
        ),
        _Field(
          label: 'Becomes',
          child: DropdownButton<int>(
            isExpanded: true,
            value: to,
            items: [for (var i = 0; i < classNames.length; i++) DropdownMenuItem(value: i, child: Text(classNames[i]))],
            onChanged: (v) => onTo(v ?? to),
          ),
        ),
      ]);
}

class _Field extends StatelessWidget {
  final String label;
  final Widget child;
  const _Field({required this.label, required this.child});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: Row(children: [
          SizedBox(width: 72, child: Text(label, style: const TextStyle(color: Colors.grey))),
          Expanded(child: child),
        ]),
      );
}
