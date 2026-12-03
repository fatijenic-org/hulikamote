import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../../forensic/domain/analysis_draft.dart';
import '../../../forensic/domain/violation_catalog.dart';
import '../../../forensic/presentation/widgets/fx.dart';
import '../../domain/trim_session.dart';
import '../../domain/trimmer_controller.dart';
import 'trim_setup_dialog.dart';

/// What a labelled violation needs from the road setup of its video.
enum DrawNeed {
  /// A zone, line or sign MUST be drawn, or the rule can judge nothing (red light, pedestrian lane ...).
  mustDraw,

  /// It watches the whole picture when nothing is drawn; a drawn zone only narrows it.
  wholePicture,

  /// A model check (helmet, plate ...): nothing to draw.
  nothing,
}

/// The need of one violation.
DrawNeed drawNeedOf(String key) {
  if (!ViolationCatalog.of(key).needsZone) return DrawNeed.nothing;
  if (AnalysisDraft.wholeFrameKeys.contains(key) || key == 'crossing_solid_line') return DrawNeed.wholePicture;
  return DrawNeed.mustDraw;
}

/// The violations labelled on [session] (no "clean").
List<String> labelledViolations(TrimSession session) {
  final keys = <String>{};
  for (final c in session.labelled) {
    keys.addAll(c.labels.where((k) => k != cleanLabel));
  }
  return keys.toList()..sort();
}

/// Labelled violations that must be drawn but are not in the video's setup: their clips cannot be scored.
List<String> undrawn(TrimSession session, TrimmerController controller) {
  final drawn = controller.activeSetup?.violations ?? const <String>[];
  return [for (final k in labelledViolations(session)) if (drawNeedOf(k) == DrawNeed.mustDraw && !drawn.contains(k)) k];
}

/// "This camera": the camera name and the road setup of the open video, with one line per labelled violation that says what
/// it needs (red = draw it, green = drawn, grey = nothing to draw). One setup per video; every slice of the video uses it.
class CameraCard extends StatefulWidget {
  const CameraCard({super.key, required this.session, required this.controller, required this.position, required this.onMessage});

  final TrimSession session;
  final TrimmerController controller;
  final ValueListenable<double> position;
  final void Function(String message) onMessage;

  @override
  State<CameraCard> createState() => _CameraCardState();
}

class _CameraCardState extends State<CameraCard> {
  late final _camera = TextEditingController(text: widget.session.camera);

  @override
  void didUpdateWidget(CameraCard old) {
    super.didUpdateWidget(old);
    if (old.session != widget.session) _camera.text = widget.session.camera;
  }

  @override
  void dispose() {
    _camera.dispose();
    super.dispose();
  }

  Future<void> _draw() async {
    final s = widget.session;
    final keys = labelledViolations(s);
    final id = await showTrimSetupDialog(
      context,
      videoPath: s.path,
      videoName: s.name,
      seconds: widget.position.value,
      preselect: [for (final k in keys) if (drawNeedOf(k) != DrawNeed.nothing) k],
      name: '${s.cameraTag} road',
    );
    if (id == null) return;
    await widget.controller.loadSetups();
    widget.controller.setSetup(id);
    widget.onMessage('Road saved for this video. Every slice uses it.');
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.session;
    final c = widget.controller;
    return ListenableBuilder(
      listenable: Listenable.merge([s, c]),
      builder: (context, _) {
        final keys = labelledViolations(s);
        final missing = undrawn(s, c);
        final drawn = c.activeSetup?.violations ?? const <String>[];
        return Padding(
          padding: const EdgeInsets.all(Fx.s8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            TextField(
              key: const ValueKey('bench-camera'),
              controller: _camera,
              onChanged: s.setCamera,
              decoration: InputDecoration(
                isDense: true,
                labelText: 'Camera / place',
                hintText: s.cameraTag,
                helperText: 'Every clip of this video is tagged with it.',
                border: const OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: Fx.s12),
            DropdownButtonFormField<String?>(
              key: ValueKey('bench-road-${s.path}-${c.setups.length}'),
              isExpanded: true,
              initialValue: c.activeSetup?.id,
              decoration: const InputDecoration(isDense: true, labelText: 'Road drawing of this camera', border: OutlineInputBorder()),
              items: [
                const DropdownMenuItem<String?>(value: null, child: Text('Nothing drawn')),
                for (final p in c.setups) DropdownMenuItem<String?>(value: p.id, child: Text(p.name, overflow: TextOverflow.ellipsis)),
              ],
              onChanged: c.setSetup,
            ),
            const SizedBox(height: Fx.s8),
            FilledButton.tonalIcon(
              key: const ValueKey('bench-draw'),
              onPressed: _draw,
              icon: const Icon(Icons.draw_outlined, size: 18),
              label: Text(missing.isNotEmpty ? 'Draw ${missing.length} on the picture' : (c.activeSetup == null ? 'Draw the road' : 'Draw again')),
            ),
            const SizedBox(height: Fx.s12),
            if (keys.isEmpty)
              Text('Label a slice first. Then this shows what each violation needs.', style: Fx.caption(context))
            else ...[
              for (final k in keys) _row(context, k, drawn.contains(k)),
              const SizedBox(height: Fx.s8),
              _banner(context, missing),
            ],
          ]),
        );
      },
    );
  }

  /// "3 here · 7/10": events labelled on this video, and how full the benchmark folder is for this violation.
  String _progress(String key) {
    var here = 0;
    for (final c in widget.session.labelled) {
      if (c.labels.contains(key)) here += c.count;
    }
    final rows = widget.controller.stats?.rows ?? const [];
    final row = rows.where((r) => r.violation == key).firstOrNull;
    return row == null ? '$here here' : '$here here · ${row.events}/${row.need}';
  }

  Widget _row(BuildContext context, String key, bool isDrawn) {
    final need = drawNeedOf(key);
    final (color, icon, text) = switch (need) {
      _ when isDrawn => (Fx.success, Icons.check_circle, 'drawn'),
      DrawNeed.mustDraw => (Fx.danger, Icons.error, 'draw it'),
      DrawNeed.wholePicture => (Fx.muted(context), Icons.crop_free, 'whole picture'),
      DrawNeed.nothing => (Fx.muted(context), Icons.remove_circle_outline, 'nothing to draw'),
    };
    return Tooltip(
      message: switch (need) {
        _ when isDrawn => 'Scored inside the zone, line or sign of the road drawing.',
        DrawNeed.mustDraw => 'This rule judges a drawn zone, line or sign. Without it the clips cannot be scored.',
        DrawNeed.wholePicture => 'Watches the whole view when nothing is drawn. Draw a zone only to limit it to one part.',
        DrawNeed.nothing => 'A model looks at each vehicle. There is nothing to draw.',
      },
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(children: [
          Icon(icon, size: 16, color: color),
          const SizedBox(width: Fx.s8),
          Expanded(child: Text(ViolationCatalog.of(key).label, style: Fx.body(context), overflow: TextOverflow.ellipsis)),
          Tooltip(
            message: 'Events labelled on this video  /  events in the benchmark folder of the goal (a score needs at least that many)',
            child: Text(_progress(key), style: Fx.caption(context)),
          ),
          const SizedBox(width: Fx.s8),
          Text(text, style: Fx.caption(context).copyWith(color: color, fontWeight: FontWeight.w600)),
        ]),
      ),
    );
  }

  Widget _banner(BuildContext context, List<String> missing) {
    final ok = missing.isEmpty;
    final color = ok ? Fx.success : Fx.danger;
    return Container(
      padding: const EdgeInsets.all(Fx.s8),
      decoration: BoxDecoration(color: color.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(8), border: Border.all(color: color.withValues(alpha: 0.5))),
      child: Text(
        ok ? 'Ready. Every labelled violation can be scored.' : 'Draw first: ${missing.map((k) => ViolationCatalog.of(k).label).join(', ')}.',
        style: Fx.caption(context).copyWith(color: color, fontWeight: FontWeight.w700),
      ),
    );
  }
}
