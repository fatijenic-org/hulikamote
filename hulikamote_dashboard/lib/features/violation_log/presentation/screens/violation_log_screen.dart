import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';

import '../../../../core/utils/external_apps.dart';
import '../../../wiki/domain/detection_pipeline_content.dart';
import '../../domain/violation_log.dart';
import '../../domain/violation_log_links.dart';
import '../../domain/violation_log_writer.dart';
import '../../../wiki/domain/detection_pipeline_rules.dart';
import '../../../wiki/presentation/widgets/detection_figures.dart';
import '../widgets/code_snippet.dart';

/// The Violation Log tab: every violation as a card in a grid (number, name, mark, status, videos, to do). Tap a card for the detail:
/// the same facts, how the violation works in plain words (the nine steps every frame goes through), and its source code, each file
/// one tap from VS Code.
///
/// The cards come from `docs/VIOLATION_LOG.md`. Edit that file and save it: this page reloads by itself.
class ViolationLogScreen extends StatefulWidget {
  const ViolationLogScreen({super.key, this.root});

  final Directory? root;

  @override
  State<ViolationLogScreen> createState() => _ViolationLogScreenState();
}

class _ViolationLogScreenState extends State<ViolationLogScreen> {
  static const _file = 'docs/VIOLATION_LOG.md';

  ViolationLog? _log;
  String? _problem;
  LogLevel? _filter;
  LogScope? _scopeFilter;
  StreamSubscription<FileSystemEvent>? _watch;
  Timer? _debounce;

  Directory? get _root => widget.root ?? ExternalApps.repoRoot();

  File? get _logFile {
    final root = _root;
    return root == null ? null : File([root.path, ..._file.split('/')].join(Platform.pathSeparator));
  }

  @override
  void initState() {
    super.initState();
    _load();
    _startWatching();
  }

  @override
  void dispose() {
    _watch?.cancel();
    _debounce?.cancel();
    super.dispose();
  }

  void _startWatching() {
    final file = _logFile;
    if (file == null || !file.existsSync()) return;
    try {
      _watch = file.parent.watch().listen((event) {
        if (!event.path.replaceAll('\\', '/').endsWith('VIOLATION_LOG.md')) return;
        _debounce?.cancel();
        _debounce = Timer(const Duration(milliseconds: 300), () {
          if (mounted) _load();
        });
      });
    } catch (_) {
      // no live reload on this system: the Reload button still works
    }
  }

  void _load() {
    final file = _logFile;
    if (file == null) {
      setState(() => _problem = 'The repository folder was not found, so the log cannot be read.');
      return;
    }
    if (!file.existsSync()) {
      setState(() => _problem = '$_file was not found.');
      return;
    }
    try {
      final log = ViolationLog.parse(file.readAsStringSync());
      setState(() {
        _log = log;
        _problem = log.entries.isEmpty ? '$_file has no numbered violations (a line like "1. Counterflow").' : null;
      });
    } catch (e) {
      setState(() => _problem = 'The log could not be read: $e');
    }
  }

  /// Writes one entry back into the file (only its own lines change; the rest stays as it is), then reads the file again.
  /// Returns (a problem in words, or null) and the entry as it is now.
  Future<(String?, LogEntry?)> _saveEdit(LogEntry entry, LogEdit edit) async {
    final file = _logFile;
    if (file == null || !file.existsSync()) return ('$_file was not found.', null);
    try {
      final fresh = file.readAsStringSync();                    // read again: the file may have been edited by hand meanwhile
      final next = applyLogEdit(fresh, entry.number, entry.name, edit);
      if (next == null) return ('Entry ${entry.number} is not in the file any more. Press Reload.', null);
      final temp = File('${file.path}.tmp')..writeAsStringSync(next);
      temp.renameSync(file.path);
      _load();
      return (null, _log?.entries.where((e) => e.number == entry.number).firstOrNull);
    } catch (e) {
      return ('Could not save: $e', null);
    }
  }

  Future<void> _openFile() async {
    final error = await ExternalApps.openInVsCode(_file);
    if (error != null && mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error)));
  }

  @override
  Widget build(BuildContext context) {
    final log = _log;
    final scheme = Theme.of(context).colorScheme;
    if (log == null) {
      return Scaffold(body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(_problem ?? 'Reading the log…', style: TextStyle(color: scheme.onSurfaceVariant)),
        ),
      ));
    }
    final shown = [for (final e in log.entries) if ((_filter == null || e.level == _filter) && (_scopeFilter == null || e.scope == _scopeFilter)) e];
    return Scaffold(
      body: SafeArea(
        child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _Header(
          log: log,
          filter: _filter,
          onFilter: (l) => setState(() => _filter = l),
          scopeFilter: _scopeFilter,
          onScopeFilter: (s) => setState(() => _scopeFilter = s),
          onReload: _load,
          onOpenFile: _openFile,
        ),
        Divider(height: 1, color: scheme.outlineVariant),
        if (_problem != null)
          Padding(padding: const EdgeInsets.all(12), child: Text(_problem!, style: TextStyle(color: scheme.error))),
        Expanded(
          child: shown.isEmpty
              ? Center(child: Text('Nothing with this mark.', style: TextStyle(color: scheme.onSurfaceVariant)))
              : _Grid(entries: shown, groups: log.groups, legend: log.legend, root: widget.root, onSave: _saveEdit),
        ),
      ],
    ),
      ),
    );
  }
}

// ── the look of each level ────────────────────────────────────────────────

Color _levelColor(LogLevel level) => switch (level) {
      LogLevel.working => const Color(0xFF22C55E),
      LogLevel.improve => const Color(0xFF3B82F6),
      LogLevel.fix => const Color(0xFFF59E0B),
      LogLevel.work => const Color(0xFFEA580C),
      LogLevel.unknown => const Color(0xFFDC2626),
      LogLevel.unmarked => const Color(0xFF8A8F98),
    };

IconData _scopeIcon(LogScope scope) => switch (scope) {
      LogScope.inScope => Icons.check_circle_outline_rounded,
      LogScope.outScope => Icons.block_rounded,
      LogScope.undecided => Icons.help_outline_rounded,
    };

String _levelText(LogEntry e, Map<String, String> legend) {
  if (e.level == LogLevel.unmarked) return 'No mark';
  return legend[e.mark.symbol] ?? e.mark.symbol;
}

// ── header: what the marks mean, and the filter ───────────────────────────

class _Header extends StatelessWidget {
  const _Header({required this.log, required this.filter, required this.onFilter, required this.scopeFilter, required this.onScopeFilter, required this.onReload, required this.onOpenFile});

  final ViolationLog log;
  final LogLevel? filter;
  final ValueChanged<LogLevel?> onFilter;
  final LogScope? scopeFilter;
  final ValueChanged<LogScope?> onScopeFilter;
  final VoidCallback onReload;
  final VoidCallback onOpenFile;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final counts = log.counts;
    // One chip per mark that is used: the mark, what the legend says it means, and how many entries have it.
    final legendOf = <LogLevel, MapEntry<String, String>>{};
    for (final e in log.legend.entries) {
      legendOf.putIfAbsent(LogMark.of(e.key).level, () => e);
    }
    final chips = <(LogLevel, String, String)>[
      for (final level in [LogLevel.working, LogLevel.improve, LogLevel.fix, LogLevel.work, LogLevel.unknown])
        if (counts[level]! > 0) (level, legendOf[level]?.key ?? '', legendOf[level]?.value ?? level.name),
      if (counts[LogLevel.unmarked]! > 0) (LogLevel.unmarked, '', 'No mark'),
    ];
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 14, 12, 12),
      child: Wrap(
        spacing: 8,
        runSpacing: 8,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Text('Violation log', style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
          Text('${log.entries.length} violations', style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
          const SizedBox(width: 8),
          for (final (level, symbol, text) in chips)
            FilterChip(
              key: ValueKey('log-filter-${level.name}'),
              showCheckmark: false,
              selected: filter == level,
              onSelected: (on) => onFilter(on ? level : null),
              avatar: symbol.isEmpty ? CircleAvatar(radius: 5, backgroundColor: _levelColor(level)) : null,
              label: Text('${symbol.isEmpty ? '' : '$symbol '}$text  ${counts[level]}'),
            ),
          Container(width: 1, height: 20, color: theme.colorScheme.outlineVariant),
          for (final scope in LogScope.values)
            if (log.scopeCounts[scope]! > 0)
              FilterChip(
                key: ValueKey('log-scope-filter-${scope.name}'),
                showCheckmark: false,
                selected: scopeFilter == scope,
                onSelected: (on) => onScopeFilter(on ? scope : null),
                avatar: Icon(_scopeIcon(scope), size: 16),
                label: Text('${scope.label}  ${log.scopeCounts[scope]}'),
              ),
          if (filter != null || scopeFilter != null)
            TextButton(onPressed: () { onFilter(null); onScopeFilter(null); }, child: const Text('Show all')),
          IconButton(key: const ValueKey('log-reload'), tooltip: 'Read the log file again', onPressed: onReload, icon: const Icon(Icons.refresh_rounded, size: 20)),
          TextButton.icon(
            key: const ValueKey('log-open-file'),
            onPressed: onOpenFile,
            icon: const Icon(Icons.edit_note_rounded, size: 20),
            label: const Text('Edit the log in VS Code'),
          ),
        ],
      ),
    );
  }
}

// ── the grid ──────────────────────────────────────────────────────────────

class _Grid extends StatelessWidget {
  const _Grid({required this.entries, required this.groups, required this.legend, required this.root, required this.onSave});

  final List<LogEntry> entries;
  final List<String> groups;
  final Map<String, String> legend;
  final Directory? root;
  final Future<(String?, LogEntry?)> Function(LogEntry, LogEdit) onSave;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return LayoutBuilder(builder: (context, box) {
      final columns = (box.maxWidth / 380).floor().clamp(1, 4);
      final children = <Widget>[];
      final names = [...groups, if (entries.any((e) => !groups.contains(e.group))) ''];
      for (final group in names) {
        final inGroup = [for (final e in entries) if (e.group == group) e];
        if (inGroup.isEmpty) continue;
        if (group.isNotEmpty) {
          children.add(Padding(
            padding: const EdgeInsets.fromLTRB(0, 16, 0, 10),
            child: Text('$group  ·  ${inGroup.length}', style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700, color: theme.colorScheme.onSurfaceVariant)),
          ));
        }
        for (var i = 0; i < inGroup.length; i += columns) {
          final row = inGroup.sublist(i, (i + columns).clamp(0, inGroup.length));
          children.add(Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: IntrinsicHeight(
              child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                for (var c = 0; c < columns; c++) ...[
                  if (c > 0) const SizedBox(width: 12),
                  Expanded(
                    child: c < row.length
                        ? _Card(entry: row[c], legend: legend, onTap: () => _openDetail(context, row[c]), onMark: (mark) => _swapMark(context, row[c], mark), onScope: (scope) => _swapScope(context, row[c], scope))
                        : const SizedBox.shrink(),
                  ),
                ],
              ]),
            ),
          ));
        }
      }
      return ListView(padding: const EdgeInsets.fromLTRB(20, 0, 20, 24), children: children);
    });
  }

  /// The mark was changed on the card: write it into the log file at once (nothing else of the entry changes).
  Future<void> _swapMark(BuildContext context, LogEntry e, String mark) async {
    final (error, _) = await onSave(e, LogEdit(mark: mark, status: e.status, videos: e.videos, todo: e.todo, scope: e.scope));
    if (error != null && context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error)));
  }

  /// The scope was changed on the card: written into the log file at once.
  Future<void> _swapScope(BuildContext context, LogEntry e, LogScope scope) async {
    final (error, _) = await onSave(e, LogEdit(mark: e.mark.symbol, status: e.status, videos: e.videos, todo: e.todo, scope: scope));
    if (error != null && context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error)));
  }

  void _openDetail(BuildContext context, LogEntry e) =>
      showDialog<void>(context: context, builder: (_) => _Detail(entry: e, legend: legend, root: root, onSave: onSave));
}

class _Card extends StatelessWidget {
  const _Card({required this.entry, required this.legend, required this.onTap, required this.onMark, required this.onScope});

  final LogEntry entry;
  final Map<String, String> legend;
  final VoidCallback onTap;
  final ValueChanged<String> onMark;
  final ValueChanged<LogScope> onScope;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final colour = _levelColor(entry.level);
    return Card(
      key: ValueKey('log-card-${entry.number}'),
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      elevation: 0,
      color: scheme.surfaceContainerLow,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10), side: BorderSide(color: scheme.outlineVariant)),
      child: InkWell(
        onTap: onTap,
        child: Container(
          decoration: BoxDecoration(border: Border(left: BorderSide(color: colour, width: 4))),
          padding: const EdgeInsets.fromLTRB(14, 12, 14, 14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${entry.number}', style: theme.textTheme.titleMedium?.copyWith(color: scheme.onSurfaceVariant, fontWeight: FontWeight.w500)),
              const SizedBox(width: 10),
              Expanded(child: Text(entry.name, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700))),
              const SizedBox(width: 8),
              PopupMenuButton<String>(
                key: ValueKey('log-mark-${entry.number}'),
                tooltip: 'Change the mark',
                padding: EdgeInsets.zero,
                onSelected: onMark,
                itemBuilder: (_) => [
                  for (final e in {'': 'No mark', ...legend}.entries)
                    PopupMenuItem<String>(
                      value: e.key,
                      child: Text(e.key.isEmpty ? e.value : '${e.key}  ${e.value}', style: TextStyle(fontWeight: e.key == entry.mark.symbol ? FontWeight.w700 : FontWeight.w400)),
                    ),
                ],
                child: _Badge(entry: entry, legend: legend),
              ),
            ]),
            const SizedBox(height: 6),
            _ScopeChip(scope: entry.scope, onPick: onScope, key: ValueKey('log-scope-${entry.number}')),
            const SizedBox(height: 8),
            if (entry.status.isNotEmpty) Text(entry.status, style: theme.textTheme.bodyMedium),
            if (entry.videos.isNotEmpty) ...[
              const SizedBox(height: 8),
              _Labelled(icon: Icons.movie_outlined, text: entry.videos),
            ],
            if (entry.todo.isNotEmpty) ...[
              const SizedBox(height: 10),
              Text('TO DO', style: theme.textTheme.labelSmall?.copyWith(color: scheme.onSurfaceVariant, letterSpacing: 0.8, fontWeight: FontWeight.w700)),
              const SizedBox(height: 4),
              for (final item in entry.todo) _Bullet(text: item),
            ],
          ]),
        ),
      ),
    );
  }
}

/// The scope of a violation on its card. Tap it to change the scope; the log file is written at once.
class _ScopeChip extends StatelessWidget {
  const _ScopeChip({super.key, required this.scope, required this.onPick});

  final LogScope scope;
  final ValueChanged<LogScope> onPick;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final colour = switch (scope) {
      LogScope.inScope => scheme.primary,
      LogScope.outScope => scheme.onSurfaceVariant,
      LogScope.undecided => scheme.onSurfaceVariant,
    };
    return Align(
      alignment: Alignment.centerLeft,
      child: PopupMenuButton<LogScope>(
        tooltip: 'Change the scope',
        padding: EdgeInsets.zero,
        onSelected: onPick,
        itemBuilder: (_) => [
          for (final s in LogScope.values)
            PopupMenuItem(value: s, child: Row(children: [Icon(_scopeIcon(s), size: 18), const SizedBox(width: 8), Text(s.label, style: TextStyle(fontWeight: s == scope ? FontWeight.w700 : FontWeight.w400))])),
        ],
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(99),
            border: Border.all(color: colour.withValues(alpha: scope == LogScope.undecided ? 0.4 : 0.8)),
          ),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            Icon(_scopeIcon(scope), size: 14, color: colour),
            const SizedBox(width: 5),
            Text(scope.label, style: theme.textTheme.labelSmall?.copyWith(color: colour, fontWeight: FontWeight.w600)),
          ]),
        ),
      ),
    );
  }
}

class _Badge extends StatelessWidget {
  const _Badge({required this.entry, required this.legend});

  final LogEntry entry;
  final Map<String, String> legend;

  @override
  Widget build(BuildContext context) {
    final colour = _levelColor(entry.level);
    return Tooltip(
      message: _levelText(entry, legend),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
        decoration: BoxDecoration(color: colour.withValues(alpha: 0.14), borderRadius: BorderRadius.circular(99)),
        child: entry.mark.symbol.isEmpty
            ? Text('No mark', style: TextStyle(fontSize: 12, color: colour, fontWeight: FontWeight.w600))
            : Text(entry.mark.symbol, style: const TextStyle(fontSize: 15)),
      ),
    );
  }
}

class _Labelled extends StatelessWidget {
  const _Labelled({required this.icon, required this.text});

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Icon(icon, size: 16, color: theme.colorScheme.onSurfaceVariant),
      const SizedBox(width: 6),
      Expanded(child: Text(text, style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant))),
    ]);
  }
}

class _Bullet extends StatelessWidget {
  const _Bullet({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 3),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Padding(padding: const EdgeInsets.only(top: 1), child: Text('•  ', style: theme.textTheme.bodySmall)),
        Expanded(child: Text(text, style: theme.textTheme.bodySmall)),
      ]),
    );
  }
}

// ── the detail ────────────────────────────────────────────────────────────

class _Detail extends StatefulWidget {
  const _Detail({required this.entry, required this.legend, required this.root, required this.onSave});

  final LogEntry entry;
  final Map<String, String> legend;
  final Directory? root;
  final Future<(String?, LogEntry?)> Function(LogEntry, LogEdit) onSave;

  @override
  State<_Detail> createState() => _DetailState();
}

class _DetailState extends State<_Detail> with SingleTickerProviderStateMixin {
  late final AnimationController _loop;
  late LogEntry _entry = widget.entry;
  bool _editing = false;
  bool _saving = false;
  String? _error;
  String _mark = '';
  LogScope _scope = LogScope.undecided;
  final _status = TextEditingController();
  final _videos = TextEditingController();
  final _todo = TextEditingController();

  @override
  void initState() {
    super.initState();
    _loop = AnimationController(vsync: this, duration: const Duration(seconds: 8))..repeat();   // one loop for every drawing on screen
  }

  @override
  void dispose() {
    _loop.dispose();
    _status.dispose();
    _videos.dispose();
    _todo.dispose();
    super.dispose();
  }

  void _startEdit() {
    _mark = _entry.mark.symbol;
    _scope = _entry.scope;
    _status.text = _entry.status;
    _videos.text = _entry.videos;
    _todo.text = _entry.todo.join('\n');
    setState(() {
      _editing = true;
      _error = null;
    });
  }

  Future<void> _save() async {
    setState(() {
      _saving = true;
      _error = null;
    });
    final (error, updated) = await widget.onSave(
      _entry,
      LogEdit(mark: _mark, status: _status.text, videos: _videos.text, todo: _todo.text.split('\n'), scope: _scope),
    );
    if (!mounted) return;
    setState(() {
      _saving = false;
      _error = error;
      if (error == null) {
        _editing = false;
        if (updated != null) _entry = updated;
      }
    });
  }

  /// The marks to choose from: the legend of the file, no mark, and the entry's own mark if the legend lacks it.
  List<DropdownMenuItem<String>> _markItems() {
    final items = <String, String>{'': 'No mark', ...widget.legend};
    if (_mark.isNotEmpty && !items.containsKey(_mark)) items[_mark] = _mark;
    return [for (final e in items.entries) DropdownMenuItem(value: e.key, child: Text(e.key.isEmpty ? e.value : '${e.key}  ${e.value}'))];
  }

  Widget _form(BuildContext context) {
    final theme = Theme.of(context);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [
        Text('Mark', style: theme.textTheme.labelLarge),
        const SizedBox(width: 12),
        DropdownButton<String>(
          key: const ValueKey('log-edit-mark'),
          value: _markItems().any((i) => i.value == _mark) ? _mark : '',
          items: _markItems(),
          onChanged: _saving ? null : (v) => setState(() => _mark = v ?? ''),
        ),
      ]),
      const SizedBox(height: 10),
      Row(children: [
        Text('Scope', style: theme.textTheme.labelLarge),
        const SizedBox(width: 12),
        SegmentedButton<LogScope>(
          key: const ValueKey('log-edit-scope'),
          showSelectedIcon: false,
          segments: [for (final s in LogScope.values) ButtonSegment(value: s, label: Text(s.label))],
          selected: {_scope},
          onSelectionChanged: _saving ? null : (v) => setState(() => _scope = v.first),
        ),
      ]),
      const SizedBox(height: 10),
      TextField(key: const ValueKey('log-edit-status'), controller: _status, enabled: !_saving, minLines: 1, maxLines: 4, decoration: const InputDecoration(labelText: 'Status', border: OutlineInputBorder())),
      const SizedBox(height: 12),
      TextField(key: const ValueKey('log-edit-videos'), controller: _videos, enabled: !_saving, decoration: const InputDecoration(labelText: 'Test videos', border: OutlineInputBorder())),
      const SizedBox(height: 12),
      TextField(
        key: const ValueKey('log-edit-todo'),
        controller: _todo,
        enabled: !_saving,
        minLines: 3,
        maxLines: 8,
        decoration: const InputDecoration(labelText: 'To do', helperText: 'One item per line', border: OutlineInputBorder()),
      ),
      if (_error != null) ...[const SizedBox(height: 8), Text(_error!, style: TextStyle(color: theme.colorScheme.error))],
      const SizedBox(height: 12),
      Row(children: [
        FilledButton.icon(
          key: const ValueKey('log-edit-save'),
          onPressed: _saving ? null : _save,
          icon: _saving ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.check),
          label: const Text('Save to the log file'),
        ),
        const SizedBox(width: 8),
        TextButton(key: const ValueKey('log-edit-cancel'), onPressed: _saving ? null : () => setState(() => _editing = false), child: const Text('Cancel')),
      ]),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final links = LogLinks.of(_entry, widget.root);
    final recipe = links.recipe;
    return Dialog(
      insetPadding: const EdgeInsets.all(24),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 820, maxHeight: 760),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(24, 16, 12, 12),
            child: Row(children: [
              Text('${_entry.number}', style: theme.textTheme.headlineSmall?.copyWith(color: scheme.onSurfaceVariant)),
              const SizedBox(width: 12),
              Expanded(child: Text(_entry.name, style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700))),
              _Badge(entry: _entry, legend: widget.legend),
              const SizedBox(width: 6),
              IconButton(key: const ValueKey('log-detail-close'), tooltip: 'Close', onPressed: () => Navigator.of(context).pop(), icon: const Icon(Icons.close)),
            ]),
          ),
          Divider(height: 1, color: scheme.outlineVariant),
          Flexible(
            child: ListView(padding: const EdgeInsets.fromLTRB(24, 8, 24, 24), shrinkWrap: true, children: [
              _Section(
                title: 'Where it stands',
                trailing: _editing
                    ? null
                    : TextButton.icon(key: const ValueKey('log-edit'), onPressed: _startEdit, icon: const Icon(Icons.edit_outlined, size: 18), label: const Text('Edit')),
                child: _editing ? _form(context) : _Standing(entry: _entry, legend: widget.legend),
              ),
              _Section(title: 'How it works', child: _HowItWorks(links: links)),
              if (recipe != null) _Section(title: 'The path of every frame', child: _Steps(recipe: recipe, links: links, root: widget.root, anim: _loop)),
              _Section(title: 'Source code', child: _Sources(links: links)),
            ]),
          ),
        ]),
      ),
    );
  }
}

class _Section extends StatelessWidget {
  const _Section({required this.title, required this.child, this.trailing});

  final String title;
  final Widget child;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(top: 20),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SizedBox(
          height: 32,
          child: Row(children: [
            Expanded(child: Text(title.toUpperCase(), style: theme.textTheme.labelMedium?.copyWith(letterSpacing: 0.9, fontWeight: FontWeight.w700, color: theme.colorScheme.onSurfaceVariant))),
            ?trailing,
          ]),
        ),
        const SizedBox(height: 4),
        child,
      ]),
    );
  }
}

class _Standing extends StatelessWidget {
  const _Standing({required this.entry, required this.legend});

  final LogEntry entry;
  final Map<String, String> legend;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('${entry.mark.symbol.isEmpty ? '' : '${entry.mark.symbol}  '}${_levelText(entry, legend)}', style: theme.textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w600, color: _levelColor(entry.level))),
      const SizedBox(height: 6),
      Row(children: [Icon(_scopeIcon(entry.scope), size: 16), const SizedBox(width: 6), Text(entry.scope.label, style: theme.textTheme.bodyMedium)]),
      if (entry.status.isNotEmpty) ...[const SizedBox(height: 6), Text(entry.status, style: theme.textTheme.bodyLarge)],
      if (entry.videos.isNotEmpty) ...[const SizedBox(height: 10), _Labelled(icon: Icons.movie_outlined, text: 'Test videos: ${entry.videos}')],
      if (entry.todo.isNotEmpty) ...[
        const SizedBox(height: 10),
        Text('To do', style: theme.textTheme.labelLarge),
        const SizedBox(height: 4),
        for (final item in entry.todo) _Bullet(text: item),
      ],
    ]);
  }
}

class _HowItWorks extends StatelessWidget {
  const _HowItWorks({required this.links});

  final LogLinks links;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurfaceVariant;
    final recipe = links.recipe;
    if (links.key == null) {
      return Text('This name is not in the dashboard’s violation list, so there is nothing to link it to.', style: theme.textTheme.bodyMedium?.copyWith(color: muted));
    }
    final blurb = LogLinks.blurbOf(links.key!);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (blurb.isNotEmpty) Text(blurb, style: theme.textTheme.bodyLarge?.copyWith(fontWeight: FontWeight.w600)),
      if (recipe == null) ...[
        const SizedBox(height: 6),
        Text('No plain-language recipe has been written for this violation yet.', style: theme.textTheme.bodyMedium?.copyWith(color: muted)),
        if (links.notes.isNotEmpty) ...[
          const SizedBox(height: 10),
          Text('The code’s own notes', style: theme.textTheme.labelLarge),
          const SizedBox(height: 2),
          Text(links.notes, style: theme.textTheme.bodyMedium),
        ],
      ] else ...[
        const SizedBox(height: 8),
        Text('${recipe.family.verb}: ${recipe.name}', style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700)),
        Text(recipe.family.question, style: theme.textTheme.bodySmall?.copyWith(color: muted)),
        const SizedBox(height: 8),
        Text(recipe.plain, style: theme.textTheme.bodyMedium),
        const SizedBox(height: 6),
        Text('Open the steps below to see each one drawn, with the code that does it.', style: theme.textTheme.bodySmall?.copyWith(color: muted, fontStyle: FontStyle.italic)),
      ],
    ]);
  }
}

/// The nine steps. Each is one line; tap it to open the drawing of that step, the full words, the numbers and the real code. The two
/// steps that belong to this violation are open already; the other seven are the same for every violation.
class _Steps extends StatefulWidget {
  const _Steps({required this.recipe, required this.links, required this.root, required this.anim});

  final DetectionRecipe recipe;
  final LogLinks links;
  final Directory? root;
  final Animation<double> anim;

  @override
  State<_Steps> createState() => _StepsState();
}

class _StepsState extends State<_Steps> {
  final Set<int> _open = {5, 6};                                    // judge + confirm

  static String _firstSentence(String text) {
    final flat = text.replaceAll('\n', ' ').trim();
    final end = flat.indexOf(RegExp(r'[.!?](\s|$)'));
    return end < 0 ? flat : flat.substring(0, end + 1);
  }

  /// The code worth showing for a step: this violation's own judging method for the judge step, else what the step's source names.
  List<SourceRef> _code(PipelineStep step) {
    if (step.index == 5) {
      final own = widget.links.sources.where((r) => r.showFrom != null).firstOrNull;
      return [?own];
    }
    return LogLinks.refsOf(step.source, widget.root).where((r) => r.showFrom != null).take(1).toList();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final steps = buildSteps(widget.recipe);
    return Column(children: [
      for (final step in steps)
        Builder(builder: (context) {
          final mine = step.index == 5 || step.index == 6;
          final open = _open.contains(step.index);
          return Container(
            key: ValueKey('log-step-${step.index}'),
            margin: const EdgeInsets.only(bottom: 6),
            decoration: BoxDecoration(
              color: mine ? scheme.primary.withValues(alpha: 0.07) : null,
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: mine ? scheme.primary.withValues(alpha: 0.5) : scheme.outlineVariant),
            ),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              InkWell(
                borderRadius: BorderRadius.circular(8),
                onTap: () => setState(() => open ? _open.remove(step.index) : _open.add(step.index)),
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(10, 8, 8, 8),
                  child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    SizedBox(width: 28, child: Text(step.numLabel, style: theme.textTheme.labelLarge?.copyWith(color: mine ? scheme.primary : scheme.onSurfaceVariant, fontWeight: FontWeight.w700))),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(step.title, style: theme.textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w700)),
                        if (!open) ...[
                          const SizedBox(height: 2),
                          Text(_firstSentence(step.plain), style: theme.textTheme.bodySmall?.copyWith(color: scheme.onSurfaceVariant)),
                        ],
                      ]),
                    ),
                    if (mine)
                      Padding(
                        padding: const EdgeInsets.only(left: 8, top: 2),
                        child: Text('this violation', style: theme.textTheme.labelSmall?.copyWith(color: scheme.primary, fontWeight: FontWeight.w700)),
                      ),
                    Icon(open ? Icons.expand_less_rounded : Icons.expand_more_rounded, size: 20, color: scheme.onSurfaceVariant),
                  ]),
                ),
              ),
              if (open) _body(context, step),
            ]),
          );
        }),
    ]);
  }

  Widget _body(BuildContext context, PipelineStep step) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final dark = theme.brightness == Brightness.dark;
    final code = _code(step);
    return Padding(
      padding: const EdgeInsets.fromLTRB(38, 0, 12, 12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _Figure(step: step, recipe: widget.recipe, anim: widget.anim, dark: dark),
        const SizedBox(height: 10),
        Text(step.plain, style: theme.textTheme.bodyMedium),
        if (step.facts.isNotEmpty) ...[
          const SizedBox(height: 10),
          Text('The numbers it uses', style: theme.textTheme.labelLarge),
          const SizedBox(height: 4),
          for (final (label, value) in step.facts)
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Text.rich(TextSpan(children: [
                TextSpan(text: '$label: ', style: const TextStyle(fontWeight: FontWeight.w600)),
                TextSpan(text: value),
              ]), style: theme.textTheme.bodySmall),
            ),
        ],
        if (step.guards != null) ...[
          const SizedBox(height: 8),
          Text('It stays quiet when', style: theme.textTheme.labelLarge),
          const SizedBox(height: 2),
          Text(step.guards!, style: theme.textTheme.bodySmall),
        ],
        if (step.limits != null) ...[
          const SizedBox(height: 8),
          Text('Its limits', style: theme.textTheme.labelLarge),
          const SizedBox(height: 2),
          Text(step.limits!, style: theme.textTheme.bodySmall),
        ],
        for (final ref in code) ...[
          const SizedBox(height: 12),
          Text('The code, as it is now', style: theme.textTheme.labelLarge?.copyWith(color: scheme.onSurfaceVariant)),
          const SizedBox(height: 6),
          CodeSnippet(source: ref, root: widget.root),
        ],
      ]),
    );
  }
}

/// The animated drawing of one step (the same drawings as the Detection Pipeline page). The vote step is a row of ten looks.
class _Figure extends StatelessWidget {
  const _Figure({required this.step, required this.recipe, required this.anim, required this.dark});

  final PipelineStep step;
  final DetectionRecipe recipe;
  final Animation<double> anim;
  final bool dark;

  @override
  Widget build(BuildContext context) {
    final canvas = dark ? const Color(0xFF0A0D12) : const Color(0xFFF8FAFC);
    final probe = figurePainterFor(step.figure, 0.4, dark, confirmCaption: recipe.confirmLabel);
    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(color: canvas, borderRadius: BorderRadius.circular(6)),
      child: probe == null
          ? _VoteStrip(recipe: recipe)
          : AspectRatio(
              aspectRatio: figureAspect(step.figure),
              child: RepaintBoundary(
                child: AnimatedBuilder(
                  animation: anim,
                  builder: (context, _) => CustomPaint(painter: figurePainterFor(step.figure, anim.value, dark, confirmCaption: recipe.confirmLabel)),
                ),
              ),
            ),
    );
  }
}

/// "Ask ten times, trust the majority": ten looks of a model, the red ones are bad. The rule is the engine's own (`voteVerdict`).
class _VoteStrip extends StatelessWidget {
  const _VoteStrip({required this.recipe});

  final DetectionRecipe recipe;

  static const _looks = [true, false, true, false, false, true, false, false, false, false];

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final flagged = voteVerdict(_looks, minLooks: recipe.voteMinLooks, share: recipe.voteShare);
    final bad = _looks.where((b) => b).length;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [
        for (final b in _looks)
          Container(
            margin: const EdgeInsets.only(right: 6),
            width: 22,
            height: 22,
            decoration: BoxDecoration(shape: BoxShape.circle, color: b ? const Color(0xFFEF4444) : const Color(0xFF22C55E)),
          ),
      ]),
      const SizedBox(height: 8),
      Text(
        '$bad of the last ${_looks.length} looks were bad. The rule needs at least ${(recipe.voteShare * 100).round()}% bad, and at least ${recipe.voteMinLooks} looks: '
        '${flagged ? 'flagged' : 'not flagged'}.',
        style: theme.textTheme.bodySmall,
      ),
    ]);
  }
}

class _Sources extends StatelessWidget {
  const _Sources({required this.links});

  final LogLinks links;

  Future<void> _open(BuildContext context, SourceRef ref) async {
    final error = await ExternalApps.openInVsCode(ref.path, line: ref.line);
    if (error != null && context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error)));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    if (links.sources.isEmpty) {
      return Text('No source file was found for this violation.', style: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurfaceVariant));
    }
    return Column(children: [
      for (final ref in links.sources)
        InkWell(
          key: ValueKey('log-source-${ref.path}'),
          borderRadius: BorderRadius.circular(8),
          onTap: () => _open(context, ref),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 7),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Icon(Icons.code_rounded, size: 18, color: scheme.primary),
              const SizedBox(width: 10),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(ref.label.replaceFirst('hulikamote_backend/', ''), style: const TextStyle(fontFamily: 'Consolas', fontSize: 13, fontWeight: FontWeight.w600)),
                  if (ref.note.isNotEmpty || ref.about.isNotEmpty)
                    Text([if (ref.note.isNotEmpty) ref.note, if (ref.about.isNotEmpty) ref.about].join(' · '), maxLines: 2, overflow: TextOverflow.ellipsis, style: theme.textTheme.bodySmall?.copyWith(color: scheme.onSurfaceVariant)),
                ]),
              ),
              const SizedBox(width: 8),
              Text('Open in VS Code', style: theme.textTheme.labelMedium?.copyWith(color: scheme.primary)),
            ]),
          ),
        ),
    ]);
  }
}
