"""Duplicate and overlap cleanup before chaining.

Ported from jacob-cnc/DXF-Tooling ``dxfclean/core.py`` at c779a7f
(``merge_overlapping_lines`` and ``dedupe_arcs``). Changes from the source:

* each segment carries a ``tags`` list (the DXF entity handles it came
  from); a merged run carries the tags of every member it absorbed;
* arcs are this package's ``Arc`` (centre, radius, start angle, signed
  sweep) instead of (cx, cy, r, start_deg, end_deg);
* tolerances are passed in (inch, after the import transform).

Behaviour kept from the source: only collinear segments on the same layer
merge, and only when two of them share a stretch of positive length;
abutting pieces and real gaps are left exactly as they were. Arcs are
duplicates only when centre, radius, start and end all match (the same
curve traced either way).
"""

from __future__ import annotations

import math

from convmill.geometry.path import Arc, Line

MERGE_DIST = 1e-6       # inch: max perpendicular offset to be "collinear"
MERGE_ANG = 1e-6        # max |sin(angle)| between unit directions
_MERGE_LEN2 = MERGE_DIST * MERGE_DIST


def merge_overlapping_lines(lines, layers, tags):
    """Merge collinear, overlapping lines into their union.

    ``lines``: list of Line; ``layers`` and ``tags`` are parallel lists.
    Returns (lines, layers, tags, merged_count).
    """
    n = len(lines)
    if n < 2:
        return list(lines), list(layers), [list(t) for t in tags], 0

    info = []
    for s in lines:
        dx, dy = s.x1 - s.x0, s.y1 - s.y0
        l2 = dx * dx + dy * dy
        if l2 <= _MERGE_LEN2:
            info.append(None)            # degenerate: left untouched
            continue
        length = math.sqrt(l2)
        info.append((s.x0, s.y0, dx / length, dy / length))

    def collinear(i, j):
        if info[i] is None or info[j] is None or layers[i] != layers[j]:
            return False
        ax, ay, ux, uy = info[i]
        bx, by, vx, vy = info[j]
        if abs(ux * vy - uy * vx) > MERGE_ANG:     # not parallel
            return False
        wx, wy = bx - ax, by - ay
        return abs(wx * -uy + wy * ux) <= MERGE_DIST   # and coincident

    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    # Bucket by layer and rounded direction so the pair test is not O(n^2)
    # over the whole drawing (DXF-Tooling compares every pair).
    buckets: dict = {}
    for i, inf in enumerate(info):
        if inf is None:
            continue
        ux, uy = inf[2], inf[3]
        if ux < 0 or (ux == 0 and uy < 0):
            ux, uy = -ux, -uy
        ang = round(math.degrees(math.atan2(uy, ux)) % 180, 3) % 180
        for key in ((layers[i], ang), (layers[i], round((ang + 0.001) % 180, 3)),
                    (layers[i], round((ang - 0.001) % 180, 3))):
            buckets.setdefault(key, set()).add(i)
    for members in buckets.values():
        ms = sorted(members)
        for a in range(len(ms)):
            for b in range(a + 1, len(ms)):
                i, j = ms[a], ms[b]
                if find(i) != find(j) and collinear(i, j):
                    parent[find(i)] = find(j)

    groups: dict = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    out_l, out_layers, out_tags = [], [], []
    merged = 0
    for members in groups.values():
        real = [m for m in members if info[m] is not None]
        if len(real) <= 1:
            for m in members:
                out_l.append(lines[m]); out_layers.append(layers[m]); out_tags.append(list(tags[m]))
            continue
        ax, ay, ux, uy = info[real[0]]
        layer = layers[real[0]]
        spans = []
        for m in real:
            s = lines[m]
            t0 = (s.x0 - ax) * ux + (s.y0 - ay) * uy
            t1 = (s.x1 - ax) * ux + (s.y1 - ay) * uy
            spans.append((min(t0, t1), max(t0, t1), m))
        spans.sort()
        overlap = any(min(spans[a][1], spans[b][1]) - max(spans[a][0], spans[b][0]) > MERGE_DIST
                      for a in range(len(spans)) for b in range(a + 1, len(spans))
                      if spans[b][0] < spans[a][1] - MERGE_DIST)
        if not overlap:                  # abutting or gapped: keep exactly as is
            for m in real:
                out_l.append(lines[m]); out_layers.append(layer); out_tags.append(list(tags[m]))
            continue
        runs = []
        lo, hi, who = spans[0][0], spans[0][1], [spans[0][2]]
        for s_lo, s_hi, m in spans[1:]:
            if s_lo <= hi + MERGE_DIST:
                hi = max(hi, s_hi)
                who.append(m)
            else:
                runs.append((lo, hi, who))
                lo, hi, who = s_lo, s_hi, [m]
        runs.append((lo, hi, who))
        for lo, hi, who in runs:
            out_l.append(Line(ax + ux * lo, ay + uy * lo, ax + ux * hi, ay + uy * hi))
            out_layers.append(layer)
            out_tags.append([t for m in who for t in tags[m]])
        merged += max(0, len(real) - len(runs))
    return out_l, out_layers, out_tags, merged


def _same_point(p, q, tol):
    return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol


def dedupe_arcs(arcs, layers, tags, tol):
    """Drop stacked duplicate arcs on the same layer, keeping one of each.

    A duplicate makes the shared vertex degree 4, which chaining reads as a
    branch. Two arcs match when centre and radius agree within ``tol`` and
    they cover the same sweep (same ends, either direction, same side).
    Returns (arcs, layers, tags, removed).
    """
    kept, k_layers, k_tags = [], [], []
    removed = 0
    for a, layer, tg in zip(arcs, layers, tags):
        dup = None
        for i, k in enumerate(kept):
            if k_layers[i] != layer or abs(a.r - k.r) > tol or \
                    abs(a.cx - k.cx) > tol or abs(a.cy - k.cy) > tol:
                continue
            ccw_a = a if a.sweep > 0 else a.reversed()
            ccw_k = k if k.sweep > 0 else k.reversed()
            if _same_point(ccw_a.start, ccw_k.start, tol) and \
                    _same_point(ccw_a.end, ccw_k.end, tol) and \
                    abs(abs(a.sweep) - abs(k.sweep)) < 1e-6:
                dup = i
                break
        if dup is None:
            kept.append(a); k_layers.append(layer); k_tags.append(list(tg))
        else:
            k_tags[dup] += list(tg)
            removed += 1
    return kept, k_layers, k_tags, removed
