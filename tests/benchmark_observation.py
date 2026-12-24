"""Bounded real-time CPU benchmark. Run with .venv-geometry, from the project root."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
from types import SimpleNamespace as S
from unittest.mock import patch

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import livekit_analyzer as engine
from src.models.dense_runtime import DATA
from src.models.dense_worker import peak_rss_mib


def fixture():
    # Only a short loop lives in RAM. Do not write video, identifiers or derived scores.
    train = DATA / "daisee/DAiSEE/DataSet/Train"
    path = sorted(sorted(train.iterdir())[0].rglob("*.avi"))[0]
    cap = cv2.VideoCapture(str(path))
    frames = []
    try:
        for _ in range(12):
            ok, bgr = cap.read()
            assert ok
            rgba = cv2.cvtColor(cv2.resize(bgr, (640, 480)), cv2.COLOR_BGR2RGBA)
            frames.append(S(frame=S(width=640, height=480, data=memoryview(rgba.tobytes())), rotation=0))
    finally:
        cap.release()
    return frames


async def measure(count, hz, windows):
    frames = fixture()
    starts = []

    class Stream:
        def __init__(self, *args, **kwargs):
            self.delay = 6 if windows > 1 and len(starts) < count else 0
            starts.append(time.monotonic())

        async def __aiter__(self):
            if self.delay:
                await asyncio.sleep(self.delay)
            start = time.monotonic()
            for i in range(150):
                await asyncio.sleep(max(0, start + i / 15 - time.monotonic()))
                yield frames[i % len(frames)]

        async def aclose(self):
            pass

    rtc = S(TrackSource=S(SOURCE_CAMERA="cam"), TrackKind=S(KIND_VIDEO="video"),
            VideoStream=Stream, VideoBufferType=S(RGBA=0))
    people = {}
    for i in range(count):
        name = f"P0{i+1}"
        pub = S(source="cam", kind="video", muted=False, subscribed=True, track=object(),
                sid=name + "t", set_subscribed=lambda _: None)
        people[name] = S(identity=name, sid=name, attributes={engine.FLAG: "granted"}, track_publications={"t": pub})
    with tempfile.TemporaryDirectory() as d:
        with patch.object(engine, "ROOT", Path(d)):
            an = engine.Analyzer(rtc, S(remote_participants=people), "benchmark", 15, 120)
        an.behaviour_hz = hz
        an.event = lambda who, what: an.events.append(what)
        queued = []
        put = an.inference_queue.put_nowait

        def put_item(item):
            put(item)
            queued.append(an.inference_queue.qsize())

        an.inference_queue.put_nowait = put_item
        workers = (an.geometry_worker, an.score_worker)

        async def metrics():
            return [await worker.call(b'{"metrics":true}', timeout=15) for worker in workers]

        scheduler = None
        try:
            await an.geometry_worker.call(engine.pack_slots([(640, 480, frames[0].frame.data)] + [None]*31))
            await an.score_worker.call(b'{"verify_only":true}')
            before = await metrics()
            cpu = time.process_time()
            start = time.monotonic()
            an.reconcile()
            post = []
            if windows == 1:
                an._inference_task = asyncio.create_task(an._inference_loop())
                t = time.monotonic()
                await asyncio.gather(*(an.capture(k) for k in people))
                await an.inference_queue.join()
                post.append(time.monotonic() - t - 10)
            else:
                # Cross the second scheduled tick during a late first capture.
                original_add = an.add
                def record(*args, **kwargs):
                    original_add(*args, **kwargs)
                    post.append(time.monotonic()-an.start-an.records[-1]["window_end_sec"])
                an.add = record
                scheduler = asyncio.create_task(an.run())
                while len(an.records) < windows*count and time.monotonic()-start < windows*15+8:
                    if scheduler.done():
                        await scheduler
                        break
                    await asyncio.sleep(.1)
            wall = time.monotonic() - start
            after = await metrics()
            total_cpu = time.process_time() - cpu + sum(b["cpu"]-a["cpu"] for a, b in zip(before, after))
            rows = an.records

            def mean(key, default=0):
                return round(statistics.mean(row.get(key, default) for row in rows), 3)

            print(json.dumps(dict(
                target=hz, people=count, windows=len(rows), scored=sum(r["status"] == "scored" for r in rows),
                skipped=windows*count-len(rows), deferred=an.events.count("scheduled_window_deferred_busy"), failed=sum(r["observation_state"] == "processing_failure" for r in rows),
                rejected=sum(r["invalid_frames"]+r["oversized_rejected"] for r in rows),
                valid=mean("valid_samples"), received=mean("received_samples"),
                hz=mean("behaviour_effective_hz", 3.2), dropped=mean("behaviour_overload_drops"),
                cpu_pct=round(100*total_cpu/wall/os.cpu_count(), 2), cpu_s=round(total_cpu, 2),
                peak_mib=[round(m, 1) for m in [peak_rss_mib(), *[w["peak"] for w in after]]],
                window_q=max(queued, default=0), frame_q=getattr(an, "peak_pending_frames", 0),
                post_s=round(max(post), 3), geometry_s=mean("processing_seconds"),
                analysis_ms=mean("behaviour_latency_ms"),
            )), flush=True)
        finally:
            an.stop()
            if scheduler:
                await asyncio.wait_for(scheduler, 20)
            if an._inference_task:
                await an.inference_queue.put(None)
                await an._inference_task
            await asyncio.gather(*(worker.close() for worker in workers))


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("hz", type=float, choices=[3.2, 6.4, 10, 15])
    parser.add_argument("participants", type=int, choices=[1, 2, 4])
    parser.add_argument("--windows", type=int, choices=[1, 2, 3], default=1)
    args = parser.parse_args()
    async with asyncio.timeout(50 + 15 * args.windows):
        await measure(args.participants, args.hz, args.windows)


if __name__ == "__main__":
    asyncio.run(main())
