"""Findings (A6): information, warning, approval and error.

An approval explains a questionable but valid choice. Accepting it stores the
digest of the inputs that decided it; any change to those inputs makes the
acceptance stale and the approval is asked again.
"""

from __future__ import annotations

from dataclasses import dataclass, field

INFO, WARNING, APPROVAL, ERROR = "info", "warning", "approval", "error"
ORDER = {ERROR: 0, APPROVAL: 1, WARNING: 2, INFO: 3}


@dataclass
class Finding:
    severity: str
    code: str
    message: str
    subject: str = "job"            # operation id, feature id or "job"
    inputs: str = ""                # digest deciding an approval
    accepted: bool = False
    related: list = field(default_factory=list)

    @property
    def blocking(self) -> bool:
        return self.severity == ERROR or (self.severity == APPROVAL and not self.accepted)

    def as_dict(self) -> dict:
        return {"severity": self.severity, "code": self.code, "message": self.message,
                "subject": self.subject, "inputs": self.inputs, "accepted": self.accepted}


def sort(findings: list) -> list:
    return sorted(findings, key=lambda f: (ORDER[f.severity], f.subject, f.code))
