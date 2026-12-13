"""Run the existing analyzer; stdin STOP/EOF requests graceful cancellation."""
import argparse
import asyncio
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


async def run_analyzer(args, entry):
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(entry(args))

    def watch():
        # The parent owns stdin; EOF also stops the observer on parent exit.
        pending = b''
        while True:
            try:
                chunk = os.read(0, 1024)
            except OSError:
                break
            if not chunk:
                break
            pending = (pending + chunk)[-4096:]
            if b'STOP\n' in pending or b'STOP\r\n' in pending:
                break
        try:
            loop.call_soon_threadsafe(task.cancel)
        except RuntimeError:
            pass

    threading.Thread(target=watch, daemon=True).start()
    try:
        await task
    except asyncio.CancelledError:
        pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--participants', type=int, choices=(2, 3, 4), required=True)
    p.add_argument('--interval', type=int, required=True)
    p.add_argument('--minutes', type=int, required=True)
    p.add_argument('--base', required=True)
    a = p.parse_args()
    if not 15 <= a.interval <= 300 or not 1 <= a.minutes <= 30:
        p.error('Invalid meeting duration or interval.')
    try:
        from livekit_analyzer import main_async
        asyncio.run(run_analyzer(a, main_async))
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        # Do not emit traceback, credentials, or invitation links in error messages.
        print('HOST_ERROR: ' + type(exc).__name__, flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
