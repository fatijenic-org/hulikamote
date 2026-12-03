import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';

import '../../forensic/presentation/widgets/fx.dart';

/// The little markup the wiki text uses: blank line = new paragraph, lines starting with "- " = a list, `**bold**`,
/// `` `code` `` and `[words](entry-id)` for a link to another entry.
class WikiText extends StatelessWidget {
  const WikiText(this.text, {super.key, required this.onLink, this.size = 16, this.height = 1.7});

  final String text;
  final ValueChanged<String> onLink;
  final double size;
  final double height;

  @override
  Widget build(BuildContext context) {
    final blocks = text.split(RegExp(r'\n\s*\n'));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final (i, block) in blocks.indexed)
          Padding(
            padding: EdgeInsets.only(top: i == 0 ? 0 : 14),
            child: _block(context, block.trim()),
          ),
      ],
    );
  }

  Widget _block(BuildContext context, String block) {
    final lines = block.split('\n');
    if (lines.every((l) => l.trimLeft().startsWith('- '))) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final l in lines)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Padding(
                  padding: EdgeInsets.only(top: size * 0.62, right: 12, left: 4),
                  child: Container(width: 5, height: 5, decoration: BoxDecoration(color: Fx.muted(context), shape: BoxShape.circle)),
                ),
                Expanded(child: _Inline(l.trimLeft().substring(2), onLink: onLink, size: size, height: height)),
              ]),
            ),
        ],
      );
    }
    return _Inline(lines.join(' '), onLink: onLink, size: size, height: height);
  }
}

class _Inline extends StatefulWidget {
  const _Inline(this.text, {required this.onLink, required this.size, required this.height});
  final String text;
  final ValueChanged<String> onLink;
  final double size;
  final double height;

  @override
  State<_Inline> createState() => _InlineState();
}

class _InlineState extends State<_Inline> {
  static final _token = RegExp(r'\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(([a-z0-9\-]+)\)');
  final List<TapGestureRecognizer> _taps = [];

  @override
  void dispose() {
    for (final t in _taps) {
      t.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    for (final t in _taps) {
      t.dispose();
    }
    _taps.clear();
    final base = TextStyle(fontSize: widget.size, height: widget.height, color: Theme.of(context).colorScheme.onSurface);
    final spans = <InlineSpan>[];
    var at = 0;
    for (final m in _token.allMatches(widget.text)) {
      if (m.start > at) spans.add(TextSpan(text: widget.text.substring(at, m.start)));
      if (m.group(1) != null) {
        spans.add(TextSpan(text: m.group(1), style: const TextStyle(fontWeight: FontWeight.w700)));
      } else if (m.group(2) != null) {
        spans.add(TextSpan(
          text: m.group(2),
          style: TextStyle(
            fontFamily: 'Consolas',
            fontFamilyFallback: const ['Cascadia Mono', 'Courier New', 'monospace'],
            fontSize: widget.size * 0.88,
            backgroundColor: Fx.raised(context),
          ),
        ));
      } else {
        final id = m.group(4)!;
        final tap = TapGestureRecognizer()..onTap = () => widget.onLink(id);
        _taps.add(tap);
        spans.add(TextSpan(
          text: m.group(3),
          recognizer: tap,
          style: const TextStyle(color: Fx.accent, decoration: TextDecoration.underline, decorationColor: Fx.accent),
        ));
      }
      at = m.end;
    }
    if (at < widget.text.length) spans.add(TextSpan(text: widget.text.substring(at)));
    return Text.rich(TextSpan(style: base, children: spans));
  }
}
