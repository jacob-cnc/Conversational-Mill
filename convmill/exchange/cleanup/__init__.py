"""DXF cleanup steps reused from jacob-cnc/DXF-Tooling (c779a7f).

Stdlib only; ``exchange/dxf.py`` calls them before chaining:

* ``arcfit``  - SPLINE to a G1 chain of true arcs and lines (biarc fitting).
* ``overlap`` - merge collinear overlapping lines and drop stacked duplicate
  arcs, so duplicates stop showing up as branches.

Jacob cleared reuse of DXF-Tooling code on 2026-12-17.
"""
