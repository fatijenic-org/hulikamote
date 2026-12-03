import 'dart:io';

import 'package:flutter/material.dart';

import '../../../../core/utils/external_apps.dart';
import '../../../blueprint/presentation/widgets/code_highlight.dart';
import '../../domain/violation_log_links.dart';

/// A block of the real source code, with line numbers, as it is in the file now. It starts at the judging method (or the class) and
/// stops where that block ends, or after [maxLines]. One tap opens the file in VS Code at the first line.
class CodeSnippet extends StatelessWidget {
  const CodeSnippet({super.key, required this.source, this.root, this.maxLines = 26});

  final SourceRef source;
  final Directory? root;
  final int maxLines;

  /// The lines of the block: (first line number, lines, whether it was cut short). Null when the file cannot be read.
  static ({int first, List<String> lines, bool cut})? read(SourceRef source, Directory? root, int maxLines) {
    final start = source.showFrom;
    final base = root ?? ExternalApps.repoRoot();
    if (start == null || base == null) return null;
    final file = File('${base.path}${Platform.pathSeparator}${source.path.replaceAll('/', Platform.pathSeparator)}');
    if (!file.existsSync()) return null;
    final all = file.readAsStringSync().replaceAll('\r\n', '\n').split('\n');
    if (start < 1 || start > all.length) return null;
    int indent(String s) => s.length - s.trimLeft().length;
    final first = all[start - 1];
    final baseIndent = indent(first);
    var end = start;                                            // exclusive, in 1-based lines: the first line is already in
    while (end < all.length && end - start + 1 < maxLines) {
      final line = all[end];
      if (line.trim().isNotEmpty && indent(line) <= baseIndent && !line.trimLeft().startsWith(')')) break;
      end++;
    }
    final cut = end < all.length && (all[end].trim().isEmpty || indent(all[end]) > baseIndent);
    var lines = all.sublist(start - 1, end);
    while (lines.length > 1 && lines.last.trim().isEmpty) {
      lines = lines.sublist(0, lines.length - 1);
    }
    return (first: start, lines: lines, cut: cut);
  }

  @override
  Widget build(BuildContext context) {
    final block = read(source, root, maxLines);
    if (block == null) return const SizedBox.shrink();
    const base = TextStyle(fontFamily: 'Consolas', fontSize: 12.5, height: 1.45, color: CodeColors.name);
    final spans = highlight(block.lines, dart: false, base: base);
    final gutter = '${block.first + block.lines.length - 1}'.length;
    return Container(
      key: ValueKey('code-${source.path}:${block.first}'),
      decoration: BoxDecoration(color: const Color(0xFF0D1117), borderRadius: BorderRadius.circular(8), border: Border.all(color: const Color(0xFF263041))),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        InkWell(
          borderRadius: const BorderRadius.vertical(top: Radius.circular(8)),
          onTap: () async {
            final error = await ExternalApps.openInVsCode(source.path, line: block.first);
            if (error != null && context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error)));
          },
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 8),
            child: Row(children: [
              Expanded(
                child: Text('${source.path.replaceFirst('hulikamote_backend/', '')}:${block.first}',
                    style: const TextStyle(fontFamily: 'Consolas', fontSize: 12, color: Color(0xFF8B98A9))),
              ),
              const Icon(Icons.open_in_new_rounded, size: 14, color: Color(0xFF7AA2F7)),
              const SizedBox(width: 4),
              const Text('Open in VS Code', style: TextStyle(fontSize: 12, color: Color(0xFF7AA2F7))),
            ]),
          ),
        ),
        const Divider(height: 1, color: Color(0xFF263041)),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          padding: const EdgeInsets.fromLTRB(12, 10, 16, 10),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            for (var i = 0; i < block.lines.length; i++)
              Row(mainAxisSize: MainAxisSize.min, children: [
                SizedBox(
                  width: gutter * 8.0 + 14,
                  child: Text('${block.first + i}', style: base.copyWith(color: const Color(0xFF4B5667)), textAlign: TextAlign.right),
                ),
                const SizedBox(width: 14),
                Text.rich(TextSpan(children: spans[i].isEmpty ? [const TextSpan(text: ' ')] : spans[i])),
              ]),
            if (block.cut)
              Padding(
                padding: EdgeInsets.only(left: gutter * 8.0 + 28, top: 2),
                child: Text('… more in the file', style: base.copyWith(color: const Color(0xFF4B5667))),
              ),
          ]),
        ),
      ]),
    );
  }
}
