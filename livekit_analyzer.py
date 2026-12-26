"""Consenting adult volunteer demonstration; no raw frame persistence or training."""
import argparse
import asyncio
import datetime as dt
import http.server
import json
import math
import os
from pathlib import Path
import re
import struct
import threading
import time
import uuid

import numpy as np

from meet_invites import make_invites, validate
from src.models.live_sampling import SamplingWindow
from src.dashboard.archive import output_root

ROOT = Path(__file__).resolve().parent
FLAG = 'eg_observation_consent_v2'
GUARD_GRANT = 'eg_observation_generation'
N = 32
WINDOW = 10.
STARTUP_TIMEOUT = 10.
MAX_PIXELS = 640 * 480
MAX_INPUT_PIXELS = 1920 * 1080
MIN_VALID = 24
CHECKPOINT = '7800f7114569f1b838136eae2ca7a715b57902a6fe5593ea9ab9efc303cbed5a'
# WebRTC/LiveKit VideoRotation enum values mapped to np.rot90 clockwise k turns.
_ROT90_K = {1: 3, 2: 2, 3: 1}


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def pseudonym(identity):
    return re.fullmatch(r'P0[1-4]', identity) is not None


def slot_for(elapsed):
    """Assign a real frame to its own interval, including its first half."""
    if not 0 <= elapsed < WINDOW:
        return None
    return int(elapsed * N / WINDOW)


def frame_issue(w, h, raw):
    if type(w) is not int or type(h) is not int or min(w, h) < 1:
        return 'invalid'
    if w * h > MAX_INPUT_PIXELS:
        return 'oversized_rejected'
    expected = w * h * 4
    if not isinstance(raw, (bytes, bytearray, memoryview)) or len(raw) != expected:
        return 'invalid'
    return None


def normalize_frame(w, h, raw, rotation=0):
    """Validate, bounded-resize with the original aspect ratio and orient upright."""
    issue = frame_issue(w, h, raw)
    if issue:
        return None, issue
    resized = w * h > MAX_PIXELS
    rotated = rotation in _ROT90_K
    if not resized and not rotated:
        return (w, h, bytes(raw)), 'ok'
    arr = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4)
    if resized:
        scale = (MAX_PIXELS / (w * h)) ** 0.5
        nw = max(2, min(w, int(w * scale) & ~1))
        nh = max(2, min(h, int(h * scale) & ~1))
        while nw * nh > MAX_PIXELS and nw > 2 and nh > 2:
            nw = max(2, nw - 2)
            nh = max(2, nh - 2)
        if nw * nh > MAX_PIXELS:
            return None, 'invalid'
        yi = np.linspace(0, h - 1, nh).astype(np.intp)
        xi = np.linspace(0, w - 1, nw).astype(np.intp)
        arr = arr[np.ix_(yi, xi)]
    if rotated:
        arr = np.rot90(arr, k=_ROT90_K[rotation])
    arr = np.ascontiguousarray(arr)
    out_h, out_w = arr.shape[:2]
    tag = 'resized_rotated' if (resized and rotated) else ('resized' if resized else 'rotated')
    return (int(out_w), int(out_h), arr.tobytes()), tag


def pack_slots(slots):
    if len(slots) != N:
        raise ValueError('Expected 32 slots')
    shapes = []
    parts = []
    for f in slots:
        if f is None:
            shapes.append(None)
            continue
        w, h, b = f
        if min(w, h) < 1 or w * h > MAX_PIXELS or len(b) != w * h * 4:
            raise ValueError('Invalid frame')
        shapes.append([w, h])
        parts.append(b)
    return json.dumps(shapes).encode() + b'\n' + b''.join(parts)


def blank(reason, *, observation_state='insufficient_received_frames', received=0):
    return dict(
        valid_samples=0,
        coverage=0.,
        camera_coverage=round(received / N, 4),
        face_detection_coverage=None,
        risk_score=None,
        threshold_alert=None,
        status='insufficient_observation',
        observation_state=observation_state,
        behavior={},
        reason=reason,
        processing_seconds=0.,
        worker_peak_rss_mib=None,
        sampled_blink_events=None, yaw_deg=None, pitch_deg=None, roll_deg=None,
        mean_head_angle_change_deg=None, eye_valid_seconds=None, eye_coverage=None,
    )


def consent(p):
    return p is not None and pseudonym(p.identity) and p.attributes.get(FLAG) == 'granted'


def _worker_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(('LIVEKIT_', 'NGROK_', 'TUNNEL_TOKEN'))}
    env.update(OMP_NUM_THREADS='4', MKL_NUM_THREADS='4')
    return env


async def worker(envname, module, payload, timeout=35):
    exe = ROOT / envname / 'Scripts/python.exe'
    p = await asyncio.create_subprocess_exec(
        str(exe), '-m', module, cwd=str(ROOT), env=_worker_env(),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(p.communicate(payload), timeout)
        if p.returncode:
            raise RuntimeError(module + ' failed (exit ' + str(p.returncode) + ')')
        return json.loads(out)
    finally:
        if p.returncode is None:
            try:
                p.kill()
            except ProcessLookupError:
                pass
            await asyncio.wait_for(p.wait(), 5)


_DEFAULT_WORKER = worker


class PersistentWorker:
    """Long-lived worker subprocess using 4-byte big-endian length framing (no model reloads)."""

    def __init__(self, envname, module):
        self.envname = envname
        self.module = module
        self._proc = None
        self._stderr_task = None
        self._lock = asyncio.Lock()

    async def _ensure_started(self):
        if self._proc is not None and self._proc.returncode is None:
            return
        exe = ROOT / self.envname / 'Scripts/python.exe'
        self._proc = await asyncio.create_subprocess_exec(
            str(exe), '-u', '-m', self.module, '--serve', cwd=str(ROOT), env=_worker_env(),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        proc = self._proc

        async def _drain_stderr():
            try:
                while await proc.stderr.read(4096):
                    pass
            except Exception:
                pass

        self._stderr_task = asyncio.create_task(_drain_stderr())

    async def _kill(self):
        proc, task = self._proc, self._stderr_task
        self._proc = None
        self._stderr_task = None
        if proc is not None and proc.returncode is None:
            if proc.stdin is not None:
                proc.stdin.close()
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except (TimeoutError, asyncio.TimeoutError):
                pass
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def call(self, payload, timeout=35, *, permitted=None):
        async with self._lock:
            if permitted and not permitted():
                return None
            await self._ensure_started()
            if permitted and not permitted():
                return None
            proc = self._proc
            try:
                async def _exchange():
                    proc.stdin.write(struct.pack('>I', len(payload)))
                    proc.stdin.write(payload)
                    await proc.stdin.drain()
                    hdr = await proc.stdout.readexactly(4)
                    (length,) = struct.unpack('>I', hdr)
                    if length > 8 * 1024 * 1024:
                        raise ValueError('Oversized worker reply')
                    body = await proc.stdout.readexactly(length)
                    return json.loads(body)

                return await asyncio.wait_for(_exchange(), timeout)
            except (Exception, asyncio.CancelledError):
                await self._kill()
                raise

    async def close(self):
        async with self._lock:
            proc = self._proc
            if proc is not None and proc.returncode is None and proc.stdin is not None:
                try:
                    proc.stdin.write(struct.pack('>I', 0))
                    await asyncio.wait_for(proc.stdin.drain(), 2)
                    proc.stdin.close()
                    await asyncio.wait_for(proc.wait(), 3)
                except Exception:
                    pass
            await self._kill()


class Analyzer:
    def __init__(self, rtc, room, name, interval, duration):
        self.rtc = rtc
        self.room = room
        self.name = name
        self.interval = interval
        self.duration = duration
        self.start = time.monotonic()
        self.started_at = utc()
        self.stopped = False
        self.recovery_deadline = None
        self.verify_recovery = None
        self.recovery_task = None
        self.guard_events = []
        self.guard_status = {}
        self.jobs = {}
        self.instances = {}
        self.epochs = {}
        self.next_due = {}
        self.waiting_since = {}
        self.requested = set()
        self.refresh_due = {}
        self.records = []
        self.events = []
        self.state = {}
        self.diagnostics = {}
        self.window_seq = {}
        self.serial = asyncio.Lock()
        self.behaviour_hz = 10.
        self.pending_frames = set()
        self.peak_pending_frames = 0
        self.deferred = set()
        self.inference_queue = asyncio.Queue(maxsize=4)
        self.geometry_worker = PersistentWorker('.venv-geometry', 'src.models.live_geometry_worker')
        self.score_worker = PersistentWorker('.venv', 'src.models.live_score_worker')
        self._inference_task = None
        self.counter = 0
        self.out = output_root(ROOT) / 'live_meetings' / f'{name}.json'
        self.out.parent.mkdir(parents=True, exist_ok=True)

    def _diag(self, identity):
        return self.diagnostics.setdefault(identity, dict(
            camera_status='off',
            observation_state='permission_missing',
            progress_slots=0,
            received_samples=None,
            valid_samples=None,
            resized_frames=0,
            rotated_frames=0,
            oversized_rejected=0,
            invalid_frames=0,
            detected_resolution=None,
            processed_resolution=None,
            startup_wait_sec=None,
            last_success_at=None,
            last_reason=None,
        ))

    def event(self, identity, action):
        self.events.append(dict(at=utc(), participant=identity, event=action))
        self.events = self.events[-200:]
        print(f'{identity}: {action}', flush=True)

    def publication(self, p):
        if not consent(p):
            return None
        cams = [
            pub for pub in p.track_publications.values()
            if pub.source == self.rtc.TrackSource.SOURCE_CAMERA
            and pub.kind == self.rtc.TrackKind.KIND_VIDEO
            and not pub.muted
        ]
        return cams[0] if len(cams) == 1 else None

    @property
    def recovering(self):
        return self.recovery_deadline is not None

    def current(self, identity):
        return None if self.recovering else self.room.remote_participants.get(identity)

    def allowed(self, identity, participant_sid, track_sid, expected_epoch=None):
        p = self.current(identity)
        pub = self.publication(p)
        epoch_ok = expected_epoch is None or self.epochs.get(identity, 0) == expected_epoch
        return (
            not self.stopped
            and epoch_ok
            and consent(p)
            and p.sid == participant_sid
            and pub is not None
            and pub.sid == track_sid
            and pub.track is not None
            and pub.subscribed
        )

    @staticmethod
    def _clear_window(item):
        # Both raw slots and the optional prepared geometry can own buffers.
        item[7].clear()
        if len(item) > 10 and isinstance(item[10], dict):
            item[10].clear()

    def _invalidate(self, identity, reason):
        if reason in ('permission_changed', 'permission_denied', 'disconnected', 'participant_absent', 'new_instance'):
            self.refresh_due.pop(identity, None)
            instance = self.state.get(identity, {}).get('participant_instance')
            state = 'disabled' if reason.startswith('permission') else 'disconnected'
            for channel in self.guard_status.get(instance, {}).values():
                if channel['state'] != state:
                    channel.update(state=state, at=utc())
                channel.pop('page_state', None)
            # Remove queued work for this connection immediately. The consumer
            # already checks the epoch before and after any in-flight worker call.
            for _ in range(self.inference_queue.qsize()):
                item = self.inference_queue.get_nowait()
                if item is not None and item[0] == identity:
                    self._clear_window(item)
                else:
                    self.inference_queue.put_nowait(item)
                self.inference_queue.task_done()
            self.deferred.discard(identity)
        self.epochs[identity] = self.epochs.get(identity, 0) + 1
        task = self.jobs.get(identity)
        if task is not None and not task.done() and not task.cancelling():
            task.cancel()
            self.event(identity, 'window_cancelled_' + reason)

    def cancel(self, identity, reason):
        self._invalidate(identity, reason)

    def on_change(self, *_):
        self.reconcile()

    def _superseded(self, participant):
        current = self.current(participant.identity)
        return current is not None and current.sid != participant.sid

    def on_attrs(self, changed, p):
        if self._superseded(p):
            return
        if FLAG in changed or GUARD_GRANT in changed:
            if self.state.get(p.identity, {}).get('permission') and not consent(p):
                self.event(p.identity, 'permission_withdrawn')
            self._invalidate(p.identity, 'permission_changed')
            if not consent(p):
                self.next_due.pop(p.identity, None)
                self.waiting_since.pop(p.identity, None)
        self.reconcile()

    def on_leave(self, p):
        if self._superseded(p):
            return
        self._invalidate(p.identity, 'disconnected')
        self.next_due.pop(p.identity, None)
        self.waiting_since.pop(p.identity, None)
        self.diagnostics.pop(p.identity, None)
        self.reconcile()

    def on_track_lost(self, track, pub, p):
        if self._superseded(p):
            return
        if pub.source == self.rtc.TrackSource.SOURCE_CAMERA:
            self.requested.discard((p.sid, pub.sid))
            self._invalidate(p.identity, 'track_lost')
        self.reconcile()

    def on_mute(self, p, pub):
        if self._superseded(p):
            return
        if pub.source == self.rtc.TrackSource.SOURCE_CAMERA:
            self._invalidate(p.identity, 'camera_muted')
        self.reconcile()

    def on_unpublish(self, pub, p):
        if self._superseded(p):
            return
        if pub.source == self.rtc.TrackSource.SOURCE_CAMERA:
            self._invalidate(p.identity, 'camera_unpublished')
        self.reconcile()

    def stop(self, *_):
        self.stopped = True
        for channels in self.guard_status.values():
            for status in channels.values():
                status.pop('page_state', None)
                if status['state'] not in ('disabled', 'disconnected'):
                    status.update(state='disconnected', at=utc())
        for i in list(self.jobs):
            self.cancel(i, 'observer_stopped')

    def on_reconnecting(self, *_):
        if self.recovery_task and not self.recovery_task.done():
            self.recovery_task.cancel()
        if self.stopped or self.recovering:
            return
        # The SDK may temporarily expose stale participant attributes. Pause
        # acquisition and discard unfinished work, without closing the room.
        self.recovery_deadline = time.monotonic() + 75
        self.event('observer', 'reconnecting')
        for identity in set(self.state) | set(self.jobs):
            self.cancel(identity, 'disconnected')
        self.requested.clear()
        self.next_due.clear()
        self.waiting_since.clear()
        self.state.clear()

    def on_reconnected(self, *_):
        if self.stopped or not self.recovering:
            return
        if self.verify_recovery:
            if not self.recovery_task or self.recovery_task.done() or self.recovery_task.cancelling():
                self.recovery_task = asyncio.create_task(self._verify_recovery())
        else:
            self._resume()

    async def _verify_recovery(self):
        try:
            remaining = self.recovery_deadline - time.monotonic()
            await asyncio.wait_for(self.verify_recovery(), max(0, remaining))
        except asyncio.CancelledError:
            raise
        except Exception:
            # Keep acquisition disabled while a failed recovery is unresolved.
            self.event('observer', 'recovery_verification_failed')
            return
        if self.recovery_task is asyncio.current_task():
            self._resume()

    def _resume(self):
        if self.stopped or not self.recovering or time.monotonic() >= self.recovery_deadline:
            return
        self.recovery_deadline = None
        self.event('observer', 'reconnected')
        self.reconcile()

    def register(self):
        owner = self.room
        def active(callback):
            def handle(*args):
                if self.room is owner:
                    callback(*args)
            return handle

        for event, callback in [
            ('participant_connected', self.on_change),
            ('participant_disconnected', self.on_leave),
            ('participant_attributes_changed', self.on_attrs),
            ('track_published', self.on_change),
            ('track_unpublished', self.on_unpublish),
            ('track_subscribed', self.on_change),
            ('track_unsubscribed', self.on_track_lost),
            ('track_muted', self.on_mute),
            ('track_unmuted', self.on_change),
            ('reconnecting', self.on_reconnecting),
            ('reconnected', self.on_reconnected),
            ('disconnected', self.stop),
        ]:
            owner.on(event, active(callback))

    def reconcile(self):
        if self.stopped or self.recovering:
            return
        state = {}
        seen = set()
        now = time.monotonic()
        for identity, p in list(self.room.remote_participants.items()):
            if not pseudonym(identity):
                continue
            pub = self.publication(p)
            permitted = consent(p)
            for q in p.track_publications.values():
                k = (p.sid, q.sid)
                seen.add(k)
                want = pub is not None and q.sid == pub.sid
                if want and k not in self.requested:
                    q.set_subscribed(True)
                    self.requested.add(k)
                    # Legacy or external senders may publish a low-resolution
                    # thumbnail alongside the camera. Prefer the full layer.
                    if getattr(q, 'simulcasted', False) and hasattr(q, 'set_video_quality'):
                        try:
                            q.set_video_quality(self.rtc.VideoQuality.VIDEO_QUALITY_HIGH)
                        except (AttributeError, ValueError, RuntimeError):
                            self.event(identity, 'camera_quality_request_unavailable')
                elif not want and (k in self.requested or q.subscribed):
                    q.set_subscribed(False)
                    self.requested.discard(k)
            ready = bool(pub is not None and pub.track is not None and pub.subscribed)
            key = (identity, p.sid)
            if key not in self.instances:
                self.instances[key] = f'{identity}-{1 + sum(k[0] == identity for k in self.instances):02d}'
                # Bump epoch whenever a participant reconnects under a new session instance.
                self._invalidate(identity, 'new_instance')
                self.diagnostics.pop(identity, None)
                self.next_due.pop(identity, None)
                self.waiting_since.pop(identity, None)
            diag = self._diag(identity)
            if not permitted:
                diag['camera_status'] = 'not_subscribed'
                diag['observation_state'] = 'permission_missing'
                diag['progress_slots'] = 0
                self.cancel(identity, 'permission_denied')
                self.next_due.pop(identity, None)
                self.waiting_since.pop(identity, None)
            elif not ready:
                diag['camera_status'] = 'subscribing' if pub is not None else 'off'
                diag['observation_state'] = 'waiting_for_camera'
                diag['progress_slots'] = 0
                # Do NOT burn the first scheduled window while waiting for the student camera.
                self.waiting_since.setdefault(identity, now)
                if identity not in self.jobs:
                    self.next_due.pop(identity, None)
                if now - self.waiting_since[identity] >= self.interval and identity not in self.jobs:
                    self.waiting_since[identity] = now
                    self.add(identity, now - WINDOW, blank('camera_unavailable_throughout_window', observation_state='camera_unavailable'), 0)
            else:
                diag['camera_status'] = 'ready'
                self.waiting_since.pop(identity, None)
                if identity not in self.next_due:
                    self.next_due[identity] = max(now + 1.5, self.refresh_due.get(identity, 0.))
            state[identity] = dict(
                permission=permitted,
                camera_ready=ready,
                participant_instance=self.instances[key],
                diagnostics=dict(diag),
            )
        self.requested.intersection_update(seen)
        for identity in set(self.state) - set(state):
            self.cancel(identity, 'participant_absent')
            self.next_due.pop(identity, None)
            self.waiting_since.pop(identity, None)
            self.diagnostics.pop(identity, None)
        for identity, s in state.items():
            prev = self.state.get(identity)
            if prev is None or prev['permission'] != s['permission'] or prev['camera_ready'] != s['camera_ready']:
                self.event(
                    identity,
                    'permission_' + ('granted' if s['permission'] else 'denied')
                    + '_camera_' + ('ready' if s['camera_ready'] else 'unavailable'),
                )
        self.state = state

    def save(self):
        # Refresh live diagnostics snapshot into self.state before writing.
        for identity, s in list(self.state.items()):
            if identity in self.diagnostics:
                s['diagnostics'] = dict(self.diagnostics[identity])
        doc = dict(
            scope='controlled consenting adult volunteer live engineering demonstration; uncalibrated scores; not accuracy validation',
            room=self.name,
            started_at=self.started_at,
            updated_at=utc(),
            active=not self.stopped,
            interval_seconds=self.interval,
            window_seconds=WINDOW,
            checkpoint_sha256=CHECKPOINT,
            participants=self.state,
            records=self.records,
            events=self.events,
            guard_events=self.guard_events,
            guard_status=self.guard_status,
            raw_frames_saved=False,
        )
        temp = self.out.with_suffix('.' + uuid.uuid4().hex + '.tmp')
        try:
            temp.write_text(json.dumps(doc, indent=2, allow_nan=False), encoding='utf-8')
            for attempt in range(5):
                try:
                    os.replace(temp, self.out)
                    return True
                except PermissionError:
                    if attempt == 4:
                        if self.stopped:
                            raise
                        return False
                    time.sleep(.05)
        finally:
            temp.unlink(missing_ok=True)

    def add(self, identity, start, row, captured, meta=None, *, expected_epoch=None, scheduled_start=None, startup_wait_sec=None):
        p = self.current(identity)
        if p is None:
            return
        epoch = self.epochs.get(identity, 0) if expected_epoch is None else expected_epoch
        if expected_epoch is not None and self.epochs.get(identity, 0) != expected_epoch:
            return
        self.counter += 1
        instance = self.instances[(identity, p.sid)]
        seq_idx = self.window_seq.get(instance, 0)
        self.window_seq[instance] = seq_idx + 1
        extra = dict(meta or {})
        rec = dict(
            row,
            student_id=identity,
            participant_instance=instance,
            capture_epoch=epoch,
            window_index=seq_idx,
            session_id=self.name,
            clip_id=f'{self.name}:{identity}:{self.counter:04}',
            window_start_sec=round(max(0.0, start - self.start), 3),
            window_end_sec=round(max(0.0, start - self.start) + WINDOW, 3),
            scheduled_start_sec=round(max(0.0, scheduled_start - self.start), 3) if scheduled_start is not None else round(max(0.0, start - self.start), 3),
            startup_wait_sec=round(max(0.0, startup_wait_sec), 3) if startup_wait_sec is not None else None,
            received_samples=captured,
            completed_at=utc(),
            **extra,
        )
        self.records.append(rec)
        diag = self._diag(identity)
        diag['received_samples'] = captured
        diag['valid_samples'] = row.get('valid_samples')
        diag['observation_state'] = row.get('observation_state', row['status'])
        diag['last_reason'] = row.get('reason')
        diag['startup_wait_sec'] = rec['startup_wait_sec']
        diag['progress_slots'] = 0
        if row['status'] == 'scored':
            diag['last_success_at'] = rec['completed_at']
        self.event(identity, 'window_' + row['status'])
        self.save()

    async def _run_geometry(self, payload):
        if worker is not _DEFAULT_WORKER:
            return await worker('.venv-geometry', 'src.models.live_geometry_worker', payload)
        return await self.geometry_worker.call(payload, timeout=35)

    async def _run_score(self, payload):
        if worker is not _DEFAULT_WORKER:
            return await worker('.venv', 'src.models.live_score_worker', payload)
        return await self.score_worker.call(payload, timeout=35)

    async def _process_window(self, identity, sid, track_sid, capture_epoch, scheduled_start, start, startup_wait_sec, slots, captured, meta, prepared=None):
        diag = self._diag(identity)
        if not self.allowed(identity, sid, track_sid, expected_epoch=capture_epoch):
            slots.clear()
            return
        diag['observation_state'] = 'processing'
        try:
            async with self.serial:
                if not self.allowed(identity, sid, track_sid, expected_epoch=capture_epoch):
                    return
                if prepared is None:
                    payload = pack_slots(slots)
                    slots.clear()
                    try:
                        geom = await self._run_geometry(payload)
                    finally:
                        del payload
                else:
                    geom = prepared
                if not self.allowed(identity, sid, track_sid, expected_epoch=capture_epoch):
                    return
                visual = dict(geom.get('visual', {}))
                seq = geom.get('sequence') or []
                # Count actual full finite 52-coefficient rows from the sequence itself.
                valid_count = sum(
                    isinstance(r, list) and len(r) == 52 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in r)
                    for r in seq
                )
                if captured < MIN_VALID:
                    row = dict(
                        valid_samples=valid_count,
                        coverage=round(valid_count / N, 4),
                        camera_coverage=round(captured / N, 4),
                        face_detection_coverage=round(valid_count / captured, 4) if captured else None,
                        risk_score=None,
                        threshold_alert=None,
                        status='insufficient_observation',
                        observation_state='partial_observation' if valid_count > 0 else 'insufficient_received_frames',
                        behavior={},
                        processing_seconds=geom.get('processing_seconds', 0.),
                        worker_peak_rss_mib=geom.get('worker_peak_rss_mib'),
                        **visual,
                    )
                    reason = f'Only {captured}/32 camera slots filled (24 required).'
                    if meta.get('oversized_rejected'):
                        reason += f" {meta['oversized_rejected']} extreme-resolution frame(s) rejected."
                    if meta.get('invalid_frames'):
                        reason += f" {meta['invalid_frames']} invalid frame(s) ignored."
                    if valid_count > 0:
                        reason += f' Partial visual measurements retained from {valid_count} single-face samples.'
                    row['reason'] = reason
                    self.add(identity, start, row, captured, meta, expected_epoch=capture_epoch,
                             scheduled_start=scheduled_start, startup_wait_sec=startup_wait_sec)
                    return

                row = await self._run_score(json.dumps(geom).encode())
                row.update(visual)
                row['camera_coverage'] = round(captured / N, 4)
                row['face_detection_coverage'] = round(row['valid_samples'] / captured, 4) if captured else None
                if row['status'] == 'scored':
                    row['observation_state'] = 'complete_observation'
                else:
                    row['observation_state'] = 'partial_observation' if row['valid_samples'] > 0 else 'insufficient_facial_detections'
                    row['reason'] = (
                        f"Only {row['valid_samples']} usable single-face samples (24 required). "
                        f"No face in {row['no_face_samples']} samples, multiple faces in {row['multiple_face_samples']}."
                    )
                del geom
                if not self.allowed(identity, sid, track_sid, expected_epoch=capture_epoch):
                    return
                self.add(identity, start, row, captured, meta, expected_epoch=capture_epoch,
                         scheduled_start=scheduled_start, startup_wait_sec=startup_wait_sec)
        except Exception as exc:
            if self.allowed(identity, sid, track_sid, expected_epoch=capture_epoch):
                self.event(identity, 'window_error_' + type(exc).__name__)
                self.add(
                    identity, start,
                    blank(f'Processing failed ({type(exc).__name__}).', observation_state='processing_failure', received=captured),
                    captured, meta, expected_epoch=capture_epoch,
                    scheduled_start=scheduled_start, startup_wait_sec=startup_wait_sec,
                )
        finally:
            slots.clear()

    async def _inference_loop(self):
        while True:
            item = await self.inference_queue.get()
            if item is None:
                self.inference_queue.task_done()
                return
            try:
                await self._process_window(*item)
            finally:
                self._clear_window(item)
                self.inference_queue.task_done()

    def _refresh_silent_camera(self, p, pub, epoch):
        # One observer-side refresh after a full startup timeout. Reconciliation
        # rechecks consent and track identity before requesting another subscription.
        identity = p.identity
        if not self.allowed(identity, p.sid, pub.sid, expected_epoch=epoch):
            return
        try:
            pub.set_subscribed(False)
        except (ValueError, RuntimeError):
            self.event(identity, 'camera_refresh_failed')
            return
        self.requested.discard((p.sid, pub.sid))
        self.refresh_due[identity] = self.next_due.get(identity, time.monotonic()+self.interval)
        self.event(identity, 'camera_refresh_requested')

    async def capture(self, identity):
        attempt_start = time.monotonic()
        self.refresh_due.pop(identity, None)
        startup_deadline = attempt_start + STARTUP_TIMEOUT
        p = self.current(identity)
        if not consent(p):
            return
        sid = p.sid
        capture_epoch = self.epochs.get(identity, 0)
        pub = self.publication(p)
        diag = self._diag(identity)
        self.event(identity, 'window_attempt_started')
        # Wait for subscribed camera within bounded startup budget (never wait indefinitely).
        while pub is None or pub.track is None or not pub.subscribed:
            diag['observation_state'] = 'waiting_for_camera'
            remaining = startup_deadline - time.monotonic()
            if remaining <= 0:
                p_cur = self.current(identity)
                if self.epochs.get(identity, 0) == capture_epoch and not self.stopped and consent(p_cur) and p_cur.sid == sid:
                    self.add(identity, attempt_start, blank('camera_unavailable_throughout_window', observation_state='camera_unavailable'),
                             0, expected_epoch=capture_epoch, scheduled_start=attempt_start, startup_wait_sec=STARTUP_TIMEOUT)
                return
            await asyncio.sleep(min(.15, remaining))
            p = self.current(identity)
            if self.stopped or self.epochs.get(identity, 0) != capture_epoch or not consent(p) or p.sid != sid:
                return
            pub = self.publication(p)
        track_sid = pub.sid
        slots = [None] * N
        distances = [float('inf')] * N
        def permitted():
            return self.allowed(identity, sid, track_sid, expected_epoch=capture_epoch)
        # One-shot/custom workers retain the original 32-slot packet contract.
        sampling = (SamplingWindow(self, permitted, self.behaviour_hz)
                    if worker is _DEFAULT_WORKER and self.behaviour_hz > N/WINDOW else None)
        oversized_rejected = 0
        invalid_frames = 0
        resized_frames = 0
        rotated_frames = 0
        inspected_frames = 0
        last_arrival = None
        max_gap = 0.
        source_res = None
        processed_res = None
        frame_start = None
        first_frame_event = asyncio.Event()
        diag['observation_state'] = 'waiting_for_camera'
        diag['progress_slots'] = 0
        stream = self.rtc.VideoStream(pub.track, capacity=2, format=self.rtc.VideoBufferType.RGBA)

        async def receive():
            nonlocal oversized_rejected, invalid_frames, resized_frames, rotated_frames, inspected_frames
            nonlocal source_res, processed_res, frame_start, last_arrival, max_gap
            async for event in stream:
                if not self.allowed(identity, sid, track_sid, expected_epoch=capture_epoch):
                    return
                now = time.monotonic()
                if frame_start is None:
                    # Strictly reject arrivals at or after the startup deadline.
                    if now >= startup_deadline:
                        return
                else:
                    # Never extend an active 10-second observation window for mid-window frame loss.
                    elapsed = now - frame_start
                    if elapsed >= WINDOW:
                        return
                inspected_frames += 1
                if last_arrival is not None:
                    max_gap = max(max_gap, now-last_arrival)
                last_arrival = now
                f = event.frame
                w, h = f.width, f.height
                rot = getattr(event, 'rotation', 0) or 0
                # Count invalid arrivals even if the slot already has a better candidate.
                issue = frame_issue(w, h, f.data)
                if issue:
                    if issue == 'oversized_rejected':
                        oversized_rejected += 1
                        diag['oversized_rejected'] += 1
                    else:
                        invalid_frames += 1
                        diag['invalid_frames'] += 1
                    continue
                if frame_start is not None:
                    elapsed = now - frame_start
                    i = slot_for(elapsed)
                    if i is None:
                        return
                    distance = abs(elapsed - (i + .5) * WINDOW / N)
                else:
                    i, elapsed, distance = 0, 0., .5 * WINDOW / N
                if sampling:
                    await sampling.flush(elapsed)
                    if not permitted():
                        return
                    targets = sampling.targets(elapsed)
                    if not targets:
                        continue
                elif distance >= distances[i]:
                    continue
                norm, tag = normalize_frame(w, h, f.data, rotation=rot)
                if norm is None:
                    if tag == 'oversized_rejected':
                        oversized_rejected += 1
                        diag['oversized_rejected'] += 1
                    else:
                        invalid_frames += 1
                        diag['invalid_frames'] += 1
                    continue
                if frame_start is None:
                    frame_start = now
                    diag['observation_state'] = 'capturing'
                    diag['startup_wait_sec'] = round(max(0.0, frame_start - attempt_start), 3)
                    self.event(identity, 'window_started')
                    first_frame_event.set()
                source_res = f'{w}x{h}'
                processed_res = f'{norm[0]}x{norm[1]}'
                diag['detected_resolution'] = source_res
                diag['processed_resolution'] = processed_res
                if 'resized' in tag:
                    resized_frames += 1
                    diag['resized_frames'] += 1
                if 'rotated' in tag:
                    rotated_frames += 1
                    diag['rotated_frames'] += 1
                if sampling:
                    sampling.accept(elapsed, (rot, w > h), norm, targets)
                    slots[i] = True  # Presence only, never enqueue another RGBA window.
                else:
                    slots[i] = norm
                    distances[i] = distance
                diag['progress_slots'] = sum(x is not None for x in slots)

        task = asyncio.create_task(receive())
        try:
            # Phase A: Wait up to startup_deadline for the FIRST valid normalized frame.
            remaining_startup = max(0.0, startup_deadline - time.monotonic())
            try:
                await asyncio.wait_for(first_frame_event.wait(), timeout=remaining_startup)
            except (TimeoutError, asyncio.TimeoutError):
                pass
            # Phase B: If a valid frame started the clock, collect for exactly WINDOW seconds.
            if frame_start is not None:
                remaining_window = max(0.0, frame_start + WINDOW - time.monotonic())
                await asyncio.sleep(remaining_window)
        finally:
            task.cancel()
            result = await asyncio.gather(task, return_exceptions=True)
            if sampling and (not permitted() or asyncio.current_task().cancelling() or
                             (result and isinstance(result[0], Exception))):
                sampling.discard()
            await asyncio.wait_for(stream.aclose(), 3)
        try:
            if result and isinstance(result[0], Exception):
                raise RuntimeError('Video reader failed')
            if not self.allowed(identity, sid, track_sid, expected_epoch=capture_epoch):
                return
            captured = sum(f is not None for f in slots)
            startup_wait_sec = round(max(0.0, frame_start - attempt_start), 3) if frame_start is not None else round(STARTUP_TIMEOUT, 3)
            actual_start = frame_start if frame_start is not None else attempt_start
            meta = dict(
                source_resolution=source_res,
                processed_resolution=processed_res,
                resized_frames=resized_frames,
                rotated_frames=rotated_frames,
                oversized_rejected=oversized_rejected,
                invalid_frames=invalid_frames,
                inspected_frames=inspected_frames,
                longest_arrival_gap_sec=round(max(max_gap, frame_start+WINDOW-last_arrival),3)
                    if frame_start is not None else None,
            )
            if captured == 0:
                if oversized_rejected:
                    reason = f'frames_exceeded_input_limit ({oversized_rejected} rejected over 1920x1080)'
                elif invalid_frames:
                    reason = f'no_valid_frames_before_startup_timeout ({invalid_frames} invalid frame(s))'
                else:
                    reason = 'no_valid_frames_before_startup_timeout'
                self.add(identity, actual_start, blank(reason, observation_state='insufficient_received_frames', received=0),
                         0, meta, expected_epoch=capture_epoch, scheduled_start=attempt_start, startup_wait_sec=startup_wait_sec)
                if not inspected_frames:
                    self._refresh_silent_camera(p, pub, capture_epoch)
                return
            prepared = None
            if sampling:
                try:
                    prepared = await sampling.finish()
                except Exception as exc:
                    if permitted():
                        self.add(identity, actual_start,
                                 blank(f'Geometry failed ({type(exc).__name__}).',
                                       observation_state='processing_failure', received=captured),
                                 captured, meta, expected_epoch=capture_epoch, scheduled_start=attempt_start,
                                 startup_wait_sec=startup_wait_sec)
                    return
                finally:
                    sampling.discard()
                if not permitted() or prepared is None:
                    return
                slots.clear()
            if self._inference_task is not None and not self._inference_task.done():
                item = (identity, sid, track_sid, capture_epoch, attempt_start, actual_start, startup_wait_sec, list(slots), captured, meta, prepared)
                slots.clear()
                try:
                    self.inference_queue.put_nowait(item)
                    diag['observation_state'] = 'queued'
                except asyncio.QueueFull:
                    self._clear_window(item)
                    self.add(
                        identity, actual_start,
                        blank('Processing queue full under load; window skipped.', observation_state='processing_failure', received=captured),
                        captured, meta, expected_epoch=capture_epoch, scheduled_start=attempt_start, startup_wait_sec=startup_wait_sec,
                    )
            else:
                await self._process_window(identity, sid, track_sid, capture_epoch, attempt_start, actual_start, startup_wait_sec, slots, captured, meta, prepared)
        finally:
            slots.clear()

    async def _warm_geometry(self):
        # Start the detector before the first burst of frames. No camera data
        # or subscription is needed for the worker's existing metrics request.
        try:
            await self.geometry_worker.call(b'{"metrics":true}', timeout=15)
        except Exception:
            self.event('observer', 'geometry_warmup_failed')

    async def run(self):
        self.event('observer', 'connected')
        self.save()
        warmup = asyncio.create_task(self._warm_geometry())
        self._inference_task = asyncio.create_task(self._inference_loop())
        try:
            while not self.stopped and time.monotonic() - self.start < self.duration and len(self.records) < 120:
                self.reconcile()
                now = time.monotonic()
                if self.recovering and now >= self.recovery_deadline:
                    self.event('observer', 'reconnection_timeout')
                    break
                for identity, task in list(self.jobs.items()):
                    if task.done():
                        self.jobs.pop(identity)
                        if not task.cancelled() and task.exception() is not None:
                            self.event(identity, 'window_error_' + type(task.exception()).__name__)
                for identity, due in list(self.next_due.items()):
                    if now >= due:
                        if identity in self.jobs:
                            # A late first frame can run into the next 15-second tick.
                            # Keep one due attempt pending instead of losing a whole interval.
                            if identity not in self.deferred:
                                self.event(identity, 'scheduled_window_deferred_busy')
                                self.deferred.add(identity)
                            continue
                        self.next_due[identity] = (now if identity in self.deferred else due) + self.interval
                        self.deferred.discard(identity)
                        if self.next_due[identity] <= now:
                            self.next_due[identity] = now + self.interval
                        if consent(self.current(identity)):
                            self.jobs[identity] = asyncio.create_task(self.capture(identity))
                self.save()
                await asyncio.sleep(.5)
        finally:
            self.stop()
            if self.recovery_task:
                self.recovery_task.cancel()
                await asyncio.gather(self.recovery_task, return_exceptions=True)
            await asyncio.gather(*self.jobs.values(), return_exceptions=True)
            self.jobs.clear()
            if self._inference_task is not None:
                self._inference_task.cancel()
                await asyncio.gather(self._inference_task, return_exceptions=True)
                self._inference_task = None
                while not self.inference_queue.empty():
                    item = self.inference_queue.get_nowait()
                    if item:
                        self._clear_window(item)
                    self.inference_queue.task_done()
            remaining = list(self.pending_frames)
            for task in remaining:
                task.cancel()
            await asyncio.gather(*remaining, return_exceptions=True)
            warmup.cancel()
            await asyncio.gather(warmup, return_exceptions=True)
            await self.geometry_worker.close()
            await self.score_worker.close()
            self.event('observer', 'stopped')
            self.save()


class StartupError(Exception):
    """Fixed stage labels and exception types only; never expose credentials."""


async def connect_observer(rtc, url, token, name, interval, duration, timeout=45, attempts=2):
    for attempt in range(1, attempts + 1):
        room = rtc.Room()
        an = Analyzer(rtc, room, name, interval, duration)
        an.register()
        print(f'[3/4] LiveKit connection: attempt {attempt}/{attempts} (timeout {timeout}s)', flush=True)
        try:
            await asyncio.wait_for(room.connect(url, token, options=rtc.RoomOptions(auto_subscribe=False)), timeout)
            if an.stopped:
                raise RuntimeError('Observer disconnected during startup')
            print('[3/4] LiveKit observer connected.', flush=True)
            return room, an
        except BaseException as exc:
            an.stop()
            try:
                await asyncio.wait_for(room.disconnect(), 5)
            except Exception:
                pass
            if isinstance(exc, asyncio.CancelledError):
                raise
            if not isinstance(exc, Exception):
                raise
            if isinstance(exc, TimeoutError) and attempt < attempts:
                print('LiveKit connection timed out; retrying with a fresh room client.', flush=True)
                await asyncio.sleep(2)
                continue
            raise StartupError(
                'LiveKit observer connection: ' + type(exc).__name__
                + '. Check internet access, project status and matching credentials; do not share tokens.'
            ) from None
    raise StartupError('LiveKit observer connection exhausted retries.')


async def main_async(args):
    from livekit import rtc, api
    url, key, secret = (os.environ.get(k, '').strip() for k in ('LIVEKIT_URL', 'LIVEKIT_API_KEY', 'LIVEKIT_API_SECRET'))
    validate(url, args.base)
    if not key or not secret:
        raise ValueError('Credentials missing')
    print('[1/4] Verifying frozen checkpoint (timeout 60s)...', flush=True)
    try:
        verify = await worker('.venv', 'src.models.live_score_worker', b'{"verify_only":true}', timeout=60)
        if verify.get('checkpoint_sha256') != CHECKPOINT:
            raise RuntimeError('Frozen checkpoint mismatch')
    except Exception as exc:
        raise StartupError('Frozen checkpoint verification: ' + type(exc).__name__ + '. Check .venv and the frozen model files.') from None
    print('[1/4] Frozen checkpoint verified.', flush=True)
    name, invites = make_invites(url, args.base, key, secret, args.participants)
    tok = (
        api.AccessToken(key, secret).with_identity('engageguard-observer')
        .with_ttl(dt.timedelta(minutes=10))
        .with_grants(api.VideoGrants(room_join=True, room=name, can_publish=False, can_subscribe=True, can_publish_data=False, room_record=False))
        .to_jwt()
    )
    room = None
    an = None
    server = None
    try:
        print('[2/4] Preparing meeting page...', flush=True)
        if args.base == 'http://127.0.0.1:8765/':
            class Handler(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *a, **kw):
                    super().__init__(*a, directory=str(ROOT / 'meet'), **kw)

                def log_message(self, *a):
                    pass

            try:
                server = http.server.ThreadingHTTPServer(('127.0.0.1', 8765), Handler)
                threading.Thread(target=server.serve_forever, daemon=True).start()
            except OSError:
                raise StartupError('Local meeting server: port 8765 could not be opened. Stop the previous meeting server.') from None
        print('[2/4] Meeting page ready.', flush=True)
        room, an = await connect_observer(rtc, url, tok, name, args.interval, args.minutes * 60)
        print('[4/4] Session ready.', flush=True)
        an.start = time.monotonic()
        an.started_at = utc()
        print('Room:', name, '\nPRIVATE invitation links — do not share in chat or logs:', flush=True)
        for identity, link in invites:
            print(identity + ':', link, flush=True)
        print('Local derived output:', an.out, '\nObserver connected. Grant permission in updated meeting page to begin. Ctrl+C stops.', flush=True)
        await an.run()
    finally:
        if an is not None:
            an.stop()
        if room is not None:
            try:
                await asyncio.wait_for(room.disconnect(), 5)
            except Exception:
                pass
        if server:
            server.shutdown()
            server.server_close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--participants', type=int, choices=(2, 3, 4), default=2)
    p.add_argument('--interval', type=int, default=60)
    p.add_argument('--minutes', type=int, default=15)
    p.add_argument('--base', default='http://127.0.0.1:8765/')
    a = p.parse_args()
    if not 15 <= a.interval <= 300 or not 1 <= a.minutes <= 30:
        p.error('interval 15–300, minutes 1–30')
    try:
        asyncio.run(main_async(a))
    except KeyboardInterrupt:
        print('Stopped by operator.')
    except StartupError as e:
        print('Analyzer failed:', str(e), flush=True)
        return 1
    except Exception as e:
        print('Analyzer failed:', type(e).__name__, '— verify port, credentials, SDK and frozen checkpoint.', flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
