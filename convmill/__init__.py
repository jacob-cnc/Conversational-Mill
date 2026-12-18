"""Conversational Mill: standalone 2.5D conversational milling CAM.

The package is layered. Everything except ``convmill.gui`` runs headless and
imports neither Qt nor LinuxCNC:

    core        records, units, schema, persistence, digests
    geometry    analytic shapes, offsets and point patterns
    tools       tool table reading and the explicit tool field contract
    operations  typed machining intent (no motion, no post syntax)
    planning    scheduling and strategies that turn intent into moves
    posts       controller encoding (LinuxCNC first)
    validation  findings and approvals shared by every client
    profiles    machine profiles (protected factory + user copies)
    app         the application service the GUI and CLI both drive
    gui         PyQt5 workspace
"""

__version__ = "0.1.0"
APP_NAME = "Conversational Mill"
