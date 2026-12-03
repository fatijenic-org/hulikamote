import 'dart:ui';

/// A road marking of the live setup as the zone editors see it (the editors live in the Forensic feature and know nothing of the live
/// setup): its shape in the 1920x1080 reference space, to be drawn behind the zones and to put a sign on.
class MarkingShape {
  const MarkingShape({required this.id, required this.kind, required this.label, required this.polygon, this.laneType, this.flow});

  final String id;
  final String kind; // lane | road | crosswalk | sidewalk
  final String label; // "Lane 1 · Bus lane"
  final List<Offset> polygon;
  final String? laneType; // a lane's type: a key of LaneSigns (the sign that says it)
  final String? flow; // in = traffic comes toward the camera, out = goes away, null = not said

  /// A good spot for a sign: the middle of the shape (the lane's own middle when that is inside it).
  Offset get anchor {
    if (polygon.isEmpty) return Offset.zero;
    final mean = polygon.fold<Offset>(Offset.zero, (a, b) => a + b) / polygon.length.toDouble();
    if (_inside(mean)) return mean;
    // a bent lane: the middle of its longest edge's pull towards the inside
    var best = polygon.first;
    var bestLen = -1.0;
    for (var i = 0; i < polygon.length; i++) {
      final a = polygon[i], b = polygon[(i + 1) % polygon.length];
      final len = (b - a).distance;
      final mid = (a + b) / 2;
      final toward = mid + (mean - mid) * 0.05;
      if (len > bestLen && _inside(toward)) {
        bestLen = len;
        best = toward;
      }
    }
    return best;
  }

  /// How far [p] is from the shape (0 when it is inside), in the same units as the points.
  double distanceTo(Offset p) {
    if (polygon.length < 3) return double.infinity;
    if (_inside(p)) return 0;
    var best = double.infinity;
    for (var i = 0; i < polygon.length; i++) {
      final a = polygon[i], b = polygon[(i + 1) % polygon.length];
      final ab = b - a;
      final len2 = ab.dx * ab.dx + ab.dy * ab.dy;
      final t = len2 == 0 ? 0.0 : (((p - a).dx * ab.dx + (p - a).dy * ab.dy) / len2).clamp(0.0, 1.0);
      final d = (p - (a + ab * t)).distance;
      if (d < best) best = d;
    }
    return best;
  }

  bool _inside(Offset p) {
    var inside = false;
    for (var i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
      final a = polygon[i], b = polygon[j];
      if ((a.dy > p.dy) != (b.dy > p.dy) && p.dx < (b.dx - a.dx) * (p.dy - a.dy) / (b.dy - a.dy) + a.dx) inside = !inside;
    }
    return inside;
  }
}

/// The road a sign at [at] (1920x1080 reference space) most likely applies to: the road it stands in, else the nearest one (a sign stands
/// beside its road). [sure] is false when two roads are about as near (a sign between two roads) or none is near: the operator is then asked.
/// When it is not clear, the flow breaks the tie: a sign whose plate shows to the camera (`facing` front) is read by traffic that drives
/// AWAY from the camera (outgoing); a sign seen from behind (`facing` back) is read by traffic that comes toward it (incoming).
({MarkingShape road, bool sure})? guessRoad(Offset at, List<MarkingShape> roads, {String? facing}) {
  if (roads.isEmpty) return null;
  final ranked = [for (final r in roads) (road: r, d: r.distanceTo(at))]..sort((a, b) => a.d.compareTo(b.d));
  final best = ranked.first;
  if (best.d.isInfinite) return null;
  var pick = best.road;
  var sure = true;
  if (ranked.length > 1) {
    final second = ranked[1];
    final close = best.d == 0 ? second.d == 0 : second.d < best.d * 1.6 + 40;
    if (close) {
      sure = false;
      final want = facing == 'back' ? 'in' : 'out';
      final byFlow = [best.road, second.road].where((r) => r.flow == want).toList();
      if (byFlow.length == 1) {
        pick = byFlow.first;
        sure = facing != null;                  // the facing is known (a found sign): the flow settles it
      }
    }
  }
  if (best.d > 600) sure = false;               // far from every road
  return (road: pick, sure: sure);
}
