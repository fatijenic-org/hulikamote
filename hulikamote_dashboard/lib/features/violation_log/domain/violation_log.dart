/// The violation log: one entry per violation, read from `docs/VIOLATION_LOG.md` (the file the team edits by hand).
///
/// File format (everything is optional except the numbered line):
///
///     > 🟦 Okay                      a legend line: the mark, then what it means
///     Road and traffic rules         a group heading: a line right before a numbered line
///     1. Counterflow 🟦              number, name, mark
///     scope: in                      in or out of the thesis scope (no line = not decided)
///     status: ...
///     videos: ...
///     todo:                          then one "- " line per item
///     - first thing
///     ---------------                ends the entry (the next numbered line also does)
library;

/// Whether a violation is part of the thesis scope.
enum LogScope {
  inScope('in', 'In scope'),
  outScope('out', 'Out of scope'),
  undecided('', 'Scope not set');

  const LogScope(this.code, this.label);

  /// What is written after `scope:` in the file ('' = no line).
  final String code;
  final String label;

  /// "in", "in scope", "out", "out of scope" ...: anything else is not decided.
  static LogScope parse(String raw) {
    final t = raw.toLowerCase();
    if (t.contains('out')) return LogScope.outScope;
    if (RegExp(r'\bin\b').hasMatch(t)) return LogScope.inScope;
    return LogScope.undecided;
  }
}

/// How far a violation is, from its mark: green check = working, blue = can be improved.
enum LogLevel { working, improve, fix, work, unknown, unmarked }

class LogMark {
  const LogMark(this.symbol, this.level);

  /// The mark as written in the file ('' when the entry has none).
  final String symbol;
  final LogLevel level;

  static const _levels = <String, LogLevel>{
    '✅': LogLevel.working,
    '🟦': LogLevel.improve,
    '⚠': LogLevel.fix,
    '❗': LogLevel.work,
    '❌': LogLevel.unknown,
  };

  /// Variation selectors are not part of the mark ("⚠️" and "⚠" are the same).
  static String clean(String raw) => raw.replaceAll('️', '').trim();

  factory LogMark.of(String raw) {
    final symbol = clean(raw);
    return LogMark(symbol, symbol.isEmpty ? LogLevel.unmarked : (_levels[symbol] ?? LogLevel.unmarked));
  }
}

class LogEntry {
  const LogEntry({
    required this.number,
    required this.name,
    required this.mark,
    required this.group,
    required this.status,
    required this.videos,
    required this.todo,
    this.scope = LogScope.undecided,
  });

  final int number;
  final String name;
  final LogMark mark;
  final String group;
  final String status;
  final String videos;
  final List<String> todo;
  final LogScope scope;

  LogLevel get level => mark.level;
}

class ViolationLog {
  const ViolationLog({required this.entries, required this.legend, required this.groups});

  final List<LogEntry> entries;

  /// The legend lines of the file: mark -> what it means.
  final Map<String, String> legend;

  /// Group names in file order.
  final List<String> groups;

  static final _item = RegExp(r'^(\d+)\.\s+(.+)$');
  static final _divider = RegExp(r'^-{3,}$');
  static final _field = RegExp(r'^(status|videos?|todo|scope)\s*:\s*(.*)$', caseSensitive: false);
  // A mark is one or more emoji / symbols (with their variation selectors).
  static const _symbol = r'[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}][\u{FE0F}\u{200D}]?';
  // A name, then the mark at the end of the line.
  static final _nameAndMark = RegExp('^(.*?)\\s*((?:$_symbol\\s*)+)\$', unicode: true);
  // A legend line: the mark first, then what it means.
  static final _legendLine = RegExp('^((?:$_symbol)+)\\s*(.*)\$', unicode: true);

  static ViolationLog parse(String text) {
    final lines = text.replaceAll('\r\n', '\n').split('\n');
    final entries = <LogEntry>[];
    final legend = <String, String>{};
    final groups = <String>[];
    var group = '';

    // The entry being read.
    int? number;
    var name = '', mark = '', status = '', videos = '';
    var scope = LogScope.undecided;
    var todo = <String>[];
    var inTodo = false;

    void finish() {
      final n = number;
      if (n != null) {
        entries.add(LogEntry(
          number: n,
          name: name,
          mark: LogMark.of(mark),
          group: group,
          status: status,
          videos: videos,
          todo: todo,
          scope: scope,
        ));
      }
      number = null;
      name = mark = status = videos = '';
      scope = LogScope.undecided;
      todo = <String>[];
      inTodo = false;
    }

    String? nextNonEmpty(int from) {
      for (var j = from; j < lines.length; j++) {
        final t = lines[j].trim();
        if (t.isNotEmpty) return t;
      }
      return null;
    }

    for (var i = 0; i < lines.length; i++) {
      final line = lines[i].trim();
      if (line.isEmpty) continue;

      if (line.startsWith('>')) {                                 // a legend line
        final lead = _legendLine.firstMatch(line.substring(1).trim());   // "mark text": the mark comes first here
        if (lead != null) legend[LogMark.clean(lead.group(1)!)] = lead.group(2)!.trim();
        continue;
      }
      if (_divider.hasMatch(line)) {
        finish();
        continue;
      }
      final item = _item.firstMatch(line);
      if (item != null) {
        finish();
        number = int.parse(item.group(1)!);
        final rest = item.group(2)!.replaceAll('**', '').trim();
        final nm = _nameAndMark.firstMatch(rest);
        if (nm != null) {
          name = nm.group(1)!.trim();
          mark = nm.group(2)!;
        } else {
          name = rest;
        }
        continue;
      }
      if (number == null) {
        // Outside an entry: a heading is a line that comes right before a numbered line.
        final next = nextNonEmpty(i + 1);
        if (next != null && _item.hasMatch(next) && !line.startsWith('(')) {
          group = line.replaceAll('*', '').trim();
          if (!groups.contains(group)) groups.add(group);
        }
        continue;
      }
      final field = _field.firstMatch(line);
      if (field != null) {
        final key = field.group(1)!.toLowerCase();
        final value = field.group(2)!.trim();
        inTodo = key == 'todo';
        if (key == 'status') status = value;
        if (key.startsWith('video')) videos = value;
        if (key == 'scope') scope = LogScope.parse(value);
        if (inTodo && value.isNotEmpty) todo.add(value);
        continue;
      }
      if (line.startsWith('- ') || line.startsWith('* ')) {
        if (inTodo) todo.add(line.substring(2).trim());
        continue;
      }
      // A line that belongs to the field above it.
      if (inTodo && todo.isNotEmpty) {
        todo[todo.length - 1] = '${todo.last} $line';
      } else if (status.isNotEmpty && videos.isEmpty) {
        status = '$status $line';
      }
    }
    finish();

    // A heading that came last in the file with no group before the first entry: those entries have no group.
    return ViolationLog(entries: entries, legend: legend, groups: groups);
  }

  /// How many entries have each scope.
  Map<LogScope, int> get scopeCounts {
    final out = {for (final s in LogScope.values) s: 0};
    for (final e in entries) {
      out[e.scope] = out[e.scope]! + 1;
    }
    return out;
  }

  /// How many entries have each level.
  Map<LogLevel, int> get counts {
    final out = {for (final l in LogLevel.values) l: 0};
    for (final e in entries) {
      out[e.level] = out[e.level]! + 1;
    }
    return out;
  }
}
