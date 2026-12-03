import 'dart:convert';

import '../data/wiki2_content.g.dart';

/// One place in the code an entry points at. The line number and the excerpt were read from the real file when the wiki was built
/// (tools/wiki2/build.py); [moved] says the symbol could not be found any more.
class WikiCite {
  const WikiCite({required this.file, required this.symbol, required this.note, required this.line, required this.code, required this.moved});

  final String file;
  final String symbol;
  final String note;
  final int line;
  final String code;
  final bool moved;

  String get where => line > 0 ? '$file:$line' : file;

  factory WikiCite.fromJson(Map<String, dynamic> j) => WikiCite(
    file: j['file'] as String? ?? '',
    symbol: j['symbol'] as String? ?? '',
    note: j['note'] as String? ?? '',
    line: (j['line'] as num?)?.toInt() ?? 0,
    code: j['code'] as String? ?? '',
    moved: j['moved'] as bool? ?? false,
  );
}

class WikiSection {
  const WikiSection(this.heading, this.text, {this.diagram = '', this.code});
  final String heading;
  final String text;
  final String diagram; // a picture shown under the text ('' = none)
  final WikiCite? code; // a real piece of code shown under the text
}

class WikiTerm {
  const WikiTerm(this.term, this.means);
  final String term;
  final String means;
}

class WikiEntry {
  const WikiEntry({
    required this.id,
    required this.title,
    required this.area,
    required this.summary,
    required this.lead,
    required this.sections,
    required this.terms,
    required this.diagram,
    required this.related,
    required this.cites,
    required this.constants,
  });

  final String id;
  final String title;
  final String area;
  final String summary;
  final String lead;
  final List<WikiSection> sections;
  final List<WikiTerm> terms;
  final String diagram; // '' = none
  final List<String> related;
  final List<WikiCite> cites;

  /// Numbers read from the code, for the diagrams.
  final Map<String, double> constants;

  double constant(String key, double fallback) => constants[key] ?? fallback;

  factory WikiEntry.fromJson(Map<String, dynamic> j) => WikiEntry(
    id: j['id'] as String,
    title: j['title'] as String,
    area: j['area'] as String,
    summary: j['summary'] as String? ?? '',
    lead: j['lead'] as String? ?? '',
    sections: [
      for (final s in (j['sections'] as List? ?? const []))
        WikiSection(
          (s as Map)['h'] as String,
          s['text'] as String,
          diagram: s['diagram'] as String? ?? '',
          code: s['code'] is Map ? WikiCite.fromJson(Map<String, dynamic>.from(s['code'] as Map)) : null,
        ),
    ],
    terms: [for (final t in (j['terms'] as List? ?? const [])) WikiTerm((t as Map)['term'] as String, t['means'] as String)],
    diagram: j['diagram'] as String? ?? '',
    related: [for (final r in (j['related'] as List? ?? const [])) '$r'],
    cites: [for (final c in (j['cites'] as List? ?? const [])) WikiCite.fromJson(Map<String, dynamic>.from(c as Map))],
    constants: {for (final e in ((j['constants'] as Map?) ?? const {}).entries) '${e.key}': (e.value as num).toDouble()},
  );

  /// Words of the page, in one lower-case text, with a weight per kind of place, for the search.
  String get _titleText => title.toLowerCase();
  String get _summaryText => '$summary $lead'.toLowerCase();
  String get _termText => terms.map((t) => '${t.term} ${t.means}').join(' ').toLowerCase();
  String get _codeText => [
    ...cites.map((c) => '${c.file} ${c.symbol} ${c.note}'),
    for (final s in sections) if (s.code != null) '${s.code!.file} ${s.code!.symbol} ${s.code!.code}',
  ].join(' ').toLowerCase();
  String get _bodyText => sections.map((s) => '${s.heading} ${s.text}').join(' ').toLowerCase();

  /// How well the entry answers the search words (0 = does not). Every word must be somewhere on the page.
  int score(List<String> words) {
    var total = 0;
    for (final w in words) {
      var best = 0;
      if (_titleText.contains(w)) best = 10;
      if (best < 6 && _summaryText.contains(w)) best = 6;
      if (best < 5 && _termText.contains(w)) best = 5;
      if (best < 4 && _codeText.contains(w)) best = 4;
      if (best < 1 && _bodyText.contains(w)) best = 1;
      if (best == 0) return 0;
      total += best;
    }
    return total;
  }

  /// Where the words were found beyond the title, for the line under a result ("also in the code").
  String foundIn(List<String> words) {
    final parts = <String>[];
    if (words.any((w) => _codeText.contains(w) && !_titleText.contains(w))) parts.add('in the code');
    if (words.any((w) => _termText.contains(w) && !_titleText.contains(w))) parts.add('in the words list');
    return parts.isEmpty ? '' : 'Also ${parts.join(' and ')}';
  }

  /// Minutes to read the plain part (about 200 words a minute), at least 1.
  int get minutes {
    final words = '$lead ${sections.map((s) => s.text).join(' ')}'.split(RegExp(r'\s+')).length;
    return (words / 200).ceil().clamp(1, 30);
  }
}

class WikiArea {
  const WikiArea(this.id, this.title);
  final String id;
  final String title;
}

class WikiContent {
  const WikiContent(this.areas, this.entries);
  final List<WikiArea> areas;
  final List<WikiEntry> entries;

  WikiEntry? byId(String? id) => id == null ? null : entries.where((e) => e.id == id).firstOrNull;
  List<WikiEntry> inArea(String area) => [for (final e in entries) if (e.area == area) e];

  factory WikiContent.load() {
    final j = jsonDecode(wiki2Json) as Map<String, dynamic>;
    return WikiContent(
      [for (final a in (j['areas'] as List)) WikiArea((a as Map)['id'] as String, a['title'] as String)],
      [for (final e in (j['entries'] as List)) WikiEntry.fromJson(Map<String, dynamic>.from(e as Map))],
    );
  }

  /// Entries that match, best first. An empty search matches nothing (the page shows the home instead).
  List<WikiEntry> search(String query) {
    final words = [for (final w in query.toLowerCase().split(RegExp(r'[\s,]+'))) if (w.isNotEmpty) w];
    if (words.isEmpty) return const [];
    final scored = [for (final e in entries) (e, e.score(words))].where((p) => p.$2 > 0).toList()
      ..sort((a, b) => b.$2.compareTo(a.$2));
    return [for (final p in scored) p.$1];
  }
}
