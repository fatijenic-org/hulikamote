import 'package:flutter/material.dart';

import '../../data/object_previews.dart';
import '../../domain/lane_signs.dart';
import 'fx.dart';

/// One choice in a list of signs: the sign's picture on top, its name below. Tapping it picks the sign (the editor then lets the next click
/// on the picture place it). [preview] is the backend's own drawing of the sign (what the photos will show); until it arrives [fallback]
/// or a plain icon stands in.
class SignTile extends StatelessWidget {
  const SignTile({super.key, required this.label, required this.selected, required this.onTap, this.preview, this.fallback, this.hint});

  final String label;
  final bool selected;
  final VoidCallback onTap;
  final ObjectPreview? preview;
  final Widget? fallback;
  final String? hint;

  @override
  Widget build(BuildContext context) {
    final image = preview?.image;
    return Tooltip(
      message: hint ?? label,
      child: InkWell(
        borderRadius: BorderRadius.circular(Fx.radiusSm),
        onTap: onTap,
        child: Container(
          width: 104,
          padding: const EdgeInsets.fromLTRB(6, 6, 6, 6),
          decoration: BoxDecoration(
            color: selected ? Fx.accent.withValues(alpha: 0.12) : Fx.raised(context),
            borderRadius: BorderRadius.circular(Fx.radiusSm),
            border: Border.all(color: selected ? Fx.accent : Fx.border(context), width: selected ? 2 : 1),
          ),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            SizedBox(
              height: 64,
              width: double.infinity,
              child: Center(
                child: image != null
                    ? RawImage(image: image, fit: BoxFit.contain, filterQuality: FilterQuality.medium)
                    : (fallback ?? Icon(Icons.signpost_outlined, size: 30, color: Fx.muted(context))),
              ),
            ),
            const SizedBox(height: 4),
            Text(
              label,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              textAlign: TextAlign.center,
              style: Fx.caption(context).copyWith(fontWeight: selected ? FontWeight.w700 : FontWeight.w500),
            ),
          ]),
        ),
      ),
    );
  }
}

/// The face of a lane sign, drawn like a road sign: blue with white words when it names who may use the lane, white with a red frame and
/// red words when it bans a kind of vehicle ("NO TRUCKS").
class LaneSignFace extends StatelessWidget {
  const LaneSignFace(this.sign, {super.key});

  final LaneSign sign;

  @override
  Widget build(BuildContext context) {
    final bans = sign.line1 == 'NO';
    final ink = bans ? const Color(0xFFD32F2F) : Colors.white;
    final style = TextStyle(color: ink, fontSize: 10, fontWeight: FontWeight.w800, height: 1.1);
    return Container(
      width: 74,
      height: 52,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: bans ? Colors.white : const Color(0xFF1565C0),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: bans ? const Color(0xFFD32F2F) : Colors.white, width: bans ? 3 : 2),
        boxShadow: const [BoxShadow(color: Colors.black26, blurRadius: 3)],
      ),
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        FittedBox(fit: BoxFit.scaleDown, child: Text(sign.line1, style: style)),
        FittedBox(fit: BoxFit.scaleDown, child: Text(sign.line2, style: style)),
      ]),
    );
  }
}
