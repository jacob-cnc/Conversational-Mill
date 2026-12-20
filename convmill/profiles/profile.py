"""Machine profiles (machine-profiles.md).

Factory profiles ship inside the package and are read-only. Duplicating one
creates an independent profile with a new identity in the user data folder.
Controller encoding lives in the post; a profile only selects the post and
its validated presentation preferences, so several machines can share one.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional

from convmill.core.ids import new_id
from convmill.core.record import BOOL, COUNT, FEED, LENGTH, RPM, TEXT, TIME, Record, fld

FACTORY_DIR = os.path.join(os.path.dirname(__file__), "factory")


@dataclass
class Travel(Record):
    x_min: float = fld(0.0, label="X min", unit=LENGTH)
    x_max: float = fld(0.0, label="X max", unit=LENGTH)
    y_min: float = fld(0.0, label="Y min", unit=LENGTH)
    y_max: float = fld(0.0, label="Y max", unit=LENGTH)
    z_min: float = fld(0.0, label="Z min", unit=LENGTH)
    z_max: float = fld(0.0, label="Z max", unit=LENGTH)


@dataclass
class OutputPrefs(Record):
    header: bool = fld(True, label="Full header", unit=BOOL)
    tool_list: bool = fld(True, label="Tool list", unit=BOOL)
    tool_records: bool = fld(True, label="Structured tool lines (CAM_TOOL_V1)", unit=BOOL,
                             help="One machine-readable comment per tool after the tool "
                                  "list, for the mill GUI to compare with its tool table. "
                                  "Advisory only: nothing gates on them")
    operation_comments: bool = fld(True, label="Toolpath comments", unit=BOOL)
    runtime_estimate: bool = fld(True, label="Runtime estimate", unit=BOOL)
    line_numbers: bool = fld(False, label="Line numbers (N10, N20...)", unit=BOOL)
    native_cycles: bool = fld(True, label="Use native drilling cycles", unit=BOOL)
    subroutines: bool = fld(False, label="Linear/grid patterns as subroutines", unit=BOOL,
                            help="o-word sub called once per instance with its X/Y shift "
                                 "(#1, #2). Passes LinuxCNC 2.9.10 SIM with the mill GUI "
                                 "(0d622b3). Off (default, Q8): every instance written out.")
    decimals_inch: int = fld(4, label="Inch decimals", unit=COUNT, minimum=4)   # LinuxCNC: fewer risks arc radius errors
    decimals_mm: int = fld(3, label="Metric decimals", unit=COUNT, minimum=3)


@dataclass
class MachineProfile(Record):
    id: str = fld("", form=False)
    revision: int = fld(1, form=False)
    protected: bool = fld(False, form=False)
    name: str = fld("", label="Name", unit=TEXT)
    model: str = fld("", label="Model", unit=TEXT)
    controller: str = fld("linuxcnc", form=False)
    machine_id: str = fld("", form=False)     # the mill GUI's snapshot machine_id (link)
    post: str = fld("linuxcnc", form=False)
    machine_units: str = fld("inch", form=False)
    travel: Travel = fld(factory=Travel, record=Travel, form=False)
    max_feed: float = fld(39.0, label="Max feed", unit=FEED, minimum=0)
    rapid_feed: float = fld(39.0, label="Rapid rate", unit=FEED, minimum=0)
    spindle_min: float = fld(0.0, label="Spindle min", unit=RPM, minimum=0)
    spindle_max: float = fld(24000.0, label="Spindle max", unit=RPM, minimum=0)
    spindle_spinup: float = fld(0.0, label="Spindle spin-up dwell", unit=TIME, minimum=0,
                                help="Seconds to wait after M3 before cutting, for a "
                                     "spindle without at-speed feedback. A speed change "
                                     "waits in proportion (at least half a second)")
    spindle_reverse: bool = fld(False, label="Spindle reverse (M4)", unit=BOOL)
    tool_change: str = fld("manual", form=False)       # manual M6 with operator prompt
    tool_change_z: str = fld("G53 G0 Z0", label="Tool change retract", unit=TEXT)
    capabilities: list = fld(factory=list, form=False)
    work_offsets: list = fld(factory=list, form=False)
    output: OutputPrefs = fld(factory=OutputPrefs, record=OutputPrefs, form=False)
    notes: str = fld("", label="Notes", unit=TEXT)

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    def identity(self) -> dict:
        return {"id": self.id, "revision": self.revision, "name": self.name, "post": self.post,
                "machine_id": self.machine_id}

    def duplicate(self, name: Optional[str] = None) -> "MachineProfile":
        copy = MachineProfile.from_dict(self.to_dict())
        copy.id, copy.revision, copy.protected = new_id("profile"), 1, False
        copy.name = name or f"{self.name} (copy)"
        copy.extra["derived_from"] = self.identity()
        return copy


class ProfileStore:
    """Factory profiles plus user profiles in ``user_dir`` (may be None)."""

    def __init__(self, user_dir: Optional[str] = None):
        self.user_dir = user_dir
        self.profiles: dict = {}
        self.reload()

    def reload(self) -> None:
        self.profiles = {}
        for path in sorted(_json_files(FACTORY_DIR)):
            p = _read(path)
            p.protected = True
            self.profiles[p.id] = p
        if self.user_dir:
            for path in sorted(_json_files(self.user_dir)):
                try:
                    p = _read(path)
                except (OSError, ValueError, TypeError):
                    continue
                if p.id in self.profiles and self.profiles[p.id].protected:
                    continue            # an import can never replace a factory profile
                p.protected = False
                self.profiles[p.id] = p

    def get(self, pid: str) -> Optional[MachineProfile]:
        return self.profiles.get(pid)

    def all(self) -> list:
        return list(self.profiles.values())

    def default(self) -> MachineProfile:
        return self.profiles.get("factory-3040-linuxcnc") or next(iter(self.profiles.values()))

    def save(self, profile: MachineProfile) -> str:
        if profile.protected:
            raise PermissionError("factory profiles are read-only; duplicate it first")
        if not self.user_dir:
            raise OSError("no user profile folder configured")
        os.makedirs(self.user_dir, exist_ok=True)
        path = os.path.join(self.user_dir, f"{profile.id}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(profile.to_dict(), fh, indent=2)
        self.profiles[profile.id] = profile
        return path


def _json_files(folder: str):
    if not folder or not os.path.isdir(folder):
        return []
    return [os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".json")]


def _read(path: str) -> MachineProfile:
    with open(path, encoding="utf-8") as fh:
        return MachineProfile.from_dict(json.load(fh))
