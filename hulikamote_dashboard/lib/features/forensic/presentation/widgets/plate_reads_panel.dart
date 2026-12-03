import 'package:flutter/material.dart';

import '../../data/forensic_media.dart';
import '../../domain/forensic_models.dart';
import '../../domain/review_controller.dart';
import 'fx.dart';

/// The plate of a ticket, as a question anyone can answer at a glance ("Is this the plate?"), in layouts people know:
///   - the photo of the plate on the left and the plate written like a real plate on the right;
///   - one plain sentence that says where things stand (reading, we think this, we are not sure, you saved it, not found);
///   - three big buttons: "Yes, it is right" (saves it), "Fix the letters" (the plate becomes a box to type in), "Look closer" (reads every
///     photo again, sharper: only when asked, it takes a few seconds);
///   - other possible plates as small chips to tap, and a quiet link "This vehicle has no plate";
///   - everything technical (scores, every crop, as seen / enhanced) folded under "Details for experts".
/// A plate is read for a quick look when the ticket is opened; the sharper read is the reviewer's choice.
class PlateReadsPanel extends StatefulWidget {
  const PlateReadsPanel({super.key, required this.controller, required this.media});

  final ReviewController controller;
  final ForensicMedia media;

  @override
  State<PlateReadsPanel> createState() => _PlateReadsPanelState();
}

class _PlateReadsPanelState extends State<PlateReadsPanel> {
  static const int _initialCount = 12;
  bool _all = false;
  bool _editing = false;
  final _field = TextEditingController();
  final _focus = FocusNode();
  String? _filledFor;
  String? _editingFor;

  @override
  void dispose() {
    _field.dispose();
    _focus.dispose();
    super.dispose();
  }

  /// The field follows the open ticket: its plate, or the best candidate when the plate is not set. What is typed stays until the
  /// ticket (or its plate) changes.
  void _fill(ForensicTicket t) {
    final key = '${t.uid}|${t.plateText}|${t.plateManual}|${t.plateCandidates.length}|${t.crops.length}';
    if (_filledFor == key) return;
    _filledFor = key;
    final best = _candidates(t);
    final text = t.plateRead ? t.plateText : (best.isNotEmpty ? best.first.text : '');
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _field.text = text;
    });
    if (_editingFor != t.uid) {                         // another ticket: back to the plain view
      _editingFor = t.uid;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && _editing) setState(() => _editing = false);
      });
    }
  }

  /// The graded candidates of the backend, or (an older report) the vote tally as candidates.
  List<PlateCandidate> _candidates(ForensicTicket t) {
    if (t.plateCandidates.isNotEmpty) return t.plateCandidates;
    return [for (final e in t.candidates) PlateCandidate(text: e.key, points: e.value, tier: e.value >= 22 ? 'fair' : 'weak')];
  }

  static String _clean(String s) => s.trim().toUpperCase().replaceAll(RegExp(r'[^0-9A-Z]'), '');

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    return ListenableBuilder(
      listenable: c,
      builder: (context, _) {
        final t = c.selected;
        if (t == null) {
          return const EmptyState(icon: Icons.touch_app_outlined, title: 'Pick a ticket');
        }
        _fill(t);
        return ListView(padding: const EdgeInsets.only(right: Fx.s4), children: [
          _answerCard(context, c, t),
          const SizedBox(height: Fx.s12),
          Theme(
            data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
            child: ExpansionTile(
              key: const ValueKey('plate-details'),
              tilePadding: EdgeInsets.zero,
              title: Text('Details for experts (scores and every crop)', style: Fx.label(context)),
              children: [_details(context, c, t)],
            ),
          ),
        ]);
      },
    );
  }

  // ─── the question ───────────────────────────────────────────────────────────

  /// (icon, colour, the sentence) for where the plate stands.
  (IconData, Color, String) _status(ReviewController c, ForensicTicket t) {
    final verdict = t.raw['no_plate_by_verdict'] == true;
    if (verdict) return (Icons.block, Fx.warning, 'You said this vehicle has no plate.');
    if (c.isReading(t.uid)) return (Icons.hourglass_top, Fx.accent, 'Reading the plate… this takes a moment.');
    if (t.plateManual && t.plateRead) return (Icons.check_circle, Fx.success, 'You saved this plate.');
    if (!t.plateRead) {
      return switch (t.plateStatus) {
        'pending' => (Icons.hourglass_empty, Fx.muted(context), 'The plate has not been read yet. Press "Look closer", or type it.'),
        _ => (Icons.search_off, Fx.warning, 'No plate could be found in these photos. Press "Look closer", or type it yourself.'),
      };
    }
    final cands = _candidates(t);
    final tier = cands.isNotEmpty ? cands.first.tier : 'fair';
    return tier == 'strong'
        ? (Icons.task_alt, Fx.success, 'We read this plate. Compare it with the photo, then press "Yes, it is right".')
        : (Icons.help_outline, Fx.warning, 'We are not sure about this one. Look at the photo and check each letter.');
  }

  Widget _answerCard(BuildContext context, ReviewController c, ForensicTicket t) {
    final busy = c.busy || c.isReading(t.uid);
    final verdict = t.raw['no_plate_by_verdict'] == true;
    final canMarkNoPlate = !t.plateRead || verdict;
    final (icon, color, sentence) = _status(c, t);
    final crop = c.chosenCrop(t) ?? t.bestCrop;
    final others = _candidates(t).where((cand) => _clean(cand.text) != _clean(_field.text)).take(4).toList();
    return FxCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('IS THIS THE PLATE?', style: Fx.label(context)),
        const SizedBox(height: Fx.s12),
        // the photo and the plate, side by side
        Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
          Expanded(flex: 4, child: _photo(context, crop)),
          const SizedBox(width: Fx.s16),
          Expanded(flex: 5, child: _plateBadge(context, t, busy)),
        ]),
        const SizedBox(height: Fx.s12),
        Row(children: [
          Icon(icon, size: 20, color: color),
          const SizedBox(width: Fx.s8),
          Expanded(child: Text(sentence, key: const ValueKey('plate-status'), style: Fx.body(context))),
        ]),
        const SizedBox(height: Fx.s12),
        // the three answers
        ValueListenableBuilder<TextEditingValue>(
          valueListenable: _field,
          builder: (context, value, _) {
            final typed = _clean(value.text);
            final current = t.plateRead ? _clean(t.plateText) : '';
            final saved = t.plateManual && typed == current && typed.isNotEmpty;
            return Wrap(spacing: Fx.s12, runSpacing: Fx.s8, children: [
              FilledButton.icon(
                key: const ValueKey('plate-reads-save'),
                style: FilledButton.styleFrom(minimumSize: const Size(0, 48), padding: const EdgeInsets.symmetric(horizontal: 20)),
                onPressed: (busy || typed.isEmpty || saved) ? null : () async {
                  final ok = await c.setPlate(t, typed);
                  if (ok && mounted) setState(() => _editing = false);
                },
                icon: Icon(saved ? Icons.check_circle : Icons.check, size: 20),
                label: Text(saved ? 'Saved' : (_editing ? 'Save this plate' : 'Yes, it is right')),
              ),
              OutlinedButton.icon(
                key: const ValueKey('plate-reads-fix'),
                style: OutlinedButton.styleFrom(minimumSize: const Size(0, 48), padding: const EdgeInsets.symmetric(horizontal: 20)),
                onPressed: busy ? null : () {
                  setState(() => _editing = true);
                  WidgetsBinding.instance.addPostFrameCallback((_) => _focus.requestFocus());
                },
                icon: const Icon(Icons.edit_outlined, size: 20),
                label: const Text('Fix the letters'),
              ),
              Tooltip(
                message: 'Reads every photo of this ticket again and sharpens the picture first. It takes a few seconds.',
                child: OutlinedButton.icon(
                  key: const ValueKey('plate-reads-read'),
                  style: OutlinedButton.styleFrom(minimumSize: const Size(0, 48), padding: const EdgeInsets.symmetric(horizontal: 20)),
                  onPressed: busy ? null : () => _read(t),
                  icon: busy
                      ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.zoom_in, size: 20),
                  label: const Text('Look closer'),
                ),
              ),
            ]);
          },
        ),
        if (others.isNotEmpty) ...[
          const SizedBox(height: Fx.s12),
          Text('Maybe it is one of these (tap one):', style: Fx.caption(context)),
          const SizedBox(height: 4),
          Wrap(spacing: Fx.s8, runSpacing: Fx.s8, children: [
            for (final cand in others)
              ActionChip(
                key: ValueKey('plate-maybe-${cand.text}'),
                label: Text(cand.text, style: Fx.plate.copyWith(fontSize: 14)),
                onPressed: () => setState(() => _field.text = cand.text),
              ),
          ]),
        ],
        if (t.plateLengthWarning) ...[
          const SizedBox(height: Fx.s8),
          const StatusPill(label: 'The length is unusual for a Philippine plate: check the letters', color: Fx.warning, icon: Icons.warning_amber_rounded, dense: true),
        ],
        if (canMarkNoPlate) ...[
          const SizedBox(height: Fx.s8),
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              key: const ValueKey('plate-reads-no-plate'),
              onPressed: busy ? null : () => c.ticketAction('no-plate', {'ticket_uid': t.uid, 'on': !verdict}, thenSelect: t.uid),
              icon: Icon(verdict ? Icons.undo : Icons.block, size: 18),
              label: Text(verdict ? 'Take back "no plate"' : 'This vehicle has no plate'),
            ),
          ),
        ],
      ]),
    );
  }

  /// "What the camera saw": the close-up of the plate.
  Widget _photo(BuildContext context, PlateCrop? crop) {
    return Container(
      height: 120,
      decoration: BoxDecoration(color: Colors.black, borderRadius: BorderRadius.circular(Fx.radiusSm)),
      child: crop == null
          ? Center(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                const Icon(Icons.image_not_supported_outlined, color: Colors.white54),
                const SizedBox(height: 4),
                Text('No close-up of the plate yet', style: Fx.caption(context).copyWith(color: Colors.white70)),
              ]),
            )
          : FxImage(image: widget.media.thumb(crop.file, width: 640), fit: BoxFit.contain, radius: Fx.radiusSm, errorLabel: 'Photo of the plate'),
    );
  }

  /// The plate written like a real plate: dark letters on a light plate with a thick border. While fixing, the plate is the box to type in.
  Widget _plateBadge(BuildContext context, ForensicTicket t, bool busy) {
    const ink = Color(0xFF111111);
    final style = Fx.plate.copyWith(fontSize: 32, letterSpacing: 4, color: ink, fontWeight: FontWeight.w700);
    return Container(
      height: 120,
      alignment: Alignment.center,
      padding: const EdgeInsets.symmetric(horizontal: Fx.s12),
      decoration: BoxDecoration(
        color: const Color(0xFFF4F1E8),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: ink, width: 3),
      ),
      child: _editing
          ? TextField(
              key: const ValueKey('plate-reads-field'),
              controller: _field,
              focusNode: _focus,
              textAlign: TextAlign.center,
              textCapitalization: TextCapitalization.characters,
              style: style,
              cursorColor: ink,
              decoration: const InputDecoration(border: InputBorder.none, hintText: 'TYPE THE PLATE', hintStyle: TextStyle(color: Colors.black38, fontSize: 20, letterSpacing: 2)),
              onSubmitted: (v) {
                final typed = _clean(v);
                if (typed.isNotEmpty) {
                  widget.controller.setPlate(t, typed).then((ok) {
                    if (ok && mounted) setState(() => _editing = false);
                  });
                }
              },
            )
          : ValueListenableBuilder<TextEditingValue>(
              valueListenable: _field,
              builder: (context, value, _) {
                final text = value.text.trim().toUpperCase();
                return FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    text.isEmpty ? (busy ? '…' : '— — —') : text,
                    key: const ValueKey('plate-badge-text'),
                    style: text.isEmpty ? style.copyWith(color: Colors.black38) : style,
                  ),
                );
              },
            ),
    );
  }

  /// "Look closer": every photo of the ticket is searched for the plate and every crop is read as seen and sharpened (slower).
  Future<void> _read(ForensicTicket t) async {
    final messenger = ScaffoldMessenger.of(context);
    final r = await widget.controller.rereadPlate(t, all: true);       // every photo that is in the ticket now
    if (r == null || !mounted) return;
    messenger.showSnackBar(SnackBar(
      content: Text(r.found == 0
          ? 'Looked closer at ${r.checked} photo${r.checked == 1 ? '' : 's'}: no plate found in them.'
          : 'Looked closer at ${r.checked} photo${r.checked == 1 ? '' : 's'}: a plate was found in ${r.found}. Best guess: ${r.suggested.isEmpty ? 'none' : r.suggested}${r.keptManual ? ' (your saved plate stays)' : ''}.'),
    ));
  }

  // ─── details for experts ────────────────────────────────────────────────────

  Widget _details(BuildContext context, ReviewController c, ForensicTicket t) {
    final candidates = _candidates(t).take(6).toList();
    final chosen = c.chosenCrop(t);
    final shown = _all ? t.crops : t.crops.take(_initialCount).toList();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('POSSIBLE PLATES AND THEIR SCORES', style: Fx.label(context)),
      const SizedBox(height: Fx.s8),
      if (candidates.isEmpty)
        Text('Nothing has been read yet.', style: Fx.caption(context))
      else
        for (var i = 0; i < candidates.length; i++) _candidateRow(context, candidates[i], best: i == 0),
      if (t.plateRaw != null && t.plateRead) ...[
        const SizedBox(height: Fx.s8),
        Text('Raw reading: ${t.plateRaw}', style: Fx.caption(context)),
      ],
      const SizedBox(height: Fx.s16),
      if (t.crops.isEmpty)
        _nothingYet(context, t)
      else ...[
        SectionLabel('${t.crops.length} plate crop${t.crops.length == 1 ? '' : 's'}, each read as seen and sharpened',
            trailing: Text('Click a crop to use it for plate feedback', style: Fx.caption(context))),
        Wrap(spacing: Fx.s12, runSpacing: Fx.s12, children: [
          for (final crop in shown)
            _CropCard(
              crop: crop,
              media: widget.media,
              winner: crop.file == (t.bestCrop?.file),
              chosen: crop.file == chosen?.file,
              onTap: () => c.chooseCrop(t.uid, crop.file),
            ),
        ]),
        if (!_all && t.crops.length > _initialCount)
          Padding(
            padding: const EdgeInsets.only(top: Fx.s12),
            child: Align(
              alignment: Alignment.centerLeft,
              child: OutlinedButton(onPressed: () => setState(() => _all = true), child: Text('Show all ${t.crops.length} crops')),
            ),
          ),
      ],
    ]);
  }

  Widget _nothingYet(BuildContext context, ForensicTicket t) {
    final pending = t.plateStatus == 'pending';
    final reading = widget.controller.isReading(t.uid);
    return FxCard(
      child: Row(children: [
        reading
            ? const SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2))
            : Icon(pending ? Icons.hourglass_empty : Icons.pin_outlined, color: Fx.muted(context)),
        const SizedBox(width: Fx.s12),
        Expanded(
          child: Text(
            reading
                ? 'Reading the plate of this ticket. It shows here when it is done.'
                : pending
                    ? 'The plate of this ticket has not been read yet. "Look closer" finds it in the photos and reads it.'
                    : t.plateRead
                        ? 'The plate text came from the photos, not from a separate crop.'
                        : 'No plate crop was found in the photos read so far.',
            style: Fx.body(context),
          ),
        ),
      ]),
    );
  }

  Widget _candidateRow(BuildContext context, PlateCandidate cand, {required bool best}) {
    final color = switch (cand.tier) {
      'strong' => Fx.success,
      'fair' => Fx.warning,
      _ => Fx.muted(context),
    };
    return InkWell(
      borderRadius: BorderRadius.circular(Fx.radiusSm),
      onTap: () => setState(() => _field.text = cand.text),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 4, horizontal: 2),
        child: Row(children: [
          SizedBox(
            width: 104,
            child: Text(cand.text, overflow: TextOverflow.ellipsis, style: Fx.plate.copyWith(fontSize: 14, color: best ? Fx.success : null)),
          ),
          StatusPill(label: cand.tier, color: color, dense: true),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              '${cand.points.toStringAsFixed(1)} pts · ${cand.votes} read${cand.votes == 1 ? '' : 's'}'
              '${cand.sources.isEmpty ? '' : ' · ${cand.sources.map((s) => s == 'raw' ? 'as seen' : 'sharpened').join(' + ')}'}',
              style: Fx.caption(context),
              overflow: TextOverflow.ellipsis,
            ),
          ),
          if (best) const Icon(Icons.emoji_events_outlined, size: 16, color: Fx.success),
        ]),
      ),
    );
  }
}

class _CropCard extends StatelessWidget {
  const _CropCard({
    required this.crop,
    required this.media,
    required this.winner,
    required this.chosen,
    required this.onTap,
  });

  final PlateCrop crop;
  final ForensicMedia media;
  final bool winner;
  final bool chosen;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 216,
      child: FxCard(
        selected: chosen,
        padding: const EdgeInsets.all(Fx.s8),
        onTap: onTap,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            if (winner) const StatusPill(label: 'Winner', color: Fx.success, icon: Icons.emoji_events_outlined, dense: true),
            const Spacer(),
            if (chosen) const Icon(Icons.radio_button_checked, size: 16, color: Fx.accent),
          ]),
          const SizedBox(height: 6),
          _img(context, crop.file, 'Crop'),
          if (crop.enhanced != null) ...[
            const SizedBox(height: 4),
            _img(context, crop.enhanced!, 'Enhanced'),
          ],
          const SizedBox(height: 6),
          if (crop.reads.isNotEmpty)
            for (final r in crop.reads) _readRow(context, r)
          else ...[
            Row(children: [
              Expanded(
                child: Text(crop.hasRead ? crop.cleaned : '—',
                    overflow: TextOverflow.ellipsis, style: Fx.plate.copyWith(fontSize: 14)),
              ),
              if (crop.confidence != null)
                Text('${(crop.confidence! * 100).round()}%', style: Fx.caption(context)),
            ]),
            if (crop.raw.isNotEmpty && crop.raw != crop.cleaned)
              Text('raw: ${crop.raw}', maxLines: 1, overflow: TextOverflow.ellipsis, style: Fx.caption(context)),
          ],
          if (crop.t != null) Text('at ${formatVideoTime(crop.t)}', style: Fx.caption(context)),
        ]),
      ),
    );
  }

  Widget _readRow(BuildContext context, PlateRead r) => Padding(
        padding: const EdgeInsets.only(bottom: 2),
        child: Row(children: [
          SizedBox(width: 62, child: Text(r.sourceLabel, style: Fx.caption(context))),
          Expanded(
            child: Text(r.hasRead ? r.cleaned : '—', overflow: TextOverflow.ellipsis, style: Fx.plate.copyWith(fontSize: 13)),
          ),
          if (r.confidence != null) Text('${(r.confidence! * 100).round()}%', style: Fx.caption(context)),
        ]),
      );

  Widget _img(BuildContext context, String file, String label) => Container(
        height: 58,
        width: double.infinity,
        decoration: BoxDecoration(color: Colors.black, borderRadius: BorderRadius.circular(6)),
        child: FxImage(image: media.thumb(file, width: 400), fit: BoxFit.contain, radius: 6, errorLabel: label),
      );
}
