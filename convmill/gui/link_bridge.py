"""Qt side of the live link: moves the CamClient's thread callbacks onto
the GUI thread as signals (queued connections)."""

from __future__ import annotations

from PyQt5.QtCore import QObject, pyqtSignal

from convmill import __version__
from convmill.link.peer import CamClient


class LinkBridge(QObject):
    message = pyqtSignal(dict)
    state = pyqtSignal(str, str)          # "connected"/"offline", detail

    def __init__(self, parent=None, endpoint=None):
        super().__init__(parent)
        self.client = CamClient(__version__, self.message.emit, self.state.emit, endpoint)

    @property
    def connected(self) -> bool:
        return self.client.connected

    def start(self) -> None:
        self.client.start()

    def stop(self) -> None:
        self.client.stop()

    def send(self, kind: str, body: dict) -> int:
        return self.client.send(kind, body)
