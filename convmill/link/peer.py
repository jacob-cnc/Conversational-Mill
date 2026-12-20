"""Connections: the CAM client and the mill server (reference side).

Both run a background reader thread and report through callbacks, which
are called on that thread: a GUI must hand them to its own thread (CAM uses
Qt queued signals, see convmill/gui/link_bridge.py). ``send`` may be called
from any thread.

After authentication each side sends ``hello`` first; a message before the
peer's hello, from the wrong role or of a different version closes the
connection. Nothing is replayed after a reconnect: an open_for_review
whose answer never came is reported lost, never resent (A8).
"""

from __future__ import annotations

import os
import socket
import threading
from typing import Callable, Optional

from convmill.link import transport
from convmill.link.protocol import ProtocolError, message, validate

RETRY_SECONDS = 3.0


class Connection:
    """One authenticated connection. ``role`` is our side ("cam"/"mill")."""

    def __init__(self, sock: socket.socket, role: str, app: str, app_version: str,
                 on_message: Callable[[dict], None], on_closed: Callable[[str], None]):
        self.sock, self.role = sock, role
        self.peer_role = "mill" if role == "cam" else "cam"
        self.peer_hello: Optional[dict] = None
        self._on_message, self._on_closed = on_message, on_closed
        self._seq = 0
        self._lock = threading.Lock()
        self._closed = False
        self._hello = {"role": role, "app": app, "app_version": app_version,
                       "pid": os.getpid()}

    def start(self) -> "Connection":
        """Says hello and starts reading (after the owner stored us)."""
        self.send("hello", self._hello)
        threading.Thread(target=self._read, daemon=True,
                         name=f"convmill-link-{self.role}").start()
        return self

    @property
    def open(self) -> bool:
        return not self._closed

    def send(self, kind: str, body: dict, re=None) -> int:
        with self._lock:
            if self._closed:
                raise transport.LinkClosed("not connected")
            self._seq += 1
            msg = message(kind, body, self._seq, re)
            try:
                transport.send_frame(self.sock, msg)
            except OSError as e:
                self._close_locked(f"send failed: {e}")
                raise transport.LinkClosed(str(e)) from None
            return self._seq

    def close(self, reason: str = "closed") -> None:
        with self._lock:
            self._close_locked(reason)

    def _close_locked(self, reason: str) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
        threading.Thread(target=self._on_closed, args=(reason,), daemon=True).start()

    def _read(self) -> None:
        reason = "connection closed"
        try:
            while True:
                msg = validate(transport.recv_frame(self.sock), self.peer_role)
                if self.peer_hello is None:
                    if msg["kind"] != "hello" or msg["body"]["role"] != self.peer_role:
                        raise ProtocolError("expected hello first")
                    self.peer_hello = msg["body"]
                self._on_message(msg)
        except ProtocolError as e:
            reason = f"protocol error: {e}"
        except (transport.LinkClosed, OSError) as e:
            reason = str(e) or reason
        self.close(reason)


class CamClient:
    """CAM side: keeps trying the mill's endpoint, (re)connects, says hello
    and asks for a snapshot. ``on_state(state, detail)`` gets "connected"
    or "offline"; ``on_message(msg)`` every message after the hello."""

    def __init__(self, app_version: str, on_message: Callable[[dict], None],
                 on_state: Callable[[str, str], None], endpoint: Optional[str] = None,
                 retry: float = RETRY_SECONDS):
        self.endpoint = endpoint or transport.default_endpoint_path()
        self.app_version = app_version
        self.on_message, self.on_state = on_message, on_state
        self.retry = retry
        self.conn: Optional[Connection] = None
        self._stop = threading.Event()
        self._closed = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def connected(self) -> bool:
        c = self.conn
        return c is not None and c.open and c.peer_hello is not None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="convmill-link")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._closed.set()
        if self.conn:
            self.conn.close("CAM closing")

    def send(self, kind: str, body: dict, re=None) -> int:
        if not self.connected:
            raise transport.LinkClosed("not connected to the mill")
        return self.conn.send(kind, body, re)

    def _run(self) -> None:
        last = None
        while not self._stop.is_set():
            detail = self._session()
            if detail != last:
                self.on_state("offline", detail)
                last = detail
            self._stop.wait(self.retry)

    def _session(self) -> str:
        """One connection attempt and its life; returns why it ended."""
        try:
            ep = transport.read_endpoint(self.endpoint)
        except FileNotFoundError:
            return "mill GUI not running"
        except (OSError, ValueError) as e:
            return f"endpoint unreadable: {e}"
        try:
            sock = socket.create_connection((ep["host"], ep["port"]), timeout=2.0)
            sock.settimeout(None)
            transport.client_handshake(sock, ep["secret"])
        except (OSError, transport.LinkClosed) as e:
            return f"mill not reachable: {e}"
        self._closed.clear()
        why = {"reason": "connection closed"}

        def closed(reason):
            why["reason"] = reason
            self._closed.set()

        def got(msg):
            if msg["kind"] == "hello":
                self.on_state("connected", f"{msg['body']['app']} {msg['body']['app_version']}")
                self.conn.send("request_snapshot", {})
            else:
                self.on_message(msg)

        self.conn = Connection(sock, "cam", "Conversational Mill", self.app_version, got, closed)
        try:
            self.conn.start()
        except transport.LinkClosed as e:
            self.conn = None
            return f"mill not reachable: {e}"
        self._closed.wait()
        self.conn = None
        return why["reason"]


class MillServer:
    """Mill side: listens on localhost, publishes the endpoint file, keeps
    one CAM connection (a newer one replaces an older one, e.g. after CAM
    restarts). Callbacks: ``on_connect(conn)`` after CAM's hello,
    ``on_message(conn, msg)``, ``on_disconnect(reason)``."""

    def __init__(self, app: str, app_version: str, on_message, on_connect=None,
                 on_disconnect=None, endpoint: Optional[str] = None):
        self.app, self.app_version = app, app_version
        self.on_message = on_message
        self.on_connect = on_connect or (lambda conn: None)
        self.on_disconnect = on_disconnect or (lambda reason: None)
        self.endpoint = endpoint or transport.default_endpoint_path()
        self.secret = transport.new_secret()
        self.conn: Optional[Connection] = None
        self._sock: Optional[socket.socket] = None
        self._stop = threading.Event()

    def start(self) -> int:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        s.listen(2)
        self._sock = s
        port = s.getsockname()[1]
        transport.write_endpoint(self.endpoint, port, self.secret)
        threading.Thread(target=self._accept, daemon=True, name="convmill-link-mill").start()
        return port

    def stop(self) -> None:
        self._stop.set()
        transport.remove_endpoint(self.endpoint, self.secret)
        if self._sock:
            self._sock.close()
        if self.conn:
            self.conn.close("mill closing")

    def send(self, kind: str, body: dict, re=None) -> int:
        if self.conn is None or not self.conn.open:
            raise transport.LinkClosed("CAM not connected")
        return self.conn.send(kind, body, re)

    def _accept(self) -> None:
        while not self._stop.is_set():
            try:
                sock, _ = self._sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(sock,), daemon=True).start()

    def _serve(self, sock) -> None:
        try:
            transport.server_handshake(sock, self.secret)
        except transport.LinkClosed:
            sock.close()
            return
        holder = {}

        def got(msg):
            conn = holder["conn"]
            if msg["kind"] == "hello":
                old, self.conn = self.conn, conn
                if old is not None and old is not conn:
                    old.close("replaced by a newer CAM connection")
                self.on_connect(conn)
            elif conn is self.conn:
                self.on_message(conn, msg)

        def closed(reason):
            if holder.get("conn") is self.conn:
                self.on_disconnect(reason)

        holder["conn"] = Connection(sock, "mill", self.app, self.app_version, got, closed)
        try:
            holder["conn"].start()
        except transport.LinkClosed:
            pass
