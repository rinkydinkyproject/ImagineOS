"""Single-Session Unified Privilege Agent for Chameleon Installer.

Prompts for the user's administrator password ONCE per session (never stored on disk),
verifies it immediately with `sudo -S -v`, and serves it to Chameleon's own child
subprocesses (system package helper, yay/paru AUR, Flatpak --system, and repo edits)
over a private 0600 Unix domain socket protected by kernel SO_PEERCRED UID verification
and a 256-bit per-session token. Automatically expires after 20 minutes of inactivity
or immediately when locked / when Chameleon exits.
"""
from __future__ import annotations

import atexit
import os
import secrets
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

SESSION_TTL_SECONDS = 20 * 60  # 20 minutes of inactivity


class ChameleonAuthSession:
    """In-memory single-password session agent (ssh-agent style over AF_UNIX)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._secret: str = ""
        self._expires_at: float = 0.0
        self._token: str = ""
        self._sock_path: Path | None = None
        self._server_sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self._sudo_unavailable: bool = False
        self._passwordless_sudo: bool = False

    def is_unlocked(self) -> bool:
        with self._lock:
            if self._passwordless_sudo:
                return True
            if self._secret and time.monotonic() < self._expires_at and self._sock_path and self._sock_path.exists():
                return True
            return False

    def sudo_available(self) -> bool:
        return bool(shutil.which("sudo")) and not self._sudo_unavailable

    def _runtime_sock_path(self) -> Path:
        base_str = os.environ.get("XDG_RUNTIME_DIR", "").strip()
        if base_str and os.path.isdir(base_str) and os.access(base_str, os.W_OK):
            base = Path(base_str)
        else:
            base = Path(tempfile.gettempdir()) / f"chameleon-auth-{os.getuid()}"
            base.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                os.chmod(base, 0o700)
            except Exception:
                pass
        return base / f"chameleon-auth-{os.getpid()}-{secrets.token_hex(6)}.sock"

    def _start_server_locked(self) -> None:
        if self._server_sock is not None and self._sock_path and self._sock_path.exists():
            return
        self._stop_server_locked()
        sock_path = self._runtime_sock_path()
        try:
            if sock_path.exists():
                sock_path.unlink()
        except Exception:
            pass

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old_umask = os.umask(0o177)
        try:
            srv.bind(str(sock_path))
            os.chmod(sock_path, 0o600)
            srv.listen(8)
            srv.settimeout(0.5)
        finally:
            os.umask(old_umask)

        self._token = secrets.token_hex(32)
        self._sock_path = sock_path
        self._server_sock = srv
        self._stop_evt.clear()
        t = threading.Thread(target=self._serve_loop, name="chameleon-auth-agent", daemon=True)
        self._thread = t
        t.start()

    def _stop_server_locked(self) -> None:
        self._stop_evt.set()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except Exception:
                pass
            self._server_sock = None
        if self._sock_path is not None:
            try:
                if self._sock_path.exists():
                    self._sock_path.unlink()
            except Exception:
                pass
            self._sock_path = None
        self._token = ""

    def _serve_loop(self) -> None:
        my_uid = os.getuid()
        while not self._stop_evt.is_set():
            srv = self._server_sock
            if srv is None:
                break
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                with self._lock:
                    if self._secret and time.monotonic() >= self._expires_at:
                        self._secret = ""
                        self._stop_server_locked()
                        break
                continue
            except OSError:
                break

            try:
                conn.settimeout(2.0)
                # Kernel-enforced peer UID check (Linux SO_PEERCRED)
                so_peercred = getattr(socket, "SO_PEERCRED", 17)
                cred = conn.getsockopt(socket.SOL_SOCKET, so_peercred, struct.calcsize("3i"))
                _pid, peer_uid, _gid = struct.unpack("3i", cred)
                if peer_uid != my_uid:
                    continue
                req = conn.recv(512).decode("utf-8", errors="ignore").strip()
                with self._lock:
                    now = time.monotonic()
                    if (
                        req == f"GET {self._token}"
                        and self._secret
                        and now < self._expires_at
                    ):
                        self._expires_at = now + SESSION_TTL_SECONDS
                        conn.sendall((self._secret + "\n").encode("utf-8"))
                    else:
                        conn.sendall(b"\n")
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    def unlock_with_password(self, password: str) -> tuple[bool, str]:
        """Verify password via `sudo -S -v` and cache in-memory if valid."""
        if not password:
            return False, "Empty password."
        if not shutil.which("sudo"):
            self._sudo_unavailable = True
            return False, "sudo is not installed."
        try:
            res = subprocess.run(
                ["sudo", "-S", "-p", "", "-v"],
                input=password + "\n",
                capture_output=True,
                text=True,
                timeout=15,
            )
            if res.returncode == 0:
                with self._lock:
                    self._secret = password
                    self._expires_at = time.monotonic() + SESSION_TTL_SECONDS
                    self._start_server_locked()
                return True, "Administrator session unlocked."
            err = (res.stderr or res.stdout or "").strip()
            low = err.lower()
            if "not in the sudoers" in low or "no new privileges" in low:
                self._sudo_unavailable = True
                return False, f"sudo unavailable for this user ({err})."
            return False, "Incorrect password — please try again."
        except Exception as exc:
            return False, f"sudo verification failed: {exc}"

    def ensure_authenticated(
        self,
        askpass_bin: str,
        prompt_text: str = "Enter your password once to unlock Chameleon Installer for this session:",
        log_cb: Callable[[str], None] | None = None,
    ) -> tuple[bool, str]:
        """Ensure an active single-session sudo credential exists (prompts ONCE)."""
        if not self.sudo_available():
            return False, "sudo unavailable"
        if self.is_unlocked():
            with self._lock:
                self._expires_at = time.monotonic() + SESSION_TTL_SECONDS
            return True, "Using active authentication session."

        # Check passwordless sudo (NOPASSWD)
        try:
            chk = subprocess.run(
                ["sudo", "-n", "-v"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
            )
            if chk.returncode == 0:
                # Only treat as passwordless if a clean check succeeds without our socket
                # Still start agent if we ever need password later; for now mark unlocked
                with self._lock:
                    self._passwordless_sudo = True
                return True, "Using active sudo session."
        except Exception:
            pass

        if log_cb:
            log_cb("[*] Requesting one-time session authentication (carries across System, AUR, Flatpak & Repos)…")

        cur_prompt = prompt_text
        for attempt in range(3):
            try:
                env = os.environ.copy()
                # Force interactive prompt (do NOT read from our own socket)
                env.pop("CHAMELEON_AUTH_SOCK", None)
                env.pop("CHAMELEON_AUTH_TOKEN", None)
                env["CHAMELEON_FORCE_PROMPT"] = "1"
                res = subprocess.run(
                    [askpass_bin, cur_prompt],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    env=env,
                    timeout=120,
                )
            except subprocess.TimeoutExpired:
                return False, "Authentication prompt timed out."
            except Exception as exc:
                return False, f"Authentication helper failed: {exc}"

            if res.returncode != 0 or not res.stdout.strip():
                return False, "Authentication cancelled by user."

            pwd = res.stdout.rstrip("\r\n")
            ok, msg = self.unlock_with_password(pwd)
            if ok:
                if log_cb:
                    log_cb("[+] Session authenticated — password will carry across System, AUR, Flatpak & Repo operations.")
                return True, msg
            if self._sudo_unavailable:
                return False, msg
            cur_prompt = f"Incorrect password (attempt {attempt + 2}/3). Enter your password:"

        return False, "Authentication failed after 3 attempts."

    def build_env(self, askpass_bin: str, base_env: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(base_env) if base_env is not None else os.environ.copy()
        if askpass_bin and Path(askpass_bin).is_file():
            env["SUDO_ASKPASS"] = askpass_bin
        env["GIT_TERMINAL_PROMPT"] = "0"
        env.setdefault("QT_LOGGING_RULES", "qt.qpa.services=false")
        with self._lock:
            if self._secret and self._sock_path and self._sock_path.exists() and time.monotonic() < self._expires_at:
                env["CHAMELEON_AUTH_SOCK"] = str(self._sock_path)
                env["CHAMELEON_AUTH_TOKEN"] = self._token
            else:
                env.pop("CHAMELEON_AUTH_SOCK", None)
                env.pop("CHAMELEON_AUTH_TOKEN", None)
        return env

    def lock(self) -> None:
        """Immediately wipe cached in-memory credential, remove socket, and run `sudo -k`."""
        with self._lock:
            self._secret = ""
            self._expires_at = 0.0
            self._passwordless_sudo = False
            self._stop_server_locked()
        if shutil.which("sudo"):
            try:
                subprocess.run(
                    ["sudo", "-k"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                )
            except Exception:
                pass


AUTH_SESSION = ChameleonAuthSession()
atexit.register(AUTH_SESSION.lock)
