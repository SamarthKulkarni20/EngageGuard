"""Single-click entry point. Strips credentials from the Studio process environment."""
import os
from pathlib import Path
import socket
import sys
import threading
import time
from urllib.request import build_opener, ProxyHandler
import webbrowser
from .access import issue

ROOT = Path(__file__).resolve().parents[1]
PORT = 8541
GUEST_PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
SECRET_PREFIXES = ("LIVEKIT_", "NGROK_", "TUNNEL_TOKEN")


def _health_ok(timeout=1):
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(BASE + "/_stcore/health", timeout=timeout) as response:
            return response.read(16).strip() == b"ok"
    except OSError:
        return False


def _port_busy(port):
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return False
        except OSError:
            return True


def check_runtime(root=ROOT):
    """Validate project environments and frozen checkpoint existence (never installs/modifies)."""
    missing_envs = [v for v in (".venv", ".venv-livekit", ".venv-geometry")
                    if not (root / v / "Scripts" / "python.exe").is_file()]
    if missing_envs:
        return False, "Missing Python environment(s): " + ", ".join(missing_envs), []
    warnings = []
    checkpoint = root / "experiments/results/dense_behavioral_full_20261209_130603_175567/candidate.joblib"
    if not checkpoint.is_file():
        warnings.append("Frozen model checkpoint missing — live observation unavailable, history/settings remain usable.")
    data_root = Path(os.environ.get("ENGAGEGUARD_DATA_ROOT", r"D:\EngageGuardData"))
    if not (data_root / "pretrained/face_landmarker_v1.task").is_file():
        warnings.append("Face landmarker asset not found at ENGAGEGUARD_DATA_ROOT — live observation unavailable.")
    return True, "ok", warnings


def open_when_ready():
    for _ in range(120):
        if _health_ok(timeout=1):
            webbrowser.open(BASE + "/Meetings?entry=" + issue())
            return
        time.sleep(.5)
    print("Studio did not become ready. Check the launcher window, then double-click Start EngageGuard.cmd again.")


def main():
    import msvcrt
    for name in list(os.environ):
        if name.startswith(SECRET_PREFIXES):
            os.environ.pop(name)
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        print("LOCALAPPDATA is not set. Run EngageGuard from a standard Windows user session.")
        return 1
    app_file = ROOT / "app_final.py"
    if not app_file.is_file():
        print("Studio entry point is missing:", app_file)
        return 1
    print("[1/5] Checking project environments…")
    ok, msg, warnings = check_runtime(ROOT)
    if not ok:
        print(msg)
        return 1
    print("[2/5] Checking frozen model assets…")
    for w in warnings:
        print("  Warning:", w)
    print("[3/5] Checking existing EngageGuard instance & ports…")
    folder = Path(local_app_data) / "EngageGuard"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "studio.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            if _health_ok(timeout=2):
                print("EngageGuard Studio is already running — opening a fresh workspace tab.")
                webbrowser.open(BASE + "/Meetings?entry=" + issue())
                return 0
            open_when_ready()
            return 0
        if _port_busy(PORT):
            print(f"Port {PORT} is in use by another program. Close the conflicting service and reopen EngageGuard.")
            return 1
        if _port_busy(GUEST_PORT):
            print(f"  Warning: Guest port {GUEST_PORT} is currently busy. Studio will open so you can review settings and history.")
        print("[4/5] Saved settings are loaded on demand inside Meetings.")
        try:
            import streamlit.web.cli as cli
        except ImportError:
            print("Streamlit is missing in .venv. Restore .venv dependencies first.")
            return 1
        print("[5/5] Starting Instructor Studio at", BASE + "/Meetings")
        print("Leave this window open while working. End any active meeting before closing it.")
        threading.Thread(target=open_when_ready, daemon=True).start()
        sys.argv = ["streamlit", "run", str(app_file), "--server.address=127.0.0.1",
                    f"--server.port={PORT}", "--server.headless=true",
                    "--server.fileWatcherType=none", "--browser.gatherUsageStats=false"]
        return cli.main()


if __name__ == "__main__":
    raise SystemExit(main())
