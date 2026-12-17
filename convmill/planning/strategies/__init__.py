"""Strategy adapters: one function per operation kind, ``plan(ctx) -> moves``.

A strategy starts with the tool somewhere at or above the job clearance and
ends at the operation's retract height. It raises ``PlanError`` rather than
silently relocating an entry or skipping geometry.
"""

from convmill.planning.strategies import (chamfer, drill, engrave, face, pocket, profile,
                                          thread)

STRATEGIES = {
    "drill": drill.plan,
    "pocket": pocket.plan,
    "profile": profile.plan,
    "face": face.plan,
    "thread_mill": thread.plan,
    "chamfer": chamfer.plan,
    "engrave": engrave.plan,
}
