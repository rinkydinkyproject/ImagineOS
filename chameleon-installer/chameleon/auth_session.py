"""Single-Session Unified Privilege Agent for Chameleon Installer.

Prompts for the user's administrator password ONCE per session (never stored on disk),
verifies it immediately with `sudo -S -v`, and serves it to Chameleon's own child
subprocesses (system package helper, yay/paru AUR, Flatpak --system, Snap, and repo edits)
over a private 0600 Unix domain socket protected by kernel SO_PEERCRED UID verification
and a 256-bit per-session token.

Crucially, creates a private 0700 per-session `askpass` shim in `$XDG_RUNTIME_DIR` that
contains ONLY the socket path & token (never the password), so even when `sudo` runs with
`env_reset` (stripping custom environment variables) or inside a detached `setsid` session,
`SUDO_ASKPASS` still retrieves the RAM-only credential seamlessly with ZERO duplicate prompts!

Automatically expires after 15 minutes of AFK inactivity or immediately when locked / exited.
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

SESSION_TTL_SECONDS = 15 * 60  # 15 minutes of AFK inactivity
HANDOFF_MAX_AGE_SECONDS = 25.0


def _xor_stream(data: bytes, key: bytes) -> bytes:
    """Derive a SHA-256 counter keystream from `key` and XOR with `data`."""
    out = bytearray(len(data))
    blk = 0
    pos = 0
    while pos < len(data):
        pad = hashlib.sha256(key + blk.to_bytes(4, "big")).digest()
        n = min(len(pad), len(data) - pos)
        for i in range(n):
            out[pos + i] = data[pos + i] ^ pad[i]
        pos += n
        blk += 1
    return bytes(out)


class ChameleonAuthSession:
    """In-memory single-password session agent (ssh-agent style over AF_UNIX)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._prompt_lock = threading.Lock()
        self._secret: str = ""
        self._expires_at: float = 0.0
        self._token: str = ""
        self._run_dir: Path | None = None
        self._sock_path: Path | None = None
        self._shim_path: Path | None = None
        self._server_sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self._sudo_unavailable: bool = False
        self._passwordless_sudo: bool = False
        self._handed_off: bool = False

    def is_unlocked(self) -> bool:
        with self._lock:
            if self._passwordless_sudo:
                return True
            if self._secret and time.monotonic() < self._expires_at and self._sock_path and self._sock_path.exists():
                return True
            return False

    def remaining_seconds(self) -> int:
        with self._lock:
            if self._passwordless_sudo:
                return SESSION_TTL_SECONDS
            if not self._secret:
                return 0
            return max(0, int(self._expires_at - time.monotonic()))

    def touch(self) -> None:
        """Refresh the 15-minute AFK timeout when the user performs an authenticated action."""
        with self._lock:
            if self._secret and time.monotonic() < self._expires_at:
                self._expires_at = time.monotonic() + SESSION_TTL_SECONDS

    def get_secret_for_stdin(self) -> str | None:
        """Return the cached RAM password for direct `sudo -S` piping (SELinux & env_reset proof)."""
        with self._lock:
            if self._passwordless_sudo:
                return ""
            now = time.monotonic()
            if self._secret and now < self._expires_at:
                self._expires_at = now + SESSION_TTL_SECONDS
                return self._secret
            return None

    def export_restart_handoff(self) -> dict[str, str]:
        """Create an encrypted, single-use tmpfs handoff so auto-restarts after self-update
        do not force the user to enter their password a second time.
        """
        with self._lock:
            now_mono = time.monotonic()
            if self._passwordless_sudo or not self._secret or now_mono >= self._expires_at:
                return {}
            rem = max(5.0, min(float(SESSION_TTL_SECONDS), self._expires_at - now_mono))
            payload = json.dumps(
                {"secret": self._secret, "remaining": rem, "created": time.time()}
            ).encode("utf-8")

        key = secrets.token_bytes(32)
        blob = _xor_stream(payload, key)
        base_str = os.environ.get("XDG_RUNTIME_DIR", "").strip()
        parent = Path(base_str) if (base_str and os.path.isdir(base_str) and os.access(base_str, os.W_OK)) else Path(tempfile.gettempdir())
        hpath = parent / f"chameleon-handoff-{os.getuid()}-{os.getpid()}-{secrets.token_hex(8)}"
        old_umask = os.umask(0o177)
        try:
            hpath.write_bytes(blob)
            os.chmod(hpath, 0o600)
        except OSError:
            return {}
        finally:
            os.umask(old_umask)
        self._handed_off = True
        return {
            "CHAMELEON_AUTH_HANDOFF_PATH": str(hpath),
            "CHAMELEON_AUTH_HANDOFF_KEY": key.hex(),
        }

    def import_restart_handoff(self) -> bool:
        """Consume a one-time encrypted restart handoff into RAM and immediately delete it."""
        path_str = os.environ.pop("CHAMELEON_AUTH_HANDOFF_PATH", "").strip()
        key_hex = os.environ.pop("CHAMELEON_AUTH_HANDOFF_KEY", "").strip()
        if not path_str or not key_hex:
            return False
        hpath = Path(path_str)
        try:
            st = hpath.stat()
            if hasattr(os, "getuid") and st.st_uid != os.getuid():
                return False
            raw = hpath.read_bytes()
        except OSError:
            return False
        finally:
            try:
                hpath.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            key = bytes.fromhex(key_hex)
            data = json.loads(_xor_stream(raw, key).decode("utf-8"))
            created = float(data.get("created", 0.0))
            if abs(time.time() - created) > HANDOFF_MAX_AGE_SECONDS:
                return False
            sec = str(data.get("secret") or "")
            rem = max(5.0, min(float(SESSION_TTL_SECONDS), float(data.get("remaining", SESSION_TTL_SECONDS))))
            if not sec:
                return False
            with self._lock:
                self._secret = sec
                self._expires_at = time.monotonic() + rem
                self._start_server_locked()
            return True
        except Exception:
            return False

    def sudo_available(self) -> bool:
        return bool(shutil.which("sudo")) and not self._sudo_unavailable

    def _create_runtime_dir(self) -> Path:
        base_str = os.environ.get("XDG_RUNTIME_DIR", "").strip()
        if base_str and os.path.isdir(base_str) and os.access(base_str, os.W_OK):
            parent = Path(base_str)
        else:
            parent = Path(tempfile.gettempdir())
        run_dir = parent / f"chameleon-auth-{os.getuid()}-{os.getpid()}-{secrets.token_hex(6)}"
        old_umask = os.umask(0o077)
        try:
            run_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(run_dir, 0o700)
        finally:
            os.umask(old_umask)
        return run_dir

    def _write_askpass_shim_locked(self, run_dir: Path, sock_path: Path, token: str) -> Path:
        """Create a 0700 socket-client askpass shim (stores ONLY socket path + token, NEVER the password).

        Survives `sudo`'s `env_reset` sanitization so nested `sudo -A` / `yay` / `paru` /
        `flatpak --system` calls never lose access to the RAM-only credential agent!
        """
        shim = run_dir / "askpass"
        py_exe = sys.executable or "/usr/bin/python3"
        script = (
            f"#!{py_exe}\n"
            "import socket, sys\n"
            f"SOCK = {str(sock_path)!r}\n"
            f"TOK = {token!r}\n"
            "try:\n"
            "    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:\n"
            "        s.settimeout(2.5)\n"
            "        s.connect(SOCK)\n"
            "        s.sendall(('GET ' + TOK + '\\n').encode('utf-8'))\n"
            "        data = s.recv(4096).decode('utf-8', errors='ignore').rstrip('\\r\\n')\n"
            "    if data:\n"
            "        sys.stdout.write(data + '\\n')\n"
            "        sys.stdout.flush()\n"
            "        raise SystemExit(0)\n"
            "except Exception:\n"
            "    pass\n"
            "raise SystemExit(1)\n"
        )
        old_umask = os.umask(0o077)
        try:
            shim.write_text(script, encoding="utf-8")
            os.chmod(shim, 0o700)
        finally:
            os.umask(old_umask)
        return shim

    def _start_server_locked(self) -> None:
        if (
            self._server_sock is not None
            and self._sock_path
            and self._sock_path.exists()
            and self._shim_path
            and self._shim_path.is_file()
        ):
            return
        self._stop_server_locked()
        run_dir = self._create_runtime_dir()
        sock_path = run_dir / "agent.sock"

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old_umask = os.umask(0o177)
        try:
            srv.bind(str(sock_path))
            os.chmod(sock_path, 0o600)
            srv.listen(16)
            srv.settimeout(0.5)
        finally:
            os.umask(old_umask)

        token = secrets.token_hex(32)
        shim_path = self._write_askpass_shim_locked(run_dir, sock_path, token)

        self._run_dir = run_dir
        self._token = token
        self._sock_path = sock_path
        self._shim_path = shim_path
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
        if self._shim_path is not None:
            try:
                if self._shim_path.exists():
                    self._shim_path.unlink()
            except Exception:
                pass
            self._shim_path = None
        if self._sock_path is not None:
            try:
                if self._sock_path.exists():
                    self._sock_path.unlink()
            except Exception:
                pass
            self._sock_path = None
        if self._run_dir is not None:
            try:
                shutil.rmtree(self._run_dir, ignore_errors=True)
            except Exception:
                pass
            self._run_dir = None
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
                        # Refresh 15-minute AFK window on every active credential fetch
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

    def _has_true_nopasswd_sudo(self) -> bool:
        """Only return True when sudoers truly grants NOPASSWD (never on a temporary 5-min tty cache!)."""
        try:
            r = subprocess.run(
                ["sudo", "-n", "-l"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=4,
            )
            if r.returncode == 0 and "NOPASSWD:" in (r.stdout or ""):
                return True
        except Exception:
            pass
        return False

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
                return True, "Administrator session unlocked (15-minute inactivity timeout)."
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
        prompt_text: str = "Enter your password once to unlock Chameleon Installer for this session (15-min AFK timeout):",
        log_cb: Callable[[str], None] | None = None,
    ) -> tuple[bool, str]:
        """Ensure an active single-session sudo credential exists (serialized — prompts ONCE per session)."""
        if not self.sudo_available():
            return False, "sudo unavailable"
        if self.is_unlocked():
            self.touch()
            return True, "Using active authentication session."

        with self._prompt_lock:
            if not self.sudo_available():
                return False, "sudo unavailable"
            if self.is_unlocked():
                self.touch()
                return True, "Using active authentication session."

            # Only bypass prompt when sudoers genuinely grants NOPASSWD (not a short tty cache!)
            if self._has_true_nopasswd_sudo():
                with self._lock:
                    self._passwordless_sudo = True
                return True, "Using passwordless sudo session."

            if log_cb:
                log_cb("[*] Requesting one-time session login (carries across all System, AUR, Flatpak, Snap & Repo actions · 15-min AFK timeout)…")

            cur_prompt = prompt_text
            for attempt in range(3):
                try:
                    env = os.environ.copy()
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
                        log_cb("[+] Session authenticated once — carries across System, AUR, Flatpak, Snap & Repo operations (15-min AFK timeout).")
                    return True, msg
                if self._sudo_unavailable:
                    return False, msg
                cur_prompt = f"Incorrect password (attempt {attempt + 2}/3). Enter your password:"

            return False, "Authentication failed after 3 attempts."

    def build_env(self, askpass_bin: str, base_env: dict[str, str] | None = None) -> dict[str, str]:
        """Return subprocess env with `SUDO_ASKPASS` pointing to the `env_reset`-proof session shim."""
        env = dict(base_env) if base_env is not None else os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        env.setdefault("QT_LOGGING_RULES", "qt.qpa.services=false")
        with self._lock:
            unlocked = bool(
                self._secret
                and self._sock_path
                and self._sock_path.exists()
                and self._shim_path
                and self._shim_path.is_file()
                and time.monotonic() < self._expires_at
            )
            if unlocked:
                env["SUDO_ASKPASS"] = str(self._shim_path)
                env["CHAMELEON_AUTH_SOCK"] = str(self._sock_path)
                env["CHAMELEON_AUTH_TOKEN"] = self._token
            else:
                if askpass_bin and Path(askpass_bin).is_file():
                    env["SUDO_ASKPASS"] = askpass_bin
                env.pop("CHAMELEON_AUTH_SOCK", None)
                env.pop("CHAMELEON_AUTH_TOKEN", None)
        return env

    def lock(self) -> None:
        """Immediately wipe cached in-memory credential, remove socket/shim, and run `sudo -k`."""
        with self._lock:
            handed_off = self._handed_off
            self._secret = ""
            self._expires_at = 0.0
            self._passwordless_sudo = False
            self._handed_off = False
            self._stop_server_locked()
        if not handed_off and shutil.which("sudo"):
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
