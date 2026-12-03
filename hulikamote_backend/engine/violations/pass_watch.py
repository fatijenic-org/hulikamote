"""
pass_watch.py - one vehicle (A) against one other vehicle (B): did A REALLY overtake B on B's right?

The pair is watched in B's own frame of reference: "along" is how far A is ahead of B (negative: behind) in the way B drives, "side" is how far
A is to B's right (negative: to its left). Both are counted in BOX WIDTHS of B, so the test is the same near the camera and far from it, and at
any speed of the feed. (The old test used pixels a second: a far vehicle never moved fast enough to be "driving", so only the near field was ever
judged.) A pass is believed only when ALL of this holds:

  1. the two paths are followed as ONE vehicle each (engine/track_continuity.py, engine/violations/run_mark.py). Whatever happened before
     either of them became "another vehicle" is forgotten, so a tracker number that jumps from one car to another is not a pass;
  2. both drive the same way (within SAME_WAY_DEG) and really move for most of the pass (A at least A_MOVING box widths a second, B at least
     B_MOVING: a vehicle that crawls is still overtaken, a parked or stopped one is not; box jitter is far below B_MOVING);
  3. A was clearly BEHIND B (at least MARGIN_W widths, for MIN_BEHIND pictures) and is now clearly AHEAD of it (at least MARGIN_W widths, for
     HOLD_SAMPLES pictures in a row): A is past B, not just edging ahead while the two run side by side. The pass may take up to KEEP_S seconds
     (a slow pass between two vehicles of nearly the same speed is still a pass);
  4. while the two were beside each other, A was on B's RIGHT (as B's driver sees it) for most of the time, between SIDE_MIN_W and SIDE_MAX_W
     widths away (nearer is the same lane, farther is another road). The side is the middle value of the whole time beside B, not one picture;
  5. B did not turn left during the pass (then passing on the right is legal).

A picture of A that is not new is ignored: nothing is counted twice. Pure functions and one small class; the rule is in overtaking_on_right.py.
"""
import math
from collections import namedtuple
from statistics import median

Pass = namedtuple("Pass", "t side behind_s")   # when A drew level, how far to B's right (B widths), how long it had been behind B

SAME_WAY_DEG = 35.0
LEFT_TURN_DEG = 20.0
A_MOVING = 0.25                   # the passing vehicle drives: at least this many box widths a second over the last HEAD_S
B_MOVING = 0.15                   # the vehicle that is passed moves: a crawl counts (about 3 km/h), a parked car's jitter (0.02) does not
HEAD_S = 1.0                      # the way a vehicle drives is read over this much of its path
MIN_HEAD_S = 0.4                  # ... which needs at least this much of it
MIN_HEAD_PX = 4.0                 # ... and this much travel
MARGIN_W = 0.9                    # behind / ahead: at least this many widths of B along its way
MIN_BEHIND = 2                    # pictures clearly behind before the pass (the margin is already wide)
HOLD_SAMPLES = 3                  # pictures in a row clearly ahead after it
HOLD_MIN_SPAN_S = 0.15
NEAR_W = 8.0                      # a pair is watched only while A is within this many widths of B (along and sideways)
BAND_W = 1.5                      # "beside each other": the along distance is within this many widths
SIDE_MIN_W, SIDE_MAX_W = 0.35, 3.2
RIGHT_SHARE = 0.8                 # share of the time beside each other that A must be on B's right
SAME_WAY_SHARE = 0.8
MOVING_SHARE = 0.7
KEEP_S = 14.0                     # the series of a pair is kept this long
MIN_SPAN_S = 0.8
MIN_SAMPLES = 6
MAX_GAP_S = 0.8                   # a longer silence between two pictures of the pair starts the series again
STALE_S = 0.5                     # B must have been seen this recently

_SAME_WAY_COS = math.cos(math.radians(SAME_WAY_DEG))
_LEFT_TURN_SIN = math.sin(math.radians(LEFT_TURN_DEG))

_Sample = namedtuple("_Sample", "t along side a_moving b_moving same_way")


def _window(path, t, seconds, start):
    """The samples of `path` ((t, x, y, w), oldest first) in [max(t - seconds, start), t], oldest first."""
    out = []
    for p in reversed(path):
        if p[0] > t + 1e-9:
            continue
        if p[0] < t - seconds or p[0] < start:
            break
        out.append(p)
    out.reverse()
    return out


def heading(path, t, start):
    """(unit direction, box widths a second) of the way a vehicle drives over the last HEAD_S of its current run; None when that cannot be told."""
    w = _window(path, t, HEAD_S, start)
    if len(w) < 2:
        return None
    first, last = w[0], w[-1]
    dt = last[0] - first[0]
    if dt < MIN_HEAD_S:
        return None
    dx, dy = last[1] - first[1], last[2] - first[2]
    d = math.hypot(dx, dy)
    if d < MIN_HEAD_PX:
        return None
    return (dx / d, dy / d), d / dt / max(last[3], 1.0)


def position_at(path, t):
    """(x, y, w) of `path` at time t (linear between two pictures), or None when t is after its last picture or before its first."""
    if not path or t > path[-1][0] + 1e-9 or t < path[0][0] - 1e-9:
        return None
    later = None
    for p in reversed(path):
        if p[0] <= t + 1e-9:
            if later is None or later[0] - p[0] < 1e-9:
                return (p[1], p[2], p[3])
            f = (t - p[0]) / (later[0] - p[0])
            return (p[1] + f * (later[1] - p[1]), p[2] + f * (later[2] - p[2]), p[3] + f * (later[3] - p[3]))
        later = p
    return None


def turned_left(path, since):
    """True when the vehicle's way swung to the LEFT by LEFT_TURN_DEG or more since time `since` (first half of that part of its path against
    the second half). Left as the driver sees it: counter-clockwise on the picture, which has y growing downward."""
    part = [p for p in path if p[0] >= since]
    if len(part) < 6:
        return False
    half = len(part) // 2
    width = max(part[-1][3], 1.0)

    def way(a, b):
        dx, dy = b[1] - a[1], b[2] - a[2]
        d = math.hypot(dx, dy)
        return (dx / d, dy / d) if d >= 0.4 * width else None
    first, second = way(part[0], part[half]), way(part[half], part[-1])
    return first is not None and second is not None and first[0] * second[1] - first[1] * second[0] <= -_LEFT_TURN_SIN


class PairWatch:
    """A's memory of B. Feed it every NEW picture of A with update(); it answers with a Pass when A has really overtaken B on B's right."""

    def __init__(self):
        self.series: list = []         # _Sample, oldest first
        self.last_t = None
        self.done = False

    def reset(self) -> None:
        self.series = []

    def update(self, a_path, b_path, a_from, b_from):
        """`a_path`, `b_path`: the ledgers' paths ((t, x, y, w), oldest first, A's newest picture last). `a_from`, `b_from`: when the current
        continuous run of each began (run_mark.run_start)."""
        if self.done or not a_path or not b_path:
            return None
        t = a_path[-1][0]
        if self.last_t is not None and t <= self.last_t:
            return None
        self.last_t = t
        start = max(a_from, b_from)
        b_here = position_at(b_path, t) if b_path[-1][0] >= t - STALE_S else None
        if b_here is None:                                       # B was not seen in this picture
            if self.series and t - self.series[-1].t > MAX_GAP_S:
                self.reset()
            return None
        ha, hb = heading(a_path, t, a_from), heading(b_path, t, b_from)
        if ha is None or hb is None:                             # one of them stands still: there is no "way" to pass along
            if self.series and t - self.series[-1].t > MAX_GAP_S:
                self.reset()
            return None
        ax, ay = a_path[-1][1], a_path[-1][2]
        bx, by, bw = b_here
        bw = max(bw, 1.0)
        way = hb[0]
        right = (-way[1], way[0])                                # the driver's right, in picture coordinates (y grows downward)
        rel = (ax - bx, ay - by)
        along = (rel[0] * way[0] + rel[1] * way[1]) / bw
        side = (rel[0] * right[0] + rel[1] * right[1]) / bw
        if abs(along) > NEAR_W or abs(side) > NEAR_W:            # far apart: nothing to watch
            self.reset()
            return None
        if self.series and t - self.series[-1].t > MAX_GAP_S:
            self.reset()
        same_way = ha[0][0] * way[0] + ha[0][1] * way[1] >= _SAME_WAY_COS
        self.series.append(_Sample(t, along, side, ha[1] >= A_MOVING, hb[1] >= B_MOVING, same_way))
        cut = max(t - KEEP_S, start)
        while self.series and self.series[0].t < cut:
            self.series.pop(0)
        found = self._passed(b_path)
        if found is not None:
            self.done = True
        return found

    def _passed(self, b_path):
        s = self.series
        if len(s) < MIN_SAMPLES or s[-1].t - s[0].t < MIN_SPAN_S:
            return None
        tail = s[-HOLD_SAMPLES:]
        if any(x.along < MARGIN_W for x in tail) or tail[-1].t - tail[0].t < HOLD_MIN_SPAN_S:
            return None                                          # not clearly ahead (yet)
        behind = [i for i, x in enumerate(s) if x.along <= -MARGIN_W]
        if len(behind) < MIN_BEHIND:
            return None                                          # it was never clearly behind: it did not come from behind
        run = s[behind[0]:]
        k = max(i for i, x in enumerate(run) if x.along <= 0)    # the last picture before A was level with B
        if k + 1 >= len(run):
            return None
        s0, s1 = run[k], run[k + 1]
        f = 0.0 if s1.along == s0.along else -s0.along / (s1.along - s0.along)
        level_side = s0.side + f * (s1.side - s0.side)
        level_t = s0.t + f * (s1.t - s0.t)
        band = [x for x in run if abs(x.along) <= BAND_W] or [s0, s1]
        side = median(x.side for x in band)
        if not (SIDE_MIN_W <= side <= SIDE_MAX_W and SIDE_MIN_W <= level_side <= SIDE_MAX_W):
            return None                                          # not on B's right, or the same lane, or another road
        if sum(1 for x in band if x.side > 0) < RIGHT_SHARE * len(band):
            return None
        n = len(run)
        if sum(1 for x in run if x.same_way) < SAME_WAY_SHARE * n:
            return None
        if sum(1 for x in run if x.a_moving) < MOVING_SHARE * n or sum(1 for x in run if x.b_moving) < MOVING_SHARE * n:
            return None
        if turned_left(b_path, run[0].t):
            return None                                          # B was turning left: passing it on the right is legal
        return Pass(level_t, side, level_t - run[0].t)
