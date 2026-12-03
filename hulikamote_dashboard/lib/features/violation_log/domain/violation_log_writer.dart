/// Writing a change of one violation back into `docs/VIOLATION_LOG.md`.
///
/// Only the lines of that one entry are replaced; the rest of the file (other entries, headings, legend, notes, blank lines, the file's
/// line endings) stays exactly as it was. See [ViolationLog] for the format.
library;

import 'violation_log.dart';

/// What the operator can change on an entry.
class LogEdit {
  const LogEdit({required this.mark, required this.status, required this.videos, required this.todo, this.scope = LogScope.undecided});

  /// The mark ('' = none), as in the legend.
  final String mark;
  final String status;
  final String videos;
  final List<String> todo;
  final LogScope scope;
}

final _item = RegExp(r'^\s*(\d+)\.\s+(.+)$');
final _divider = RegExp(r'^\s*-{3,}\s*$');

/// The mark as it is written in the file: "⚠" needs its emoji selector to look like the others.
String markForFile(String mark) {
  final symbol = mark.replaceAll('️', '').trim();
  if (symbol.isEmpty) return '';
  final single = symbol.runes.length == 1 ? symbol.runes.first : 0;
  return single >= 0x2600 && single < 0x2700 && single != 0x2757 ? '$symbol️' : symbol;
}

/// [text] with entry [number] rewritten, or null when the file has no such entry (it was renumbered or removed meanwhile).
String? applyLogEdit(String text, int number, String name, LogEdit edit) {
  final eol = text.contains('\r\n') ? '\r\n' : '\n';
  final lines = text.replaceAll('\r\n', '\n').split('\n');

  int? start;
  for (var i = 0; i < lines.length; i++) {
    final m = _item.firstMatch(lines[i]);
    if (m != null && int.parse(m.group(1)!) == number) {
      start = i;
      break;
    }
  }
  if (start == null) return null;

  String? nextNonEmpty(int from) {
    for (var j = from; j < lines.length; j++) {
      if (lines[j].trim().isNotEmpty) return lines[j];
    }
    return null;
  }

  // The entry runs to its divider or the next numbered line. A group heading right before the next entry is not part of it.
  var end = start + 1;
  while (end < lines.length) {
    final line = lines[end];
    if (_divider.hasMatch(line) || _item.hasMatch(line)) break;
    if (line.trim().isNotEmpty) {
      final next = nextNonEmpty(end + 1);
      final isField = RegExp(r'^\s*(status|videos?|todo|scope)\s*:', caseSensitive: false).hasMatch(line) || line.trimLeft().startsWith('- ');
      if (!isField && next != null && _item.hasMatch(next)) break;
    }
    end++;
  }
  var bodyEnd = end;
  while (bodyEnd > start + 1 && lines[bodyEnd - 1].trim().isEmpty) {
    bodyEnd--;
  }
  final trailing = lines.sublist(bodyEnd, end);

  String one(String s) => s.replaceAll(RegExp(r'\s*\n\s*'), ' ').trim();
  final mark = markForFile(edit.mark);
  final block = <String>[
    '$number. $name${mark.isEmpty ? '' : ' $mark'}',
    if (edit.scope != LogScope.undecided) 'scope: ${edit.scope.code}',
    if (one(edit.status).isNotEmpty) 'status: ${one(edit.status)}',
    if (one(edit.videos).isNotEmpty) 'videos: ${one(edit.videos)}',
    if (edit.todo.any((t) => one(t).isNotEmpty)) ...[
      'todo:',
      for (final t in edit.todo)
        if (one(t).isNotEmpty) '- ${one(t)}',
    ],
  ];
  return [...lines.sublist(0, start), ...block, ...trailing, ...lines.sublist(end)].join(eol);
}
