import 'dart:io';

import '../../../core/utils/external_apps.dart';
import '../../forensic/domain/violation_catalog.dart';
import '../../wiki/domain/detection_pipeline_content.dart';
import 'violation_log.dart';

/// One piece of source code that a violation depends on.
class SourceRef {
  const SourceRef({required this.path, this.line, this.focus, this.about = '', this.note = ''});

  /// Relative to the repository root, with forward slashes.
  final String path;

  /// The line to jump to (the class or function), when it was found.
  final int? line;

  /// The line of the method that does the judging (`evaluate`), when the class has one: the code worth showing.
  final int? focus;

  /// The first line of the file's own description (its docstring).
  final String about;

  /// The part of the file that matters here, e.g. "HelmetJob".
  final String note;

  String get label => line == null ? path : '$path:$line';

  /// Where a code block starts: the judging method if there is one, else the class or function.
  int? get showFrom => focus ?? line;
}

/// Everything the log page knows about a violation besides what the log file says: which recipe judges it (and so how it works in
/// plain words), and where its code is. Nothing here is typed by hand per violation; it is found in the dashboard's catalog and in the
/// backend's source files.
class LogLinks {
  const LogLinks({this.key, this.label, this.recipe, this.sources = const [], this.notes = ''});

  final String? key;
  final String? label;
  final DetectionRecipe? recipe;
  final List<SourceRef> sources;

  /// The opening notes of the violation's own file: the fallback explanation when no recipe was written for it.
  final String notes;

  static String _norm(String s) => s.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]'), '');

  /// Log names that are not simply the catalog key spelled out.
  static const _alias = <String, String>{
    'blockingtheintersection': 'blocking_intersection',
    'crossingasolidline': 'crossing_solid_line',
    'tricycleonthehighway': 'tricycle_on_highway',
    'overtakingontheright': 'overtaking_on_right',
    'distracteddrivingphone': 'distracted_driving',
    'sidewalkdriving': 'sidewalk_driving',
    'signallight': 'signal_light',
  };

  /// The catalog key a log name stands for, or null.
  static String? keyOf(String name) {
    final n = _norm(name);
    final aliased = _alias[n];
    if (aliased != null) return aliased;
    for (final v in ViolationCatalog.all) {
      if (_norm(v.key) == n || _norm(v.label) == n) return v.key;
    }
    return null;
  }

  /// The one-line meaning of a violation, from the dashboard's catalog.
  static String blurbOf(String key) => ViolationCatalog.of(key).blurb;

  /// The recipe that judges a violation: the one that lists its label, else the one whose source names its file.
  static DetectionRecipe? recipeFor(String label, [String? key]) {
    for (final r in kRecipes) {
      if (r.covers.contains(label)) return r;
    }
    if (key != null) {
      for (final r in kRecipes) {
        if (r.source.contains('violations/$key.py')) return r;
      }
    }
    return null;
  }

  static LogLinks of(LogEntry entry, Directory? root) {
    final key = keyOf(entry.name);
    if (key == null) return const LogLinks();
    final label = ViolationCatalog.of(key).label;
    final recipe = recipeFor(label, key);
    final base = root ?? ExternalApps.repoRoot();
    final sources = base == null ? const <SourceRef>[] : _sources(base, key, recipe);
    final own = base == null || sources.isEmpty ? null : File('${base.path}${Platform.pathSeparator}${sources.first.path.replaceAll('/', Platform.pathSeparator)}');
    return LogLinks(key: key, label: label, recipe: recipe, sources: sources, notes: own == null ? '' : _notes(_read(own)));
  }

  // ── finding the code ────────────────────────────────────────────────────

  static const _backend = 'hulikamote_backend';
  static final Map<String, SourceRef?> _ownFile = {};

  /// The violation's own file (its class has `key = "<key>"`), then the files its recipe names.
  static List<SourceRef> _sources(Directory root, String key, DetectionRecipe? recipe) {
    final out = <SourceRef>[];
    final seen = <String>{};
    void add(SourceRef? ref) {
      if (ref != null && seen.add(ref.path)) out.add(ref);
    }

    add(_ownFile.putIfAbsent('${root.path}|$key', () => _findClass(root, key)));
    if (recipe != null) {
      for (final token in recipe.source.split('+')) {
        add(_fromToken(root, token.trim()));
      }
    }
    return out;
  }

  /// "violations/no_helmet.py", "engine/specialist_jobs.py (HelmetJob)", "yolo_inference.py": the file, and the class or function in
  /// brackets when there is one.
  /// The files named in a step's "source" text ("violations/a.py + engine/b.py (name)"), found in the repository.
  static List<SourceRef> refsOf(String source, [Directory? root]) {
    final base = root ?? ExternalApps.repoRoot();
    if (base == null) return const [];
    return [
      for (final token in source.split('+'))
        ?_fromToken(base, token.trim()),
    ];
  }

  static SourceRef? _fromToken(Directory root, String token) {
    final m = RegExp(r'^([^\s(]+)\s*(?:\(([^)]*)\))?$').firstMatch(token);
    if (m == null) return null;
    final name = m.group(1)!;
    final note = (m.group(2) ?? '').trim();
    for (final prefix in const ['', 'engine/', 'engine/violations/']) {
      final rel = '$_backend/$prefix$name';
      final file = File('${root.path}${Platform.pathSeparator}${rel.replaceAll('/', Platform.pathSeparator)}');
      if (!file.existsSync()) continue;
      final text = _read(file);
      int? line;
      final symbol = RegExp(r'[A-Za-z_][A-Za-z0-9_]*').firstMatch(note)?.group(0);
      if (symbol != null) line = _lineOf(text, RegExp('^\\s*(?:async\\s+)?(?:def|class)\\s+$symbol\\b'));
      return SourceRef(path: rel, line: line, focus: line, about: _about(text), note: note);
    }
    return null;
  }

  static SourceRef? _findClass(Directory root, String key) {
    final dir = Directory([root.path, _backend, 'engine', 'violations'].join(Platform.pathSeparator));
    if (!dir.existsSync()) return null;
    final pattern = RegExp('^\\s*key\\s*=\\s*["\']$key["\']');
    final files = dir.listSync().whereType<File>().where((f) => f.path.endsWith('.py')).toList()..sort((a, b) => a.path.compareTo(b.path));
    for (final file in files) {
      final text = _read(file);
      final line = _lineOf(text, pattern);
      if (line == null) continue;
      // jump to the class line just above `key = ...`
      final lines = text.split('\n');
      var at = line;
      for (var i = line - 1; i >= 1; i--) {
        if (RegExp(r'^class\s').hasMatch(lines[i - 1])) {
          at = i;
          break;
        }
      }
      final name = file.uri.pathSegments.last;
      int? focus;
      for (var i = at; i < lines.length && i < at + 400; i++) {
        if (RegExp(r'^\s+def\s+(evaluate\w*|judge\w*)\(').hasMatch(lines[i])) {
          focus = i + 1;
          break;
        }
      }
      return SourceRef(path: '$_backend/engine/violations/$name', line: at, focus: focus, about: _about(text));
    }
    return null;
  }

  static String _read(File file) {
    try {
      return file.readAsStringSync();
    } catch (_) {
      return '';
    }
  }

  static int? _lineOf(String text, RegExp pattern) {
    final lines = text.split('\n');
    for (var i = 0; i < lines.length; i++) {
      if (pattern.hasMatch(lines[i])) return i + 1;
    }
    return null;
  }

  /// The first paragraph of the file's docstring, on one line.
  static String _notes(String text) {
    final m = RegExp('^\\s*(?:"""|\'\'\')([\\s\\S]*?)(?:"""|\'\'\')').firstMatch(text);
    if (m == null) return '';
    final paragraph = m.group(1)!.trim().split(RegExp(r'\n\s*\n')).first;
    return paragraph.split('\n').map((l) => l.trim()).join(' ');
  }

  /// The first sentence of the file's docstring ("pedestrian_lane - a vehicle stopped on a crosswalk").
  static String _about(String text) {
    final m = RegExp('^\\s*(?:"""|\'\'\')\\s*(.+)').firstMatch(text);
    if (m == null) return '';
    var line = m.group(1)!.trim();
    line = line.replaceAll(RegExp('("""|\'\'\')\\s*\$'), '').trim();
    final dash = line.indexOf(' - ');
    return dash > 0 && dash < 40 ? line.substring(dash + 3).trim() : line;
  }
}
