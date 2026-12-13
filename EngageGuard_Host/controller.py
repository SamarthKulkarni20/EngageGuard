"""One host per Studio server, independent of browser navigation and reruns."""
import atexit
import json
import os
from pathlib import Path
import subprocess
import threading

from .preferences import profile_status
from .host_support import LOCAL_BASE, ROOM_RE

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv-livekit/Scripts/python.exe"
PROGRESS = {"lobby", "checkpoint", "connection", "live", "closing"}
OUTCOMES = {"completed", "ended", "cancelled", "interrupted", "lobby_error",
            "connection_error", "setup_error", "analysis_error", "checkpoint_error",
            "cleanup_error", "revocation_error", "snapshot_error"}


def spawn(module, *args, pipes=False):
    return subprocess.Popen([str(PYTHON), "-u", "-m", module, *map(str, args)],
        cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env={k: v for k, v in os.environ.items() if not k.startswith("LIVEKIT_")},
        stdin=subprocess.PIPE if pipes else subprocess.DEVNULL,
        stdout=subprocess.PIPE if pipes else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace")


class Host:
    def __init__(self):
        self.lock = threading.RLock()
        self.process = self.dialog = None
        self.state, self.room, self.codes = "idle", None, {}
        self.expires = 0
        self.issued = []
        self.recovery_after = {}
        self.base = LOCAL_BASE

    def status(self):
        with self.lock:
            editing = self.dialog is not None and self.dialog.poll() is None
            if self.dialog and not editing:
                if self.dialog.returncode:
                    self.state = "settings_error"
                self.dialog = None
            return dict(state=self.state, room=self.room, codes=dict(self.codes),
                        expires=self.expires, base=self.base, issued=list(self.issued), recovery_after=dict(self.recovery_after), editing=editing,
                        running=self.process is not None)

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
            profile, base = profile_status()
            self.room, self.codes, self.expires = None, {}, 0
            self.issued = []
            self.recovery_after = {}
            if profile != "saved":
                self.state = "setup_error"
                return
            if not all((ROOT / v / "Scripts/python.exe").is_file()
                       for v in (".venv-livekit", ".venv", ".venv-geometry")):
                self.state = "runtime_error"
                return
            self.base = base
            self.state = "lobby"
            try:
                self.process = spawn("EngageGuard_Host.session", seats, interval, minutes, pipes=True)
            except OSError:
                self.state = "runtime_error"
                return
            threading.Thread(target=self._read, args=(self.process,), daemon=True).start()

    def _read(self, proc):
        outcome = "unexpected"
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
                    elif state in PROGRESS and self.state != "closing":
                        self.state = state
                        if ROOM_RE.fullmatch(data.get("room", "")):
                            self.room = data["room"]
                        self.codes = data.get("codes", {})
                        self.issued = data.get("issued", [])
                        self.recovery_after = data.get("recovery_after", {})
                        self.expires = data.get("expires", 0)
        finally:
            proc.wait()
            with self.lock:
                proc.stdout.close()
                proc.stdin.close()
                self.state, self.process, self.codes = outcome, None, {}
                self.issued = []
                self.recovery_after = {}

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
                proc.stdin.close()  # EOF is the fallback cancellation signal.


host = Host()
atexit.register(host.shutdown)
