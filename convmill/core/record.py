"""Small declarative record base used by every persisted model class.

A record is a dataclass whose fields carry optional metadata describing how
the field is edited (label, unit kind, choices). The same metadata drives JSON
round-trips and the GUI's generated forms, so a new parameter is declared in
one place.

Unknown keys found while loading are kept in ``extra`` and written back on
save, so a newer file opened by an older build loses nothing it did not
understand.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any, Callable, ClassVar, Optional

# Unit kinds understood by core.units and the GUI.
LENGTH, FEED, RPM, ANGLE, COUNT, TIME, PERCENT, TEXT, CHOICE, BOOL, NONE = (
    "length", "feed", "rpm", "angle", "count", "time", "percent", "text",
    "choice", "bool", "none")


def fld(default: Any = None, *, label: str = "", unit: str = NONE,
        choices: Optional[tuple] = None, help: str = "", record: Any = None,
        many: bool = False, form: bool = True, factory: Optional[Callable] = None,
        minimum: Optional[float] = None):
    """A record field.

    ``record`` names a nested Record class (``many`` for a list of them).
    ``form=False`` keeps a field out of generated parameter forms.
    ``minimum`` is an inclusive lower bound the form and validation enforce.
    """
    meta = {"label": label, "unit": unit, "choices": choices, "help": help,
            "record": record, "many": many, "form": form, "minimum": minimum}
    if factory is not None:
        return field(default_factory=factory, metadata=meta)
    if isinstance(default, (list, dict, set)):
        return field(default_factory=lambda d=default: type(d)(d), metadata=meta)
    return field(default=default, metadata=meta)


@dataclass
class Record:
    """Base class. Subclasses are dataclasses declared with ``fld``."""

    extra: dict = field(default_factory=dict, repr=False, compare=False, kw_only=True,
                        metadata={"form": False, "internal": True})

    # Subclasses may name a polymorphic slot: {"params": resolver}. The
    # resolver maps the parent record to the nested class.
    polymorphic: ClassVar[dict] = {}

    @classmethod
    def form_fields(cls) -> list:
        return [f for f in dataclasses.fields(cls)
                if f.metadata.get("form", True) and not f.metadata.get("internal")]

    def to_dict(self) -> dict:
        out = {}
        for f in dataclasses.fields(self):
            if f.metadata.get("internal"):
                continue
            out[f.name] = _dump(getattr(self, f.name))
        for k, v in self.extra.items():
            out.setdefault(k, v)
        return out

    @classmethod
    def from_dict(cls, data: dict, parent: Any = None):
        if not isinstance(data, dict):
            raise TypeError(f"{cls.__name__} expects an object, got {type(data).__name__}")
        known = {}
        names = {f.name: f for f in dataclasses.fields(cls) if not f.metadata.get("internal")}
        resolvers = cls.polymorphic
        deferred = {}
        for name, f in names.items():
            if name not in data:
                continue
            raw = data[name]
            if name in resolvers:
                deferred[name] = raw
                continue
            known[name] = _load(f, raw)
        obj = cls(**known)
        for name, raw in deferred.items():
            sub = resolvers[name](obj)
            setattr(obj, name, sub.from_dict(raw or {}) if sub else _Opaque(raw))
        obj.extra = {k: v for k, v in data.items() if k not in names}
        return obj

    def clone(self):
        return type(self).from_dict(self.to_dict())


class _Opaque(dict):
    """Data for a record kind this build does not know. Preserved verbatim."""

    def to_dict(self) -> dict:
        return dict(self)


def _dump(value):
    if isinstance(value, (Record, _Opaque)):
        return value.to_dict()
    if isinstance(value, (list, tuple)):
        return [_dump(v) for v in value]
    if isinstance(value, dict):
        return {k: _dump(v) for k, v in value.items()}
    return value


def _load(f, raw):
    rec = f.metadata.get("record")
    if rec is None or raw is None:
        if isinstance(raw, list) and f.metadata.get("unit") == NONE:
            return [list(v) if isinstance(v, list) else v for v in raw]
        return raw
    if f.metadata.get("many"):
        return [rec.from_dict(item) for item in raw]
    return rec.from_dict(raw)
