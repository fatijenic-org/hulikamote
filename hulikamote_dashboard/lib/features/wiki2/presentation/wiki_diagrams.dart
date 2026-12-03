import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../forensic/presentation/widgets/fx.dart';
import '../domain/wiki_entry.dart';

/// The pictures of the wiki. Each one answers ONE question, uses the numbers that are really in the code ([WikiEntry.constants]) and
/// moves only when the reader asks it to (Play, or dragging). One accent colour, no decoration.
Widget? wikiDiagram(String id, WikiEntry entry) => switch (id) {
  'jump' => const _Frame(title: 'Two cars, one tracker number. Press Play, then switch the guard on.', child: JumpDiagram()),
  'same_car' => _Frame(
    title: 'Drag the test box. Is it the same car?',
    child: SameCarDiagram(
      back: entry.constant('BACK_TOL', 0.3),
      aheadFactor: entry.constant('AHEAD_FACTOR', 1.6),
      aheadSlack: entry.constant('AHEAD_SLACK', 0.35),
      side: entry.constant('SIDE_TOL', 0.45),
      sidePerTravel: entry.constant('SIDE_PER_TRAVEL', 0.12),
    ),
  ),
  'video_input' => const _Frame(title: 'Pick a video or a camera, then press Play. Which road does it take?', child: VideoInputDiagram()),
  _ => null,
};

class _Frame extends StatelessWidget {
  const _Frame({required this.title, required this.child});
  final String title;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.symmetric(vertical: Fx.s16),
      padding: const EdgeInsets.all(Fx.s16),
      decoration: BoxDecoration(
        color: Fx.panel(context),
        borderRadius: BorderRadius.circular(Fx.radius),
        border: Border.all(color: Fx.border(context)),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(title, style: Fx.caption(context).copyWith(fontWeight: FontWeight.w600)),
        const SizedBox(height: Fx.s12),
        child,
      ]),
    );
  }
}

// ── The track guard ───────────────────────────────────────────────────────────────────────────────────────────────

class SameCarDiagram extends StatefulWidget {
  const SameCarDiagram({
    super.key,
    required this.back,
    required this.aheadFactor,
    required this.aheadSlack,
    required this.side,
    required this.sidePerTravel,
  });

  final double back, aheadFactor, aheadSlack, side, sidePerTravel;

  @override
  State<SameCarDiagram> createState() => _SameCarDiagramState();
}

class _SameCarDiagramState extends State<SameCarDiagram> {
  // In box sizes, from the middle of the car: x to the right, y UP the picture (the way the car is going).
  Offset _test = const Offset(0, 1.1);
  double _travel = 0.6; // how far the car's own speed takes it between two pictures, in box sizes
  static const _carW = 0.8, _carH = 1.0; // the car's box, in box sizes

  String _verdict() {
    final along = _test.dy, across = _test.dx.abs();
    if (along < -widget.back) return 'Behind the car. Rejected: a car that drove on does not appear behind its last place.';
    if (along > widget.aheadFactor * _travel + widget.aheadSlack) return 'Too far ahead. Rejected: that is the car in front.';
    if (across > widget.side * _carW + widget.sidePerTravel * _travel) return 'Beside the car. Rejected: that is the next lane, or the other side.';
    return 'Where this car could be. Accepted.';
  }

  bool get _ok => _verdict().endsWith('Accepted.');

  @override
  Widget build(BuildContext context) {
    final verdict = _verdict();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      LayoutBuilder(builder: (context, box) {
        final w = box.maxWidth;
        const h = 300.0;
        final unit = math.min(70.0, w / 7);
        final origin = Offset(w / 2, h - 80); // the middle of the car
        Offset toPx(Offset u) => Offset(origin.dx + u.dx * unit, origin.dy - u.dy * unit);
        Offset toUnits(Offset p) => Offset((p.dx - origin.dx) / unit, (origin.dy - p.dy) / unit);
        return GestureDetector(
          onPanUpdate: (d) => setState(() => _test = toUnits(d.localPosition).translate(0, 0)),
          onPanStart: (d) => setState(() => _test = toUnits(d.localPosition)),
          onTapDown: (d) => setState(() => _test = toUnits(d.localPosition)),
          child: SizedBox(
            width: w,
            height: h,
            child: CustomPaint(
              painter: _SameCarPainter(
                unit: unit,
                origin: origin,
                test: _test,
                ok: _ok,
                travel: _travel,
                back: widget.back,
                aheadFactor: widget.aheadFactor,
                aheadSlack: widget.aheadSlack,
                side: widget.side,
                sidePerTravel: widget.sidePerTravel,
                carW: _carW,
                carH: _carH,
                ink: Theme.of(context).colorScheme.onSurface,
                muted: Fx.muted(context),
                danger: Fx.danger,
                toPx: toPx,
              ),
            ),
          ),
        );
      }),
      const SizedBox(height: Fx.s8),
      Text(verdict, key: const ValueKey('same-car-verdict'), style: Fx.body(context).copyWith(fontWeight: FontWeight.w600, color: _ok ? Fx.success : Fx.danger)),
      const SizedBox(height: Fx.s8),
      Wrap(spacing: Fx.s8, runSpacing: Fx.s8, crossAxisAlignment: WrapCrossAlignment.center, children: [
        for (final (label, at) in const [('Same car', Offset(0.05, 0.6)), ('Behind', Offset(0, -1.0)), ('Car in front', Offset(0, 2.0)), ('Next lane', Offset(1.3, 0.5))])
          OutlinedButton(onPressed: () => setState(() => _test = at), child: Text(label)),
        SizedBox(
          width: 250,
          child: Row(children: [
            Text('Car speed', style: Fx.caption(context)),
            Expanded(child: Slider(value: _travel, min: 0, max: 2, onChanged: (v) => setState(() => _travel = v))),
          ]),
        ),
      ]),
      Text('Distances are in box sizes (the longer side of the car). The shaded area is built from the numbers in the code.', style: Fx.caption(context)),
    ]);
  }
}

class _SameCarPainter extends CustomPainter {
  _SameCarPainter({
    required this.unit,
    required this.origin,
    required this.test,
    required this.ok,
    required this.travel,
    required this.back,
    required this.aheadFactor,
    required this.aheadSlack,
    required this.side,
    required this.sidePerTravel,
    required this.carW,
    required this.carH,
    required this.ink,
    required this.muted,
    required this.danger,
    required this.toPx,
  });

  final double unit, travel, back, aheadFactor, aheadSlack, side, sidePerTravel, carW, carH;
  final Offset origin, test;
  final bool ok;
  final Color ink, muted, danger;
  final Offset Function(Offset) toPx;

  Rect _unitRect(double x0, double y0, double x1, double y1) => Rect.fromPoints(toPx(Offset(x0, y1)), toPx(Offset(x1, y0)));

  @override
  void paint(Canvas canvas, Size size) {
    // the accepted area
    final across = side * carW + sidePerTravel * travel;
    final zone = _unitRect(-across, -back, across, aheadFactor * travel + aheadSlack);
    canvas.drawRect(zone, Paint()..color = Fx.accent.withValues(alpha: 0.10));
    final edge = Paint()..color = Fx.accent..style = PaintingStyle.stroke..strokeWidth = 1.5;
    canvas.drawRect(zone, edge);
    _label(canvas, 'accepted area', zone.topLeft + const Offset(6, 4), Fx.accent);
    // the car, and the way it goes
    final car = _unitRect(-carW / 2, -carH / 2, carW / 2, carH / 2);
    canvas.drawRRect(RRect.fromRectAndRadius(car, const Radius.circular(4)), Paint()..color = ink.withValues(alpha: 0.85));
    _label(canvas, 'car', car.center - const Offset(8, 7), Colors.white);
    final tip = toPx(const Offset(0, 0.9));
    final arrow = Paint()..color = Colors.white..strokeWidth = 2..style = PaintingStyle.stroke;
    canvas.drawLine(toPx(const Offset(0, 0.0)), tip, arrow);
    canvas.drawLine(tip, tip + const Offset(-5, 7), arrow);
    canvas.drawLine(tip, tip + const Offset(5, 7), arrow);
    _label(canvas, 'direction of travel', toPx(const Offset(0, 2.9)) + const Offset(-52, 0), muted);
    canvas.drawLine(toPx(const Offset(0, 2.4)), toPx(const Offset(0, 2.85)), Paint()..color = muted..strokeWidth = 1);
    // the test box
    final c = ok ? Fx.success : danger;
    final box = _unitRect(test.dx - carW / 2, test.dy - carH / 2, test.dx + carW / 2, test.dy + carH / 2);
    canvas.drawRRect(RRect.fromRectAndRadius(box, const Radius.circular(4)), Paint()..color = c.withValues(alpha: 0.18));
    canvas.drawRRect(RRect.fromRectAndRadius(box, const Radius.circular(4)), Paint()..color = c..style = PaintingStyle.stroke..strokeWidth = 2);
    _label(canvas, 'test box', box.center - const Offset(20, 7), c);
  }

  void _label(Canvas canvas, String s, Offset at, Color c) {
    (TextPainter(text: TextSpan(text: s, style: TextStyle(color: c, fontSize: 11)), textDirection: TextDirection.ltr)..layout()).paint(canvas, at);
  }

  @override
  bool shouldRepaint(covariant _SameCarPainter old) => true;
}


// ── What the guard does to a ticket ───────────────────────────────────────────────────────────────────────────────

/// Car A drives up the left lane, car B up the right lane, a little behind. Halfway, the tracker gives A's number (7) to B.
/// Guard off: folder 7 follows both cars and its path jumps across. Guard on: B is cut away into a folder of its own.
class JumpDiagram extends StatefulWidget {
  const JumpDiagram({super.key});

  @override
  State<JumpDiagram> createState() => _JumpDiagramState();
}

class _JumpDiagramState extends State<JumpDiagram> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(seconds: 5))..value = 1;
  bool _guard = false;

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      AnimatedBuilder(
        animation: _c,
        builder: (context, _) => SizedBox(
          height: 250,
          width: double.infinity,
          child: CustomPaint(
            painter: _JumpPainter(
              t: _c.value,
              guard: _guard,
              ink: Theme.of(context).colorScheme.onSurface,
              muted: Fx.muted(context),
            ),
          ),
        ),
      ),
      const SizedBox(height: Fx.s8),
      Text(
        _guard
            ? 'The guard sees that B is beside where car 7 was heading, so B starts a new folder. Each folder has one car.'
            : 'No guard: folder 7 now holds two cars. Its path jumps across the road, and so would its photos.',
        key: const ValueKey('jump-summary'),
        style: Fx.body(context).copyWith(fontWeight: FontWeight.w600, color: _guard ? Fx.success : Fx.danger),
      ),
      const SizedBox(height: Fx.s8),
      Row(children: [
        Switch(key: const ValueKey('jump-guard'), value: _guard, onChanged: (v) => setState(() => _guard = v)),
        const SizedBox(width: 6),
        Text('Track guard', style: Fx.body(context)),
        const SizedBox(width: Fx.s16),
        TextButton.icon(onPressed: () => _c.forward(from: 0), icon: const Icon(Icons.play_arrow, size: 18), label: const Text('Play')),
      ]),
    ]);
  }
}

class _JumpPainter extends CustomPainter {
  _JumpPainter({required this.t, required this.guard, required this.ink, required this.muted});

  final double t;
  final bool guard;
  final Color ink, muted;
  static const _swap = 0.5; // when the tracker hands number 7 to the other car

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width, h = size.height;
    final laneA = w * 0.32, laneB = w * 0.68;
    Offset a(double u) => Offset(laneA, h * (0.88 - 0.78 * u));
    Offset b(double u) => Offset(laneB, h * (0.96 - 0.78 * u)); // a little behind A
    final road = Paint()..color = muted.withValues(alpha: 0.35)..strokeWidth = 1;
    canvas.drawLine(Offset(w * 0.12, 0), Offset(w * 0.12, h), road);
    canvas.drawLine(Offset(w * 0.88, 0), Offset(w * 0.88, h), road);
    for (var y = 0.0; y < h; y += 18) {
      canvas.drawLine(Offset(w * 0.5, y), Offset(w * 0.5, y + 9), road);
    }
    const steps = 40;
    Path trail(double from, double to, Offset Function(double) at) {
      final p = Path()..moveTo(at(from).dx, at(from).dy);
      for (var i = 1; i <= steps; i++) {
        final u = from + (to - from) * i / steps;
        p.lineTo(at(u).dx, at(u).dy);
      }
      return p;
    }

    final now = t.clamp(0.0, 1.0);
    Paint line(Color c) => Paint()..color = c..style = PaintingStyle.stroke..strokeWidth = 3..strokeCap = StrokeCap.round;
    canvas.drawPath(trail(0, math.min(now, _swap), a), line(Fx.accent));
    if (now > _swap) {
      if (!guard) {
        _dashed(canvas, a(_swap), b(_swap), Paint()..color = Fx.danger..strokeWidth = 2.5);
        canvas.drawPath(trail(_swap, now, b), line(Fx.accent));
      } else {
        canvas.drawPath(trail(_swap, now, b), line(Fx.success));
      }
    }
    _car(canvas, a(now), Fx.accent, 'A');
    _car(canvas, b(now), now > _swap ? (guard ? Fx.success : Fx.accent) : muted, 'B');
    _text(canvas, 'folder 7', a(math.min(now, _swap)) + const Offset(-64, -30), Fx.accent, 12);
    if (now > _swap && guard) _text(canvas, 'new folder', b(now) + const Offset(24, -8), Fx.success, 12);
    if (now > _swap && !guard) _text(canvas, 'jump', Offset((a(_swap).dx + b(_swap).dx) / 2 - 12, a(_swap).dy - 18), Fx.danger, 12);
    if (now >= _swap && guard) _text(canvas, 'rejected: beside', Offset((a(_swap).dx + b(_swap).dx) / 2 - 44, a(_swap).dy + 4), Fx.danger, 11);
  }

  void _car(Canvas canvas, Offset c, Color color, String label) {
    final r = RRect.fromRectAndRadius(Rect.fromCenter(center: c, width: 26, height: 40), const Radius.circular(5));
    canvas.drawRRect(r, Paint()..color = color.withValues(alpha: 0.9));
    _text(canvas, label, c - const Offset(4, 8), Colors.white, 13);
  }

  void _dashed(Canvas canvas, Offset from, Offset to, Paint paint) {
    final d = to - from;
    final n = math.max(2, (d.distance / 10).floor());
    for (var i = 0; i < n; i += 2) {
      canvas.drawLine(from + d * (i / n), from + d * ((i + 1) / n), paint);
    }
  }

  void _text(Canvas canvas, String s, Offset at, Color c, double fs) {
    (TextPainter(text: TextSpan(text: s, style: TextStyle(color: c, fontSize: fs, fontWeight: FontWeight.w600)), textDirection: TextDirection.ltr)..layout()).paint(canvas, at);
  }

  @override
  bool shouldRepaint(covariant _JumpPainter old) => true;
}


// ── Video input: auto-convert ─────────────────────────────────────────────────────────────────────────────────────

/// One input the reader can pick, and the road it takes: 'plain' plays as it is, 'convert' is converted once, 'pipe' is a stream
/// that ffmpeg reads for OpenCV.
class _Input {
  const _Input(this.label, this.icon, this.road, this.why);
  final String label;
  final IconData icon;
  final String road;
  final String why;
}

const _inputs = [
  _Input('Normal .mp4', Icons.movie_outlined, 'plain', 'OpenCV reads it well. Nothing to do: it plays at once.'),
  _Input('CCTV export (.dav, .264)', Icons.videocam_outlined, 'convert', 'A recorder format. It is converted once to a plain .mp4, then kept for next time.'),
  _Input('Phone video', Icons.phone_android, 'convert', 'Its frame rate changes while it records. It is converted once to a steady speed.'),
  _Input('Normal CCTV stream', Icons.router_outlined, 'plain', 'Most cameras send H.264. OpenCV reads it directly.'),
  _Input('H.265 camera stream', Icons.settings_input_antenna, 'pipe', 'OpenCV opens it but gets no picture twice. ffmpeg then reads the stream and hands over plain pictures.'),
];

class VideoInputDiagram extends StatefulWidget {
  const VideoInputDiagram({super.key});

  @override
  State<VideoInputDiagram> createState() => _VideoInputDiagramState();
}

class _VideoInputDiagramState extends State<VideoInputDiagram> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 3200))..value = 1;
  int _pick = 1;

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final input = _inputs[_pick];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Wrap(spacing: Fx.s8, runSpacing: Fx.s8, children: [
        for (var i = 0; i < _inputs.length; i++)
          ChoiceChip(
            key: ValueKey('video-input-$i'),
            avatar: Icon(_inputs[i].icon, size: 16),
            label: Text(_inputs[i].label),
            selected: i == _pick,
            onSelected: (_) {
              setState(() => _pick = i);
              _c.forward(from: 0);
            },
          ),
      ]),
      const SizedBox(height: Fx.s16),
      AnimatedBuilder(
        animation: _c,
        builder: (context, _) => _road(context, input, _c.value),
      ),
      const SizedBox(height: Fx.s12),
      Text(input.why, key: const ValueKey('video-input-why'), style: Fx.body(context).copyWith(fontWeight: FontWeight.w600)),
      const SizedBox(height: Fx.s8),
      TextButton.icon(onPressed: () => _c.forward(from: 0), icon: const Icon(Icons.play_arrow, size: 18), label: const Text('Play')),
    ]);
  }

  /// The boxes of the chosen road, lit one after the other as `t` goes from 0 to 1.
  Widget _road(BuildContext context, _Input input, double t) {
    final steps = switch (input.road) {
      'convert' => const [
          ('Your video', Icons.insert_drive_file_outlined),
          ('Check: can OpenCV read it well?', Icons.search),
          ('No: ffmpeg converts it once', Icons.autorenew),
          ('Plain .mp4, kept in a folder', Icons.inventory_2_outlined),
          ('Live Monitor plays it', Icons.play_circle_outline),
        ],
      'pipe' => const [
          ('Camera stream', Icons.settings_input_antenna),
          ('OpenCV tries: no picture, twice', Icons.block),
          ('ffmpeg reads the stream', Icons.swap_horiz),
          ('Plain pictures down a pipe', Icons.photo_library_outlined),
          ('Live Monitor plays it', Icons.play_circle_outline),
        ],
      _ => const [
          ('Your video or camera', Icons.insert_drive_file_outlined),
          ('Check: can OpenCV read it well?', Icons.search),
          ('Yes: nothing to do', Icons.check_circle_outline),
          ('Live Monitor plays it', Icons.play_circle_outline),
        ],
    };
    final lit = (t * steps.length).floor();
    final accent = input.road == 'plain' ? Fx.success : Fx.accent;
    return Wrap(crossAxisAlignment: WrapCrossAlignment.center, runSpacing: Fx.s8, children: [
      for (var i = 0; i < steps.length; i++) ...[
        AnimatedContainer(
          duration: const Duration(milliseconds: 250),
          padding: const EdgeInsets.symmetric(horizontal: Fx.s12, vertical: Fx.s8),
          decoration: BoxDecoration(
            color: i <= lit ? accent.withValues(alpha: 0.14) : Colors.transparent,
            borderRadius: BorderRadius.circular(Fx.radius),
            border: Border.all(color: i <= lit ? accent : Fx.border(context), width: i == lit ? 2 : 1),
          ),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            Icon(steps[i].$2, size: 18, color: i <= lit ? accent : Fx.muted(context)),
            const SizedBox(width: 6),
            Text(steps[i].$1, style: Fx.caption(context).copyWith(color: i <= lit ? null : Fx.muted(context))),
          ]),
        ),
        if (i < steps.length - 1)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 6),
            child: Icon(Icons.arrow_forward, size: 16, color: i < lit ? accent : Fx.muted(context)),
          ),
      ],
    ]);
  }
}
