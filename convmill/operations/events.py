"""Manual events and named custom blocks (postprocessor.md).

Events are operations in the tree. Mandatory pauses and custom blocks are
sequencing barriers by default: tool grouping never moves work across them.
Custom G-code is kept verbatim and never converted between units.
"""

from __future__ import annotations

from dataclasses import dataclass

from convmill.core.record import BOOL, CHOICE, TEXT, Record, fld
from convmill.core.registry import register_operation

FREQUENCIES = ("program", "placement")
BLOCK_UNITS = ("unspecified", "inch", "mm", "unit_independent")


@dataclass
class CommentParams(Record):
    text: str = fld("", label="Comment", unit=TEXT)
    frequency: str = fld("placement", label="Emit once per", unit=CHOICE, choices=FREQUENCIES)
    barrier: bool = fld(False, label="Sequencing barrier", unit=BOOL)


@dataclass
class PauseParams(Record):
    message: str = fld("", label="Operator message", unit=TEXT)
    frequency: str = fld("placement", label="Emit once per", unit=CHOICE, choices=FREQUENCIES)
    barrier: bool = fld(True, label="Sequencing barrier", unit=BOOL)


@dataclass
class OptionalStopParams(Record):
    message: str = fld("", label="Operator message", unit=TEXT)
    frequency: str = fld("placement", label="Emit once per", unit=CHOICE, choices=FREQUENCIES)
    barrier: bool = fld(False, label="Sequencing barrier", unit=BOOL)


@dataclass
class CustomBlockParams(Record):
    text: str = fld("", label="G-code", unit=TEXT)
    units: str = fld("unspecified", label="Block units", unit=CHOICE, choices=BLOCK_UNITS)
    frequency: str = fld("placement", label="Emit once per", unit=CHOICE, choices=FREQUENCIES)
    barrier: bool = fld(True, label="Sequencing barrier", unit=BOOL)


register_operation("comment", CommentParams, "Comment", category="event", needs_tool=False)
register_operation("pause", PauseParams, "Pause (M0)", category="event", needs_tool=False)
register_operation("optional_stop", OptionalStopParams, "Optional stop (M1)",
                   category="event", needs_tool=False)
register_operation("custom_block", CustomBlockParams, "Custom block", category="event",
                   needs_tool=False)
