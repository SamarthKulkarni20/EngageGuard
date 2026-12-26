"""Incremental IMAGE-mode detection for two clocks, using one persistent worker."""
import asyncio
from dataclasses import dataclass
import json
import time

from src.models.visual_signals import visual_summary

MAX_PENDING = 16
EXTRA_LIMIT = 12  # reserve at least one model slot per seat
MODEL_SLOTS = 32
WINDOW = 10.


@dataclass(eq=False, slots=True)
class Sample:
    elapsed: float
    orientation: tuple
    frame: tuple | None
    detection: dict | None = None
    latency: float = 0.


class SamplingWindow:
    """Release each winner as soon as the grid requiring it closes."""

    def __init__(self, analyzer, allowed, hz):
        self.owner = analyzer
        self.allowed = allowed
        self.hz = hz
        self.model = [None] * MODEL_SLOTS
        self.behaviour = [None] * round(hz*WINDOW)
        self.candidates = set()
        self.tasks = set()
        self.drops = 0
        self.errors = 0
        self.cancelled = False

    def targets(self, elapsed):
        indices = []
        for grid in (self.model, self.behaviour):
            i = min(len(grid)-1, int(elapsed*len(grid)/WINDOW))
            previous = grid[i]
            mid = (i+.5)*WINDOW/len(grid)
            if previous is None or abs(elapsed-mid) < abs(previous.elapsed-mid):
                indices.append((grid, i))
        return indices

    def accept(self, elapsed, orientation, frame, targets):
        sample = Sample(elapsed, orientation, frame)
        for grid, i in targets:
            grid[i] = sample
        self.candidates.add(sample)

    async def _detect(self, sample, queued):
        try:
            if self.cancelled or not self.allowed():
                return
            w, h, raw = sample.frame
            sample.frame = None
            payload = json.dumps({"frame": [w, h]}).encode() + b"\n" + raw
            del raw
            # Check the epoch again inside the worker's lock, immediately before I/O.
            result = await self.owner.geometry_worker.call(
                payload, timeout=8, permitted=lambda: not self.cancelled and self.allowed())
            if result and not self.cancelled and self.allowed():
                sample.detection = result
                sample.latency = time.monotonic()-queued
        except Exception:
            # The next request starts a fresh worker. A failed slot stays missing.
            self.errors += 1
        finally:
            sample.frame = None

    async def flush(self, elapsed=WINDOW):
        if not self.candidates:
            return
        model = set(self.model)
        self.candidates.intersection_update(model.union(self.behaviour))
        # An extra frame that already lost its model slot can leave as soon as
        # its faster slot closes. A model winner is always needed, even if a
        # closer behavioural candidate later arrives. Each frame leaves once.
        for sample in sorted(self.candidates, key=lambda s: (s not in model, s.elapsed)):
            size = len(self.model if sample in model else self.behaviour)
            if int(sample.elapsed*size/WINDOW) >= int(elapsed*size/WINDOW):
                continue
            pending = self.owner.pending_frames
            if sample not in model and len(pending) >= EXTRA_LIMIT:
                self.drops += 1
                sample.frame = None
            else:
                while len(pending) >= MAX_PENDING:
                    await asyncio.wait(pending.copy(), return_when=asyncio.FIRST_COMPLETED)
                if not self.allowed():
                    return
                task = asyncio.create_task(self._detect(sample, time.monotonic()))
                pending.add(task)
                self.tasks.add(task)
                task.add_done_callback(pending.discard)
                task.add_done_callback(self.tasks.discard)
                self.owner.peak_pending_frames = max(self.owner.peak_pending_frames, len(pending))
            self.candidates.discard(sample)

    def discard(self):
        self.cancelled = True
        for sample in self.model + self.behaviour:
            if sample:
                sample.frame = None
        self.candidates.clear()

    async def finish(self):
        async with asyncio.timeout(12):
            await self.flush()
            if self.tasks:
                await asyncio.gather(*self.tasks)
        if not self.allowed():
            return None
        results = [s.detection for s in set(self.model + self.behaviour) if s and s.detection]
        if not results:
            raise RuntimeError("Geometry unavailable")
        names = results[0]["names"]
        def rows(grid):
            return [s.detection if s and s.detection else {} for s in grid]
        dense, model = rows(self.behaviour), rows(self.model)
        measured = sum(bool(r) for r in dense)
        times = [s.elapsed if s else None for s in self.behaviour]
        visual = visual_summary([r.get("values") for r in dense], names, [r.get("pose") for r in dense],
                                timestamps=times, hz=self.hz,
                                track_eyes=False,
                                orientations=[s.orientation if s else None for s in self.behaviour])
        latency = [s.latency for s in self.behaviour if s and s.detection]
        visual.update(
            single_face_samples=sum(r.get("faces") == 1 for r in model),
            geometry_samples=sum(r.get("values") is not None for r in model),
            unprocessed_samples=sum(s is not None and not r for s, r in zip(self.model, model)),
            no_face_samples=sum(r.get("faces") == 0 for r in model),
            multiple_face_samples=sum(r.get("faces", 0) > 1 for r in model),
            behaviour_target_hz=self.hz, behaviour_effective_hz=measured/WINDOW,
            behaviour_samples=measured, behaviour_coverage=round(measured/len(dense), 4),
            behaviour_overload_drops=self.drops, geometry_errors=self.errors,
            behaviour_latency_ms=round(1000*sum(latency)/len(latency), 2) if latency else None,
            behaviour_quality="reduced" if self.drops or self.errors or measured < len(dense) else "full sampling",
        )
        return dict(sequence=[r.get("values") or [None]*52 for r in model], visual=visual,
                    names=names, protocol=results[0]["protocol"],
                    processing_seconds=sum(r["processing_seconds"] for r in results),
                    worker_peak_rss_mib=max((r["worker_peak_rss_mib"] or 0 for r in results), default=0) or None)
