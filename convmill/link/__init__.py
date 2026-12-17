"""Live link between Conversational Mill (CAM) and the mill GUI (C1, C2).

Standard library only and free of other convmill imports, so the mill GUI
vendors this folder as the pinned contract package (review-decisions.md,
"Shared components"): ``protocol`` (messages), ``transport`` (framing,
endpoint file, authentication), ``peer`` (a connection with a reader
thread; the CAM client and the mill server). ``testmill`` stands in for the
mill GUI in tests and demos.

The mill GUI is the only machine client. Nothing here loads, starts or
replaces a program: CAM offers an output to Edit, the mill rechecks it and
answers with what it actually accepted or why it refused (A8).
"""

from convmill.link.protocol import KINDS, PROTOCOL, VERSION, ProtocolError, message, validate

__all__ = ["KINDS", "PROTOCOL", "VERSION", "ProtocolError", "message", "validate"]
