"""Double-click entry point. No LiveKit credentials in this process environment."""
import os
import socket
import sys
import threading
import time
from urllib.request import build_opener, ProxyHandler
import webbrowser
from .access import issue

PORT = 8541
BASE = f"http://127.0.0.1:{PORT}"


def open_when_ready():
    opener = build_opener(ProxyHandler({}))
    for _ in range(120):
        try:
            with opener.open(BASE + "/_stcore/health", timeout=1) as response:
                if response.read(16).strip() == b"ok":
                    webbrowser.open(BASE + "/Meetings?entry=" + issue())
                    return
        except OSError:
            pass
        time.sleep(.5)
    print("Studio did not become ready. Check the launcher window, then double-click Start EngageGuard.cmd again.")


def main():
    import msvcrt
    from pathlib import Path
    for name in list(os.environ):
        if name.startswith("LIVEKIT_"):
            os.environ.pop(name)
    folder = Path(os.environ["LOCALAPPDATA"]) / "EngageGuard"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder/"studio.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            open_when_ready()
            return 0
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", PORT))
            except OSError:
                print("Port 8541 is in use. Close the conflicting service and reopen EngageGuard.")
                return 1
        from streamlit.web import cli
        print("EngageGuard is opening in your browser.", BASE + "/Meetings")
        print("Leave this window open. End your meeting in the app before closing it.")
        threading.Thread(target=open_when_ready, daemon=True).start()
        sys.argv = ["streamlit", "run", "app_final.py", "--server.address=127.0.0.1",
                    f"--server.port={PORT}", "--server.headless=true",
                    "--server.fileWatcherType=none", "--browser.gatherUsageStats=false"]
        return cli.main()


if __name__ == "__main__":
    raise SystemExit(main())
