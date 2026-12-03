import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../forensic/presentation/widgets/fx.dart';
import '../domain/wiki_entry.dart';
import '../../blueprint/presentation/widgets/code_highlight.dart';
import 'wiki_diagrams.dart';
import 'wiki_text.dart';

/// Wiki 2.0, kept plain: a search bar, a list of pages, and one simple page per topic, like a blog post.
class Wiki2Screen extends StatefulWidget {
  const Wiki2Screen({super.key, this.initialId});

  final String? initialId;

  @override
  State<Wiki2Screen> createState() => _Wiki2ScreenState();
}

class _Wiki2ScreenState extends State<Wiki2Screen> {
  final WikiContent _content = WikiContent.load();
  final _search = TextEditingController();
  final _scroll = ScrollController();
  late String? _id = widget.initialId;
  String _query = '';

  @override
  void dispose() {
    _search.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _open(String? id) {
    setState(() {
      _id = id;
      _query = '';
      _search.clear();
    });
    if (_scroll.hasClients) _scroll.jumpTo(0);
  }

  @override
  Widget build(BuildContext context) {
    final entry = _content.byId(_id);
    return Scaffold(
      backgroundColor: Fx.page(context),
      body: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 760),
          child: Column(children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 24, 24, 8),
              child: TextField(
                key: const ValueKey('wiki2-search'),
                controller: _search,
                onChanged: (v) => setState(() => _query = v),
                decoration: InputDecoration(
                  hintText: 'Search the wiki',
                  prefixIcon: const Icon(Icons.search),
                  suffixIcon: _query.isEmpty
                      ? null
                      : IconButton(icon: const Icon(Icons.close), onPressed: () => setState(() {
                          _query = '';
                          _search.clear();
                        })),
                  filled: true,
                  fillColor: Fx.raised(context),
                  border: OutlineInputBorder(borderRadius: BorderRadius.circular(Fx.radiusSm), borderSide: BorderSide.none),
                ),
              ),
            ),
            Expanded(
              child: Scrollbar(
                controller: _scroll,
                child: SingleChildScrollView(
                  controller: _scroll,
                  padding: const EdgeInsets.fromLTRB(24, 16, 24, 64),
                  child: Align(
                    alignment: Alignment.topLeft,
                    child: _query.trim().isNotEmpty
                        ? _list(context, _content.search(_query), heading: '${_content.search(_query).length} found')
                        : entry == null
                        ? _list(context, _content.entries, heading: 'All pages')
                        : _page(context, entry),
                  ),
                ),
              ),
            ),
          ]),
        ),
      ),
    );
  }

  // ── the list ──
  Widget _list(BuildContext context, List<WikiEntry> items, {required String heading}) {
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(heading, style: Fx.caption(context)),
      const SizedBox(height: 8),
      if (items.isEmpty) Text('Nothing found. Try another word.', style: Fx.body(context)),
      for (final e in items)
        InkWell(
          onTap: () => _open(e.id),
          child: Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(vertical: 14),
            decoration: BoxDecoration(border: Border(bottom: BorderSide(color: Fx.border(context)))),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(e.title, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w600, color: Theme.of(context).colorScheme.primary)),
              const SizedBox(height: 4),
              Text(e.summary, style: Fx.body(context).copyWith(color: Fx.muted(context))),
            ]),
          ),
        ),
    ]);
  }

  // ── one page, like a blog post ──
  Widget _page(BuildContext context, WikiEntry e) {
    final h2 = TextStyle(fontSize: 22, fontWeight: FontWeight.w600, height: 1.3, color: Theme.of(context).colorScheme.onSurface);
    const mono = TextStyle(fontFamily: 'Consolas', fontFamilyFallback: ['Cascadia Mono', 'Courier New', 'monospace'], fontSize: 13, height: 1.5);
    final related = [for (final id in e.related) if (_content.byId(id) != null) _content.byId(id)!];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      TextButton.icon(
        onPressed: () => _open(null),
        icon: const Icon(Icons.arrow_back, size: 18),
        label: const Text('All pages'),
      ),
      const SizedBox(height: 8),
      Text(e.title, key: const ValueKey('wiki2-title'), style: TextStyle(fontSize: 34, fontWeight: FontWeight.w700, height: 1.2, color: Theme.of(context).colorScheme.onSurface)),
      const SizedBox(height: 14),
      if (e.lead.isNotEmpty) WikiText(e.lead, onLink: _open, size: 19, height: 1.55),
      if (e.diagram.isNotEmpty) ?wikiDiagram(e.diagram, e),
      for (final s in e.sections) ...[
        const SizedBox(height: 32),
        Text(s.heading, style: h2),
        const SizedBox(height: 10),
        WikiText(s.text, onLink: _open),
        if (s.diagram.isNotEmpty) ?wikiDiagram(s.diagram, e),
        if (s.code != null) Padding(padding: const EdgeInsets.only(top: 16), child: _CodeBlock(cite: s.code!)),
      ],
      if (e.terms.isNotEmpty) ...[
        const SizedBox(height: 36),
        Text('Words you will see', style: h2),
        const SizedBox(height: 10),
        for (final t in e.terms)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: WikiText('**${t.term}.** ${t.means}', onLink: _open),
          ),
      ],
      if (e.cites.isNotEmpty) ...[
        const SizedBox(height: 36),
        Text('Where it is in the code', style: h2),
        const SizedBox(height: 10),
        for (final c in e.cites)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              SelectableText('${c.symbol}   ${c.where}', style: mono.copyWith(fontWeight: FontWeight.w600)),
              if (c.note.isNotEmpty) Text(c.note, style: Fx.body(context)),
              if (c.moved) Text('This code was moved or renamed. This page needs an update.', style: Fx.body(context).copyWith(color: Fx.warning)),
            ]),
          ),
      ],
      if (related.isNotEmpty) ...[
        const SizedBox(height: 36),
        Text('See also', style: h2),
        const SizedBox(height: 10),
        for (final r in related)
          InkWell(
            onTap: () => _open(r.id),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Text(r.title, style: TextStyle(fontSize: 16, color: Theme.of(context).colorScheme.primary, decoration: TextDecoration.underline)),
            ),
          ),
      ],
    ]);
  }
}


/// A real piece of code, as it is in the repository now, shown like a code editor: dark panel, coloured words,
/// line numbers on the left, the file and line in a bar on top, and buttons to copy the code or the file:line.
class _CodeBlock extends StatelessWidget {
  const _CodeBlock({required this.cite});
  final WikiCite cite;

  static const _bg = Color(0xFF1A1F27);
  static const _bar = Color(0xFF232A35);
  static const _gutter = Color(0xFF5C6773);
  static const _mono = TextStyle(fontFamily: 'Consolas', fontFamilyFallback: ['Cascadia Mono', 'Courier New', 'monospace'], fontSize: 13, height: 1.55, color: CodeColors.name);

  void _copy(BuildContext context, String text, String what) {
    Clipboard.setData(ClipboardData(text: text));
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Copied $what'), duration: const Duration(seconds: 2)));
  }

  @override
  Widget build(BuildContext context) {
    // Tabs become 4 spaces so the indentation lines up; trailing blank lines are dropped.
    final lines = cite.code.isEmpty ? <String>[] : cite.code.replaceAll('\t', '    ').trimRight().split('\n');
    final dart = cite.file.endsWith('.dart');
    final coloured = highlight(lines, dart: dart, base: _mono);
    final digits = '${cite.line + lines.length}'.length;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (cite.note.isNotEmpty) Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(cite.note, style: Fx.body(context).copyWith(fontSize: 14))),
      Container(
        decoration: BoxDecoration(color: _bg, borderRadius: BorderRadius.circular(Fx.radiusSm), border: Border.all(color: const Color(0xFF2E3744))),
        clipBehavior: Clip.antiAlias,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          // top bar: language dot, symbol, file:line, copy buttons
          Container(
            color: _bar,
            padding: const EdgeInsets.fromLTRB(12, 6, 4, 6),
            child: Row(children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                decoration: BoxDecoration(color: (dart ? const Color(0xFF41A6F0) : const Color(0xFFE5C07B)).withValues(alpha: 0.18), borderRadius: BorderRadius.circular(4)),
                child: Text(dart ? 'Dart' : 'Python', style: _mono.copyWith(fontSize: 11, height: 1.2, color: dart ? const Color(0xFF41A6F0) : const Color(0xFFE5C07B))),
              ),
              const SizedBox(width: 10),
              Text(cite.symbol, style: _mono.copyWith(fontWeight: FontWeight.w700)),
              const SizedBox(width: 10),
              Expanded(child: Text(cite.where, overflow: TextOverflow.ellipsis, style: _mono.copyWith(fontSize: 12, color: _gutter))),
              if (lines.isNotEmpty && !cite.moved)
                IconButton(
                  tooltip: 'Copy code',
                  visualDensity: VisualDensity.compact,
                  icon: const Icon(Icons.content_copy, size: 16, color: Color(0xFFAEB7C2)),
                  onPressed: () => _copy(context, lines.join('\n'), 'the code'),
                ),
              IconButton(
                tooltip: 'Copy file and line',
                visualDensity: VisualDensity.compact,
                icon: const Icon(Icons.link, size: 18, color: Color(0xFFAEB7C2)),
                onPressed: () => _copy(context, cite.where, cite.where),
              ),
            ]),
          ),
          if (cite.moved)
            Padding(
              padding: const EdgeInsets.all(14),
              child: Text('This code was moved or renamed. The page needs an update.', style: Fx.body(context).copyWith(color: Fx.warning, fontSize: 13)),
            )
          else if (lines.isNotEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 12),
              child: SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                padding: const EdgeInsets.only(right: 16),
                child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  // line numbers, not selectable, so a copy by mouse gets only the code
                  Container(
                    padding: const EdgeInsets.only(left: 12, right: 12),
                    margin: const EdgeInsets.only(right: 14),
                    decoration: const BoxDecoration(border: Border(right: BorderSide(color: Color(0xFF2E3744)))),
                    child: Text(
                      [for (var i = 0; i < lines.length; i++) '${cite.line + i}'.padLeft(digits)].join('\n'),
                      style: _mono.copyWith(color: _gutter),
                    ),
                  ),
                  SelectableText.rich(TextSpan(children: [
                    for (var i = 0; i < coloured.length; i++) ...[
                      ...coloured[i],
                      if (i < coloured.length - 1) const TextSpan(text: '\n'),
                    ],
                  ], style: _mono)),
                ]),
              ),
            ),
        ]),
      ),
    ]);
  }
}
