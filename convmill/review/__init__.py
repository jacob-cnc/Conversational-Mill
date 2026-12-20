"""Offline review and hand editing of posted programs (no Qt).

``ngc.read`` interprets the subset of LinuxCNC G-code this CAM posts (and
the usual hand edits to it) into drawable motion, per-line, with findings a
reviewer should look at. ``ngc.changes`` lists what an edited copy changed
against the generated program. The GUI window is gui/program_review.py.

This is a reviewer's aid, not LinuxCNC: the mill's own interpreter (SIM or
the Edit tab on the controller) stays the authority on what runs.
"""
