"""One host per Studio server, independent of browser navigation and reruns."""
import atexit
import json
import os
from pathlib import Path
import subprocess
import threading

from .preferences import profile_status
from .host_support import LOCAL_BASE, ROOM_RE, load_profile
from .tunnel_config import auth_status, effective_default_base, load_config as load_tunnel_config
from .tunnels import (GUEST_PORT, check_guest_local, check_internet, check_livekit_host,
                      check_public_url, find_executable, port_in_use, redact)

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv-livekit/Scripts/python.exe"
PROGRESS = {"lobby", "checkpoint", "tunnel", "connection", "live", "closing"}
OUTCOMES = {"completed", "ended", "cancelled", "interrupted", "lobby_error",
            "tunnel_error", "connection_error", "setup_error", "analysis_error",
            "checkpoint_error", "cleanup_error", "revocation_error", "snapshot_error"}


def spawn(module, *args, pipes=False):
    return subprocess.Popen([str(PYTHON), "-u", "-m", module, *map(str, args)],
        cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env={k: v for k, v in os.environ.items() if not k.startswith(("LIVEKIT_", "NGROK_", "TUNNEL_TOKEN"))},
        stdin=subprocess.PIPE if pipes else subprocess.DEVNULL,
        stdout=subprocess.PIPE if pipes else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace")


def _kill_tree(pid):
    """Terminate only our own spawned child process tree on Windows if graceful stop hung."""
    if os.name == "nt" and pid:
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(int(pid))],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                           timeout=8, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass


class Host:
    def __init__(self):
        self.lock = threading.RLock()
        self.process = self.dialog = None
        self.state, self.room, self.codes = "idle", None, {}
        self.expires = 0
        self.issued = []
        self.recovery_after = {}
        self.base = LOCAL_BASE
        self.tunnel = {"provider": "local", "state": "local", "url": LOCAL_BASE,
                       "error": None, "detail": "", "restarts": 0, "running": False}
        self.error_code = None
        self.error_detail = ""

    def status(self):
        with self.lock:
            editing = self.dialog is not None and self.dialog.poll() is None
            if self.dialog and not editing:
                if self.dialog.returncode:
                    self.state = "settings_error"
                self.dialog = None
            return dict(state=self.state, room=self.room, codes=dict(self.codes),
                        expires=self.expires, base=self.base, issued=list(self.issued),
                        recovery_after=dict(self.recovery_after), editing=editing,
                        running=self.process is not None, tunnel=dict(self.tunnel),
                        error_code=self.error_code, error_detail=self.error_detail)

    def settings(self):
        with self.lock:
            if self.process or self.status()["editing"]:
                return
            try:
                self.dialog = spawn("EngageGuard_Host.preferences")
                self.state = "idle"
            except OSError:
                self.state = "settings_error"

    def start(self, seats, interval, minutes):
        with self.lock:
            if self.process or self.status()["editing"]:
                return
            profile, livekit_base = profile_status()
            self.room, self.codes, self.expires = None, {}, 0
            self.issued = []
            self.recovery_after = {}
            self.error_code = None
            self.error_detail = ""
            if profile != "saved":
                self.state = "setup_error"
                return
            if not all((ROOT / v / "Scripts/python.exe").is_file()
                       for v in (".venv-livekit", ".venv", ".venv-geometry")):
                self.state = "runtime_error"
                return
            try:
                tcfg = load_tunnel_config()
            except Exception:
                self.state = "tunnel_error"
                self.error_code = "config_error"
                self.error_detail = "Saved tunnel settings could not be read. Review Tunnel settings."
                return
            self.base = effective_default_base(tcfg, livekit_base)
            self.tunnel = {
                "provider": tcfg["provider"],
                "state": "local" if tcfg["provider"] == "local" else "stopped",
                "url": self.base if tcfg["provider"] != "cloudflare_quick" else None,
                "error": None, "detail": "", "restarts": 0, "running": False,
            }
            self.state = "lobby"
            try:
                self.process = spawn("EngageGuard_Host.session", seats, interval, minutes, pipes=True)
            except OSError:
                self.state = "runtime_error"
                return
            threading.Thread(target=self._read, args=(self.process,), daemon=True).start()

    def _read(self, proc):
        outcome = "unexpected"
        err_code = None
        err_detail = ""
        try:
            for line in proc.stdout:
                if not line.startswith("EG:"):
                    continue
                try:
                    data = json.loads(line[3:])
                    state = data["state"]
                except (ValueError, KeyError, TypeError):
                    continue
                with self.lock:
                    if state in OUTCOMES:
                        outcome = state
                        err_code = data.get("error_code")
                        err_detail = redact(data.get("error_detail", ""))
                    elif state in PROGRESS and self.state != "closing":
                        self.state = state
                        if ROOM_RE.fullmatch(data.get("room", "")):
                            self.room = data["room"]
                        if isinstance(data.get("base"), str) and data["base"]:
                            self.base = data["base"]
                        if isinstance(data.get("tunnel"), dict):
                            self.tunnel = dict(data["tunnel"])
                        if "codes" in data:
                            self.codes = data.get("codes", {})
                        if "issued" in data:
                            self.issued = data.get("issued", [])
                        if "recovery_after" in data:
                            self.recovery_after = data.get("recovery_after", {})
                        if "expires" in data:
                            self.expires = data.get("expires", 0)
        finally:
            proc.wait()
            with self.lock:
                proc.stdout.close()
                proc.stdin.close()
                self.state, self.process, self.codes = outcome, None, {}
                self.issued = []
                self.recovery_after = {}
                self.error_code = err_code
                self.error_detail = err_detail
                if self.tunnel.get("provider") != "local":
                    self.tunnel = dict(self.tunnel, running=False,
                                       state="error" if outcome == "tunnel_error" else "stopped")

    def reconnect_tunnel(self):
        with self.lock:
            if self.process is None or self.state != "live" or self.tunnel.get("provider") == "local":
                return False
            self.send("RECONNECT_TUNNEL", self.room)
            return True

    def send(self, command, room):
        with self.lock:
            if self.process is None or self.room != room or self.state == "closing":
                return
            if command == "STOP":
                self.state, self.codes = "closing", {}
            try:
                self.process.stdin.write(command + "\n")
                self.process.stdin.flush()
            except (ValueError, OSError):
                pass

    def shutdown(self):
        with self.lock:
            proc = self.process
            self.send("STOP", self.room)
        if proc:
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                try:
                    if proc.stdin and not proc.stdin.closed:
                        proc.stdin.close()  # EOF is the fallback cancellation signal.
                except (ValueError, OSError):
                    pass
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    _kill_tree(proc.pid)
                    try:
                        proc.terminate()
                        proc.wait(timeout=5)
                    except (OSError, subprocess.TimeoutExpired):
                        try:
                            proc.kill()
                            proc.wait(timeout=5)
                        except (OSError, subprocess.TimeoutExpired):
                            pass


def run_diagnostics(host_info=None, *, network=True):
    """Non-destructive connectivity and readiness check. Never exposes credentials."""
    prof_state, livekit_base = profile_status()
    livekit_url = ""
    if prof_state == "saved":
        try:
            livekit_url = (load_profile() or {}).get("url", "")
        except Exception:
            livekit_url = ""
    try:
        tcfg = load_tunnel_config()
        tcfg_error = None
    except Exception:
        tcfg = {"provider": "local", "domain": "", "tunnel_name": "", "executable": "", "authtoken": "", "cf_token": ""}
        tcfg_error = "Saved tunnel configuration could not be read."
    provider = tcfg["provider"]
    exe_error = None
    try:
        exe = find_executable(provider, tcfg.get("executable", ""))
    except (ValueError, FileNotFoundError) as exc:
        exe = None
        exe_error = str(exc)
    auth_code, auth_detail = auth_status(tcfg)
    guest_ok, guest_detail = check_guest_local()
    guest_busy = (not guest_ok) and port_in_use(GUEST_PORT)
    result = {
        "profile_state": prof_state,
        "livekit_base": livekit_base,
        "provider": provider,
        "domain": tcfg.get("domain", ""),
        "executable": exe,
        "executable_error": exe_error,
        "auth_code": auth_code,
        "auth_detail": auth_detail,
        "config_error": tcfg_error,
        "guest_local": "running" if guest_ok else ("port_busy" if guest_busy else "standby"),
        "guest_detail": guest_detail,
        "internet": None,
        "livekit_host": None,
        "public_url_check": None,
        "checked_network": network,
    }
    if network:
        result["internet"] = "reachable" if check_internet(timeout=3) else "offline"
        if prof_state == "saved" and livekit_url:
            lk_ok, lk_state = check_livekit_host(livekit_url, timeout=4)
            result["livekit_host"] = lk_state if not lk_ok else "reachable"
        else:
            result["livekit_host"] = "missing"
        tinfo = (host_info or {}).get("tunnel") or {}
        if host_info and host_info.get("running") and provider != "local" and tinfo.get("url"):
            pub_ok, pub_state = check_public_url(tinfo["url"], timeout=5, attempts=1)
            result["public_url_check"] = "reachable" if pub_ok else pub_state
    return result


host = Host()
atexit.register(host.shutdown)
