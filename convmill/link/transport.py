"""Framing, endpoint file and authentication for the link (C1).

* Endpoint: the mill GUI listens on 127.0.0.1 (an ephemeral port) and
  writes ``{"proto", "v", "host", "port", "secret", "pid"}`` to an endpoint
  file only the user can read. CAM reads it to connect. A stale file (mill
  gone) simply fails to connect and CAM stays offline.
* Frames: 4-byte big-endian length, then that many bytes of UTF-8 JSON, at
  most protocol.MAX_FRAME. NaN/Infinity and other non-JSON are refused.
* Authentication, before any message: both sides prove they know the
  secret with HMAC-SHA256 over both nonces, so no other local user or a
  stray process can talk to the mill, and CAM knows it reached the mill.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import struct
import sys
import tempfile

from convmill.link.protocol import MAX_FRAME, PROTOCOL, VERSION, ProtocolError

ENV_ENDPOINT = "CONVMILL_LINK_ENDPOINT"
HANDSHAKE_TIMEOUT = 5.0


class LinkClosed(ConnectionError):
    """The other side went away (or never authenticated)."""


# -- endpoint file ----------------------------------------------------------
def default_endpoint_path() -> str:
    """Where the mill GUI publishes its endpoint; $CONVMILL_LINK_ENDPOINT wins."""
    if os.environ.get(ENV_ENDPOINT):
        return os.environ[ENV_ENDPOINT]
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "ConversationalMill", "link", "mill.json")
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.join(
        os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "convmill-link", "mill.json")


def write_endpoint(path: str, port: int, secret: str) -> None:
    """Atomically publish the endpoint, readable by this user only."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, mode=0o700, exist_ok=True)
    data = {"proto": PROTOCOL, "v": VERSION, "host": "127.0.0.1", "port": port,
            "secret": secret, "pid": os.getpid()}
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".mill-", suffix=".tmp")
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_endpoint(path: str) -> dict:
    """The published endpoint; OSError/ProtocolError when absent or foreign."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or data.get("proto") != PROTOCOL:
        raise ProtocolError("not a convmill-link endpoint file")
    if data.get("v") != VERSION:
        raise ProtocolError(f"mill speaks link version {data.get('v')!r}, CAM {VERSION}")
    if data.get("host") != "127.0.0.1" or not isinstance(data.get("port"), int) \
            or not isinstance(data.get("secret"), str):
        raise ProtocolError("endpoint file is incomplete")
    return data


def remove_endpoint(path: str, secret: str) -> None:
    """Remove the endpoint file if it is still ours (a newer mill may own it)."""
    try:
        if read_endpoint(path).get("secret") == secret:
            os.unlink(path)
    except (OSError, ValueError):
        pass


def new_secret() -> str:
    return secrets.token_hex(32)


# -- frames -----------------------------------------------------------------
def send_frame(sock: socket.socket, obj: dict) -> None:
    data = json.dumps(obj, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")
    if len(data) > MAX_FRAME:
        raise ProtocolError(f"message of {len(data)} bytes exceeds {MAX_FRAME}")
    sock.sendall(struct.pack(">I", len(data)) + data)


def recv_frame(sock: socket.socket) -> dict:
    (size,) = struct.unpack(">I", _recv_exact(sock, 4))
    if size > MAX_FRAME:
        raise ProtocolError(f"incoming message of {size} bytes exceeds {MAX_FRAME}")
    raw = _recv_exact(sock, size)
    try:
        obj = json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ProtocolError(f"bad JSON: {e}") from None
    if not isinstance(obj, dict):
        raise ProtocolError("frame is not a JSON object")
    return obj


def _no_constant(name):
    raise ProtocolError(f"{name} is not allowed")


def _recv_exact(sock, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise LinkClosed("connection closed")
        buf += chunk
    return bytes(buf)


# -- authentication -----------------------------------------------------------
def _mac(secret: str, role: bytes, a: str, b: str) -> str:
    return hmac.new(bytes.fromhex(secret), role + bytes.fromhex(a) + bytes.fromhex(b),
                    hashlib.sha256).hexdigest()


def server_handshake(sock: socket.socket, secret: str) -> None:
    """Mill side. Raises LinkClosed if the client does not prove the secret."""
    sock.settimeout(HANDSHAKE_TIMEOUT)
    try:
        nonce = secrets.token_hex(16)
        send_frame(sock, {"auth": "challenge", "nonce": nonce})
        reply = recv_frame(sock)
        theirs = reply.get("nonce")
        if reply.get("auth") != "response" or not _hexlen(theirs, 32) \
                or not hmac.compare_digest(str(reply.get("mac", "")),
                                           _mac(secret, b"cam", nonce, theirs)):
            raise LinkClosed("client failed authentication")
        send_frame(sock, {"auth": "ok", "mac": _mac(secret, b"mill", theirs, nonce)})
    except (OSError, ProtocolError, ValueError) as e:
        raise LinkClosed(f"handshake failed: {e}") from None
    finally:
        sock.settimeout(None)


def client_handshake(sock: socket.socket, secret: str) -> None:
    """CAM side. Raises LinkClosed unless the server proves the secret too."""
    sock.settimeout(HANDSHAKE_TIMEOUT)
    try:
        challenge = recv_frame(sock)
        theirs = challenge.get("nonce")
        if challenge.get("auth") != "challenge" or not _hexlen(theirs, 32):
            raise LinkClosed("unexpected handshake")
        nonce = secrets.token_hex(16)
        send_frame(sock, {"auth": "response", "nonce": nonce,
                          "mac": _mac(secret, b"cam", theirs, nonce)})
        ok = recv_frame(sock)
        if ok.get("auth") != "ok" or not hmac.compare_digest(
                str(ok.get("mac", "")), _mac(secret, b"mill", nonce, theirs)):
            raise LinkClosed("mill failed authentication")
    except (OSError, ProtocolError, ValueError) as e:
        raise LinkClosed(f"handshake failed: {e}") from None
    finally:
        sock.settimeout(None)


def _hexlen(value, n: int) -> bool:
    if not isinstance(value, str) or len(value) != n:
        return False
    try:
        bytes.fromhex(value)
    except ValueError:
        return False
    return True
