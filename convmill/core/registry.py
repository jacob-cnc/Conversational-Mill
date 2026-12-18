"""Kind registries for features and operations.

Feature kinds live in ``convmill.geometry.features`` and operation kinds in
``convmill.operations``. Each module registers its parameter record here, so
the core job model can load any kind without importing those packages at
module import time. Unknown kinds load as opaque data and survive a save.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Optional

_FEATURES: dict = {}
_OPERATIONS: dict = {}
_LOADED = False


@dataclass(frozen=True)
class OpKind:
    kind: str
    params: type
    label: str
    category: str              # "machining" | "event"
    feature_kinds: tuple = ()  # feature kinds this operation can reference
    needs_tool: bool = True


@dataclass(frozen=True)
class FeatureKind:
    kind: str
    params: type
    label: str
    role: str                  # "points" | "region" | "path"


def register_feature(kind: str, params: type, label: str, role: str) -> None:
    _FEATURES[kind] = FeatureKind(kind, params, label, role)


def register_operation(kind: str, params: type, label: str, category: str = "machining",
                       feature_kinds: tuple = (), needs_tool: bool = True) -> None:
    _OPERATIONS[kind] = OpKind(kind, params, label, category, tuple(feature_kinds), needs_tool)


def _ensure() -> None:
    global _LOADED
    if not _LOADED:
        _LOADED = True
        importlib.import_module("convmill.geometry.features")
        importlib.import_module("convmill.operations")


def feature_kind(kind: str) -> Optional[FeatureKind]:
    _ensure()
    return _FEATURES.get(kind)


def operation_kind(kind: str) -> Optional[OpKind]:
    _ensure()
    return _OPERATIONS.get(kind)


def feature_kinds() -> list:
    _ensure()
    return list(_FEATURES.values())


def operation_kinds() -> list:
    _ensure()
    return list(_OPERATIONS.values())
