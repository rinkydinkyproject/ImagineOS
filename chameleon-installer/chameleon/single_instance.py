"""Single-instance enforcement & Unix-socket IPC activation for Chameleon GUI and Tray.

Guarantees that only ONE instance of `chameleon-installer` (and ONE instance of
`chameleon-tray`) runs per user session on a machine — preventing conflicting
package transactions, duplicate locks, or duplicate tray icons.

When a second launch occurs (e.g. clicking the app icon again, clicking a toast
notification, opening a `.AppImage`/URI, or launching from the tray):
  1. The second process fails the non-blocking OS `fcntl.flock` lock.
  2. It forwards its CLI arguments (`--updates`, `--security`, `--search`, etc.)
     over the per-user Unix domain socket (`0600`).
  3. The primary running instance receives the message on the Qt main loop,
     brings its window to the front, and handles the requested action.
  4. The second process exits cleanly with code 0.
"""
from __future__ import annotations

import fcntl
import json
import os
import socket
from pathlib import Path
from typing import Callable


def default_runtime_dir() -> Path:
    """Return a private per-user runtime directory for lockfiles and IPC sockets."""
    xdg = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg:
        cand = Path(xdg) / "chameleon-installer"
        try:
            cand.mkdir(mode=0o700, parents=True, exist_ok=True)
            return cand
        except OSError:
            pass
    uid = os.getuid() if hasattr(os, "getuid") else 0
    fallback = Path(f"/tmp/chameleon-runtime-{uid}")
    fallback.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(fallback, 0o700)
    except OSError:
        pass
    return fallback


class SingleInstanceGuard:
    """OS-enforced single-instance lock + Unix domain socket IPC activator."""

    def __init__(self, app_id: str, runtime_dir: Path | None = None):
        self.app_id = app_id
        self.runtime_dir = runtime_dir or default_runtime_dir()
        self.runtime_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock_path = self.runtime_dir / f"{app_id}.lock"
        self.sock_path = self.runtime_dir / f"{app_id}.sock"
        self._lock_fh = None
        self._server_sock: socket.socket | None = None
        self._notifier = None
        self._callback: Callable[[list[str]], None] | None = None
        self.acquired = False

    def acquire(self, forward_args: list[str] | None = None) -> bool:
        """Attempt to claim the single-instance lock.

        Returns True if this process is the sole primary instance.
        Returns False if another live instance is already running (after
        forwarding `forward_args` over IPC so the existing window activates).
        """
        fh = None
        try:
            fh = self.lock_path.open("a+", encoding="utf-8")
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            if fh is not None:
                try:
                    fh.close()
                except Exception:
                    pass
            self.notify_existing(list(forward_args or []))
            self.acquired = False
            return False

        try:
            fh.seek(0)
            fh.truncate()
            fh.write(f"{os.getpid()}\n")
            fh.flush()
        except OSError:
            pass
        self._lock_fh = fh

        # Bind Unix domain IPC socket (clean up any stale socket from an earlier crash)
        try:
            if self.sock_path.exists() or self.sock_path.is_symlink():
                self.sock_path.unlink()
        except OSError:
            pass
        try:
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(str(self.sock_path))
            try:
                os.chmod(self.sock_path, 0o600)
            except OSError:
                pass
            srv.listen(8)
            srv.setblocking(False)
            self._server_sock = srv
        except OSError:
            # Lock is still held by flock; IPC socket is best-effort
            self._server_sock = None

        self.acquired = True
        return True

    def notify_existing(self, args: list[str]) -> bool:
        """Forward CLI arguments to the already-running instance via IPC socket."""
        if not self.sock_path.exists():
            return False
        payload = json.dumps({"args": list(args), "pid": os.getpid()}).encode("utf-8") + b"\n"
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cli:
                cli.settimeout(1.5)
                cli.connect(str(self.sock_path))
                cli.sendall(payload)
                try:
                    cli.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                try:
                    ack = cli.recv(32)
                    return b"OK" in ack
                except OSError:
                    return True
        except OSError:
            return False

    def poll_once(self, callback: Callable[[list[str]], None] | None = None) -> int:
        """Accept and dispatch any queued IPC activation messages (non-blocking)."""
        cb = callback or self._callback
        if self._server_sock is None:
            return 0
        handled = 0
        while True:
            try:
                conn, _ = self._server_sock.accept()
            except BlockingIOError:
                break
            except OSError:
                break
            try:
                conn.settimeout(0.5)
                chunks: list[bytes] = []
                while True:
                    data = conn.recv(4096)
                    if not data:
                        break
                    chunks.append(data)
                    if b"\n" in data or sum(len(c) for c in chunks) > 32768:
                        break
                raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
                args: list[str] = []
                if raw:
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict) and isinstance(parsed.get("args"), list):
                            args = [str(a) for a in parsed["args"]]
                    except Exception:
                        pass
                try:
                    conn.sendall(b"OK\n")
                except OSError:
                    pass
                handled += 1
                if cb is not None:
                    cb(args)
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
        return handled

    def start_qt_listener(self, callback: Callable[[list[str]], None], parent=None) -> bool:
        """Attach a PyQt6 QSocketNotifier so IPC activations run on the Qt main thread."""
        self._callback = callback
        if self._server_sock is None:
            return False
        from PyQt6.QtCore import QSocketNotifier

        notifier = QSocketNotifier(
            self._server_sock.fileno(),
            QSocketNotifier.Type.Read,
            parent,
        )
        notifier.activated.connect(lambda _fd: self.poll_once())
        notifier.setEnabled(True)
        self._notifier = notifier
        return True

    def release(self) -> None:
        """Cleanly release the IPC socket and OS lock (e.g. on exit or before self-restart)."""
        if self._notifier is not None:
            try:
                self._notifier.setEnabled(False)
            except Exception:
                pass
            self._notifier = None
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None
        if self.acquired:
            try:
                if self.sock_path.exists() or self.sock_path.is_symlink():
                    self.sock_path.unlink()
            except OSError:
                pass
        if self._lock_fh is not None:
            try:
                fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                self._lock_fh.close()
            except OSError:
                pass
            self._lock_fh = None
        self.acquired = False
