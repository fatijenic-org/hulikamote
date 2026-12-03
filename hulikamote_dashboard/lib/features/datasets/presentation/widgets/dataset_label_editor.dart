import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:hulikamote_dashboard/core/theme/light_mode.dart';
import 'package:hulikamote_dashboard/features/datasets/data/dataset_viewer_api.dart';

/// Full-screen label editor for one dataset: look at a picture and fix its boxes in the same place, then go to the next.
///
/// Layout (focus first): the picture fills the screen; a thin class palette + box list on the right; a strip of the pictures
/// at the bottom. Nothing to save: every change is written at once (one undo step each, Ctrl+Z).
///
/// Mouse: drag on empty picture = new box (active class) · click a box = select · drag a box = move · drag a corner = resize.
/// Keys:  1-9 class (of the selected box, else the class for new boxes) · Del delete box · ←/→ or A/D picture · H hide boxes ·
///        F flag · Ctrl+Z undo · Esc deselect / close.
/// Opened from the Gallery with the pictures it shows; returns true when something changed.
class DatasetLabelEditor extends StatefulWidget {
  final DatasetViewerApi api;
  final String dataset;
  final List<String> classNames;
  final List<Map<String, dynamic>> items; // gallery rows: {'s': split, 'n': name, ...}
  final int start;
  final bool readOnly; // the dataset is training: look only

  const DatasetLabelEditor({
    super.key,
    required this.api,
    required this.dataset,
    required this.classNames,
    required this.items,
    required this.start,
    this.readOnly = false,
  });

  @override
  State<DatasetLabelEditor> createState() => _DatasetLabelEditorState();
}

class _Box {
  int cls;
  double cx, cy, w, h;
  final int src; // index of this box in the label file (-1 = new); the backend keeps that box's pose points
  _Box(this.cls, this.cx, this.cy, this.w, this.h, [this.src = -1]);
  double get x1 => cx - w / 2;
  double get y1 => cy - h / 2;
  double get x2 => cx + w / 2;
  double get y2 => cy + h / 2;
  void setCorners(double ax, double ay, double bx, double by) {
    final l = math.max(0.0, math.min(ax, bx)), r = math.min(1.0, math.max(ax, bx));
    final t = math.max(0.0, math.min(ay, by)), b = math.min(1.0, math.max(ay, by));
    cx = (l + r) / 2;
    cy = (t + b) / 2;
    w = r - l;
    h = b - t;
  }

  List<num> get row => [cls, cx, cy, w, h, src];
}

enum _Save { idle, saving, saved, failed }

enum _Drag { none, draw, move, corner }

const _palette = [
  Color(0xFF4F8EF7), Color(0xFFF2994A), Color(0xFF27AE60), Color(0xFFEB5757), Color(0xFF9B51E0),
  Color(0xFF56CCF2), Color(0xFFF2C94C), Color(0xFFBB6BD9), Color(0xFF6FCF97), Color(0xFFE07A5F),
];

Color _colorOf(int cls) => _palette[cls % _palette.length];

class _DatasetLabelEditorState extends State<DatasetLabelEditor> {
  final _focus = FocusNode();
  final _strip = ScrollController();
  late int _index = widget.start.clamp(0, math.max(0, widget.items.length - 1));
  Map<String, dynamic>? _data;
  List<_Box> _boxes = [];
  int? _selected;
  int _active = 0;
  bool _hide = false;
  bool _changed = false;
  bool _harvestOk = false; // asked once per visit
  late bool _readOnly = widget.readOnly;
  _Save _save = _Save.idle;
  String? _error;
  Future<void>? _saving;

  // dragging
  _Drag _drag = _Drag.none;
  Offset _dragStart = Offset.zero; // normalised
  _Box? _dragOrig;
  int _corner = 0; // 0 tl, 1 tr, 2 br, 3 bl
  Rect _picture = Rect.zero; // where the picture is drawn, in widget pixels

  static const _thumbW = 96.0;

  Map<String, dynamic> get _item => widget.items[_index];
  String get _split => '${_item['s']}';
  String get _name => '${_item['n']}';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _focus.dispose();
    _strip.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _data = null;
      _error = null;
      _selected = null;
    });
    try {
      final data = await widget.api.item(widget.dataset, _split, _name);
      if (!mounted) return;
      setState(() {
        _data = data;
        _boxes = [
          for (final (i, b) in (data['boxes'] as List? ?? const []).indexed)
            () {
              final m = b as Map;
              final xywh = (m['box'] as List).map((v) => (v as num).toDouble()).toList();
              return _Box((m['cls'] as num).toInt(), xywh[0], xywh[1], xywh[2], xywh[3], i);
            }(),
        ];
        _save = _Save.idle;
      });
      _scrollStrip();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  void _scrollStrip() {
    if (!_strip.hasClients) return;
    final target = (_index * (_thumbW + 6)) - (_strip.position.viewportDimension / 2) + _thumbW / 2;
    _strip.animateTo(target.clamp(0.0, _strip.position.maxScrollExtent),
        duration: const Duration(milliseconds: 200), curve: Curves.easeOut);
  }

  Future<void> _go(int to) async {
    if (to < 0 || to >= widget.items.length || to == _index) return;
    await _saving;
    setState(() => _index = to);
    await _load();
  }

  // ── saving: every change writes the whole box list (one undo step) ──
  void _commit() {
    if (_readOnly) return;
    _saving = _write();
  }

  Future<void> _write() async {
    setState(() => _save = _Save.saving);
    try {
      await widget.api.setBoxes(widget.dataset, _split, _name, [for (final b in _boxes) b.row],
          confirmHarvest: _harvestOk);
      _changed = true;
      if (mounted) setState(() => _save = _Save.saved);
    } on DatasetViewerApiException catch (e) {
      if (e.needsConfirm == 'harvest' && mounted) {
        final ok = await _ask('This is one of your reviewed pictures. Edit your reviewed pictures anyway?\n'
            '(Asked once while this editor is open.)');
        if (ok) {
          _harvestOk = true;
          return _write();
        }
        await _load(); // put the boxes back as they are on disk
        return;
      }
      if (!mounted) return;
      setState(() {
        _save = _Save.failed;
        if ('$e'.toLowerCase().contains('training')) _readOnly = true;
      });
      _snack('$e');
    } catch (e) {
      if (!mounted) return;
      setState(() => _save = _Save.failed);
      _snack('$e');
    }
  }

  Future<void> _undo() async {
    await _saving;
    try {
      await widget.api.undo(widget.dataset);
      _changed = true;
      await _load();
    } catch (e) {
      _snack('$e');
    }
  }

  Future<void> _toggleFlag() async {
    try {
      await widget.api.setFlag(widget.dataset, [
        {'split': _split, 'name': _name},
      ], !(_data?['flag'] == true));
      _changed = true;
      await _load();
    } catch (e) {
      _snack('$e');
    }
  }

  void _setClass(int c) {
    if (c >= widget.classNames.length) return;
    final s = _selected;
    if (s != null && !_readOnly) {
      setState(() => _boxes[s].cls = c);
      _commit();
    }
    setState(() => _active = c);
  }

  void _deleteSelected() {
    final s = _selected;
    if (s == null || _readOnly) return;
    setState(() {
      _boxes.removeAt(s);
      _selected = null;
    });
    _commit();
  }

  void _close() => Navigator.of(context).pop(_changed);

  // ── keyboard ──
  KeyEventResult _onKey(FocusNode node, KeyEvent e) {
    if (e is! KeyDownEvent && e is! KeyRepeatEvent) return KeyEventResult.ignored;
    final k = e.logicalKey;
    final ctrl = HardwareKeyboard.instance.isControlPressed;
    if (ctrl && k == LogicalKeyboardKey.keyZ) {
      _undo();
    } else if (k == LogicalKeyboardKey.arrowRight || k == LogicalKeyboardKey.keyD) {
      _go(_index + 1);
    } else if (k == LogicalKeyboardKey.arrowLeft || k == LogicalKeyboardKey.keyA) {
      _go(_index - 1);
    } else if (k == LogicalKeyboardKey.delete || k == LogicalKeyboardKey.backspace) {
      _deleteSelected();
    } else if (k == LogicalKeyboardKey.keyH) {
      setState(() => _hide = !_hide);
    } else if (k == LogicalKeyboardKey.keyF) {
      _toggleFlag();
    } else if (k == LogicalKeyboardKey.escape) {
      if (_selected != null) {
        setState(() => _selected = null);
      } else {
        _close();
      }
    } else {
      final digit = k.keyLabel.length == 1 ? int.tryParse(k.keyLabel) : null;
      if (digit == null || digit == 0) return KeyEventResult.ignored;
      _setClass(digit - 1);
    }
    return KeyEventResult.handled;
  }

  // ── mouse on the picture ──
  Offset _norm(Offset local) => Offset(
        ((local.dx - _picture.left) / _picture.width).clamp(0.0, 1.0),
        ((local.dy - _picture.top) / _picture.height).clamp(0.0, 1.0),
      );

  Offset _px(double x, double y) => Offset(_picture.left + x * _picture.width, _picture.top + y * _picture.height);

  int? _boxAt(Offset local) {
    final p = _norm(local);
    int? best;
    double area = double.infinity;
    for (var i = 0; i < _boxes.length; i++) {
      final b = _boxes[i];
      if (p.dx >= b.x1 && p.dx <= b.x2 && p.dy >= b.y1 && p.dy <= b.y2) {
        final a = b.w * b.h; // the smallest box under the mouse wins (a rider inside a bus)
        if (i == _selected) return i;
        if (a < area) {
          area = a;
          best = i;
        }
      }
    }
    return best;
  }

  int? _cornerAt(Offset local) {
    final s = _selected;
    if (s == null) return null;
    final b = _boxes[s];
    final corners = [_px(b.x1, b.y1), _px(b.x2, b.y1), _px(b.x2, b.y2), _px(b.x1, b.y2)];
    for (var i = 0; i < 4; i++) {
      if ((corners[i] - local).distance <= 11) return i;
    }
    return null;
  }

  void _panStart(DragStartDetails d) {
    _focus.requestFocus();
    if (_readOnly || _hide) return;
    final local = d.localPosition;
    final corner = _cornerAt(local);
    final hit = corner == null ? _boxAt(local) : _selected;
    _dragStart = _norm(local);
    if (corner != null) {
      _drag = _Drag.corner;
      _corner = corner;
      _dragOrig = _copy(_boxes[_selected!]);
    } else if (hit != null) {
      _drag = _Drag.move;
      setState(() => _selected = hit);
      _dragOrig = _copy(_boxes[hit]);
    } else {
      _drag = _Drag.draw;
      setState(() {
        _boxes.add(_Box(_active, _dragStart.dx, _dragStart.dy, 0, 0));
        _selected = _boxes.length - 1;
      });
    }
  }

  _Box _copy(_Box b) => _Box(b.cls, b.cx, b.cy, b.w, b.h, b.src);

  void _panUpdate(DragUpdateDetails d) {
    final s = _selected;
    if (_drag == _Drag.none || s == null) return;
    final p = _norm(d.localPosition);
    final b = _boxes[s];
    setState(() {
      switch (_drag) {
        case _Drag.draw:
          b.setCorners(_dragStart.dx, _dragStart.dy, p.dx, p.dy);
        case _Drag.move:
          final o = _dragOrig!;
          b.cx = (o.cx + p.dx - _dragStart.dx).clamp(o.w / 2, 1 - o.w / 2);
          b.cy = (o.cy + p.dy - _dragStart.dy).clamp(o.h / 2, 1 - o.h / 2);
        case _Drag.corner:
          final o = _dragOrig!;
          final fixed = [Offset(o.x2, o.y2), Offset(o.x1, o.y2), Offset(o.x1, o.y1), Offset(o.x2, o.y1)][_corner];
          b.setCorners(fixed.dx, fixed.dy, p.dx, p.dy);
        case _Drag.none:
          break;
      }
    });
  }

  void _panEnd(DragEndDetails _) {
    final s = _selected;
    final was = _drag;
    _drag = _Drag.none;
    if (s == null || was == _Drag.none) return;
    final b = _boxes[s];
    if (b.w * _picture.width < 4 || b.h * _picture.height < 4) {
      // too small to be a real box: a click, not a drag
      if (was == _Drag.draw) {
        setState(() {
          _boxes.removeAt(s);
          _selected = null;
        });
      }
      return;
    }
    final o = _dragOrig;
    if (was != _Drag.draw && o != null && o.cx == b.cx && o.cy == b.cy && o.w == b.w && o.h == b.h) return;
    _commit();
  }

  void _tapUp(TapUpDetails d) {
    _focus.requestFocus();
    if (_hide) return;
    setState(() => _selected = _boxAt(d.localPosition));
  }

  // ── helpers ──
  Future<bool> _ask(String message) async =>
      await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          content: Text(message),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('No')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Yes')),
          ],
        ),
      ) ==
      true;

  void _snack(String m) {
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(m)));
  }

  // ── layout ──
  @override
  Widget build(BuildContext context) {
    return Focus(
      focusNode: _focus,
      autofocus: true,
      onKeyEvent: _onKey,
      child: Scaffold(
        backgroundColor: const Color(0xFF111316),
        body: Column(children: [
          _topBar(),
          if (_readOnly)
            Container(
              width: double.infinity,
              color: const Color(0xFF5A4A1E),
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: const Text('Look only: this dataset is training. Edits are off until it finishes.',
                  textAlign: TextAlign.center, style: TextStyle(color: Colors.white, fontSize: 12)),
            ),
          Expanded(
            child: Row(children: [
              Expanded(child: _canvas()),
              _sidePanel(),
            ]),
          ),
          _filmstrip(),
        ]),
      ),
    );
  }

  Widget _topBar() {
    final flagged = _data?['flag'] == true;
    final status = switch (_save) {
      _Save.saving => ('Saving…', Colors.white70),
      _Save.saved => ('Saved', const Color(0xFF6FCF97)),
      _Save.failed => ('Not saved', const Color(0xFFEB5757)),
      _Save.idle => ('', Colors.white70),
    };
    return Container(
      height: 48,
      color: const Color(0xFF1A1D21),
      padding: const EdgeInsets.symmetric(horizontal: 8),
      child: Row(children: [
        IconButton(
            tooltip: 'Back to the gallery (Esc)',
            onPressed: _close,
            icon: const Icon(Icons.arrow_back, color: Colors.white)),
        const SizedBox(width: 4),
        Expanded(
          child: Text('$_name  ·  $_split',
              overflow: TextOverflow.ellipsis, style: const TextStyle(color: Colors.white, fontSize: 13)),
        ),
        Text(status.$1, style: TextStyle(color: status.$2, fontSize: 12)),
        const SizedBox(width: 14),
        IconButton(
            tooltip: 'Previous (←)',
            onPressed: _index > 0 ? () => _go(_index - 1) : null,
            icon: const Icon(Icons.chevron_left, color: Colors.white)),
        Text('${_index + 1} / ${widget.items.length}', style: const TextStyle(color: Colors.white70, fontSize: 12)),
        IconButton(
            tooltip: 'Next (→)',
            onPressed: _index < widget.items.length - 1 ? () => _go(_index + 1) : null,
            icon: const Icon(Icons.chevron_right, color: Colors.white)),
        IconButton(
            tooltip: _hide ? 'Show boxes (H)' : 'Hide boxes (H)',
            onPressed: () => setState(() => _hide = !_hide),
            icon: Icon(_hide ? Icons.visibility_off : Icons.visibility, color: Colors.white70)),
        IconButton(
            tooltip: flagged ? 'Remove flag (F)' : 'Flag for later (F)',
            onPressed: _toggleFlag,
            icon: Icon(flagged ? Icons.flag : Icons.outlined_flag,
                color: flagged ? const Color(0xFFF2C94C) : Colors.white70)),
        IconButton(
            tooltip: 'Undo (Ctrl+Z)',
            onPressed: _readOnly ? null : _undo,
            icon: const Icon(Icons.undo, color: Colors.white70)),
      ]),
    );
  }

  Widget _canvas() {
    final data = _data;
    if (data == null) {
      return Center(
          child: _error == null
              ? const CircularProgressIndicator()
              : Text(_error!, style: const TextStyle(color: Colors.white70)));
    }
    final size = data['size'] as List?;
    final ratio = size != null && size.length > 1 && (size[1] as num) > 0
        ? (size[0] as num).toDouble() / (size[1] as num).toDouble()
        : 1.5;
    return LayoutBuilder(builder: (context, c) {
      const pad = 16.0;
      final maxW = c.maxWidth - pad * 2, maxH = c.maxHeight - pad * 2;
      var w = maxW, h = maxW / ratio;
      if (h > maxH) {
        h = maxH;
        w = maxH * ratio;
      }
      _picture = Rect.fromLTWH((c.maxWidth - w) / 2, (c.maxHeight - h) / 2, w, h);
      return MouseRegion(
        cursor: _readOnly ? SystemMouseCursors.basic : SystemMouseCursors.precise,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onPanStart: _panStart,
          onPanUpdate: _panUpdate,
          onPanEnd: _panEnd,
          onTapUp: _tapUp,
          child: Stack(children: [
            Positioned.fromRect(
              rect: _picture,
              child: KeepColors(
                child: Image.network(
                  widget.api.imageUri(widget.dataset, _split, _name).toString(),
                  headers: widget.api.endpoint.headers,
                  fit: BoxFit.fill,
                  gaplessPlayback: true,
                ),
              ),
            ),
            if (!_hide)
              Positioned.fill(
                child: CustomPaint(
                  painter: _EditorPainter(_boxes, _selected, _picture, widget.classNames),
                ),
              ),
          ]),
        ),
      );
    });
  }

  Widget _sidePanel() {
    const label = TextStyle(color: Colors.white54, fontSize: 11, letterSpacing: 0.6);
    return Container(
      width: 250,
      color: const Color(0xFF1A1D21),
      padding: const EdgeInsets.fromLTRB(12, 12, 12, 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Text('CLASSES', style: label),
        const SizedBox(height: 6),
        for (var i = 0; i < widget.classNames.length; i++)
          _ClassRow(
            index: i,
            name: widget.classNames[i],
            active: i == (_selected != null ? _boxes[_selected!].cls : _active),
            count: _boxes.where((b) => b.cls == i).length,
            onTap: () {
              _setClass(i);
              _focus.requestFocus();
            },
          ),
        const SizedBox(height: 14),
        Text('BOXES (${_boxes.length})', style: label),
        const SizedBox(height: 6),
        Expanded(
          child: _boxes.isEmpty
              ? const Text('No box. Drag on the picture to draw one.',
                  style: TextStyle(color: Colors.white38, fontSize: 12))
              : ListView.builder(
                  itemCount: _boxes.length,
                  itemBuilder: (context, i) {
                    final b = _boxes[i];
                    final sel = i == _selected;
                    final name = b.cls < widget.classNames.length ? widget.classNames[b.cls] : 'class ${b.cls}';
                    return InkWell(
                      onTap: () {
                        setState(() => _selected = i);
                        _focus.requestFocus();
                      },
                      child: Container(
                        margin: const EdgeInsets.only(bottom: 2),
                        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
                        decoration: BoxDecoration(
                          color: sel ? Colors.white12 : Colors.transparent,
                          borderRadius: BorderRadius.circular(6),
                        ),
                        child: Row(children: [
                          Container(width: 10, height: 10, color: _colorOf(b.cls)),
                          const SizedBox(width: 8),
                          Expanded(
                              child: Text(name,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(color: Colors.white, fontSize: 12.5))),
                          if (sel && !_readOnly)
                            InkWell(
                              onTap: _deleteSelected,
                              child: const Icon(Icons.delete_outline, size: 16, color: Colors.white70),
                            ),
                        ]),
                      ),
                    );
                  },
                ),
        ),
        const Text(
          'Drag = new box · click = select · drag corner = resize\n'
          '1-9 class · Del delete · ←/→ next · H hide · F flag · Ctrl+Z undo',
          style: TextStyle(color: Colors.white38, fontSize: 10.5, height: 1.4),
        ),
      ]),
    );
  }

  Widget _filmstrip() {
    return Container(
      height: 76,
      color: const Color(0xFF16181B),
      child: ListView.builder(
        controller: _strip,
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 6),
        itemCount: widget.items.length,
        itemExtent: _thumbW + 6,
        itemBuilder: (context, i) {
          final it = widget.items[i];
          final current = i == _index;
          return GestureDetector(
            onTap: () => _go(i),
            child: Container(
              margin: const EdgeInsets.only(right: 6),
              decoration: BoxDecoration(
                border: Border.all(color: current ? const Color(0xFF4F8EF7) : Colors.transparent, width: 2),
                borderRadius: BorderRadius.circular(4),
              ),
              child: Opacity(
                opacity: current ? 1 : 0.6,
                child: KeepColors(
                  child: Image.network(
                    widget.api.imageUri(widget.dataset, '${it['s']}', '${it['n']}', thumbnail: true).toString(),
                    headers: widget.api.endpoint.headers,
                    fit: BoxFit.cover,
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
  }
}

class _ClassRow extends StatelessWidget {
  final int index;
  final String name;
  final bool active;
  final int count;
  final VoidCallback onTap;
  const _ClassRow({required this.index, required this.name, required this.active, required this.count, required this.onTap});

  @override
  Widget build(BuildContext context) => InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(6),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
          decoration: BoxDecoration(
            color: active ? _colorOf(index).withValues(alpha: 0.22) : Colors.transparent,
            borderRadius: BorderRadius.circular(6),
          ),
          child: Row(children: [
            SizedBox(
              width: 18,
              child: Text(index < 9 ? '${index + 1}' : '',
                  style: const TextStyle(color: Colors.white38, fontSize: 11)),
            ),
            Container(width: 10, height: 10, color: _colorOf(index)),
            const SizedBox(width: 8),
            Expanded(
                child: Text(name, overflow: TextOverflow.ellipsis, style: const TextStyle(color: Colors.white, fontSize: 12.5))),
            if (count > 0) Text('$count', style: const TextStyle(color: Colors.white54, fontSize: 11)),
          ]),
        ),
      );
}

class _EditorPainter extends CustomPainter {
  final List<_Box> boxes;
  final int? selected;
  final Rect picture;
  final List<String> names;
  _EditorPainter(this.boxes, this.selected, this.picture, this.names);

  @override
  void paint(Canvas canvas, Size size) {
    for (var i = 0; i < boxes.length; i++) {
      if (i == selected) continue;
      _paintBox(canvas, boxes[i], false);
    }
    if (selected != null && selected! < boxes.length) _paintBox(canvas, boxes[selected!], true);
  }

  void _paintBox(Canvas canvas, _Box b, bool sel) {
    final r = Rect.fromLTRB(picture.left + b.x1 * picture.width, picture.top + b.y1 * picture.height,
        picture.left + b.x2 * picture.width, picture.top + b.y2 * picture.height);
    final color = _colorOf(b.cls);
    if (sel) canvas.drawRect(r, Paint()..color = color.withValues(alpha: 0.15));
    canvas.drawRect(
        r,
        Paint()
          ..color = color
          ..style = PaintingStyle.stroke
          ..strokeWidth = sel ? 2.5 : 1.6);
    final name = b.cls < names.length ? names[b.cls] : '${b.cls}';
    final tp = TextPainter(
      text: TextSpan(text: ' $name ', style: const TextStyle(color: Colors.white, fontSize: 11)),
      textDirection: TextDirection.ltr,
    )..layout();
    final tag = Rect.fromLTWH(r.left, math.max(picture.top, r.top - tp.height), tp.width, tp.height);
    canvas.drawRect(tag, Paint()..color = color);
    tp.paint(canvas, tag.topLeft);
    if (sel) {
      for (final c in [r.topLeft, r.topRight, r.bottomRight, r.bottomLeft]) {
        canvas.drawRect(Rect.fromCenter(center: c, width: 9, height: 9), Paint()..color = Colors.white);
        canvas.drawRect(
            Rect.fromCenter(center: c, width: 9, height: 9),
            Paint()
              ..color = color
              ..style = PaintingStyle.stroke
              ..strokeWidth = 1.5);
      }
    }
  }

  @override
  bool shouldRepaint(_EditorPainter old) => true;
}
