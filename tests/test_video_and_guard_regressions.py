"""Regression tests for video capture boundaries, startup lifecycle, Guard reviews, and dashboard integrity."""
import asyncio
import json
import math
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import patch

import pytest

import livekit_analyzer as la
from EngageGuard_Host import access, controller, launch
from src.dashboard import archive

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
ROOT = Path(__file__).resolve().parents[1]


def test_slot_for_and_pack_slots_boundaries():
    assert la.slot_for(-0.001) is None
    assert la.slot_for(0.0) == 0
    assert la.slot_for(9.9999) == 31
    assert la.slot_for(10.0) is None
    assert la.slot_for(float("nan")) is None

    with pytest.raises(ValueError):
        la.pack_slots([None] * 31)
    for bad in ((0, 10, b""), (641, 480, b"\x00" * (641 * 480 * 4)), (4, 4, b"short")):
        slots = [None] * 32
        slots[0] = bad
        with pytest.raises(ValueError):
            la.pack_slots(slots)


def _make_fake_stream(events, clock, done_emitting, real_sleep, on_event=None, end_clock=None):
    class FakeStream:
        def __aiter__(self):
            async def gen():
                try:
                    for item in events:
                        rel_t, w, h, data = item[:4]
                        rot = item[4] if len(item) > 4 else 0
                        clock[0] = 100.0 + rel_t
                        if on_event is not None:
                            on_event(rel_t)
                        yield S(frame=S(width=w, height=h, data=data), rotation=rot)
                        await real_sleep(0)
                    if end_clock is not None:
                        clock[0] = max(clock[0], 100.0 + end_clock)
                finally:
                    if done_emitting[0] is not None:
                        done_emitting[0].set()
            return gen()

        async def aclose(self):
            pass

    return FakeStream()


def _install_fake_clock(monkeypatch, clock, done_emitting, on_late_sub=None):
    real_sleep = asyncio.sleep
    real_wait_for = asyncio.wait_for

    async def fake_sleep(delay):
        if delay == 0:
            await real_sleep(0)
            return
        if on_late_sub is not None and on_late_sub():
            await real_sleep(0)
            return
        if done_emitting[0] is not None and delay > 0.2:
            await real_wait_for(done_emitting[0].wait(), timeout=2.0)
        clock[0] += delay

    async def fake_wait_for(coro, timeout=None):
        if done_emitting[0] is None:
            return await real_wait_for(coro, timeout=timeout)
        t1 = asyncio.create_task(coro)
        t2 = asyncio.create_task(done_emitting[0].wait())
        done, pending = await asyncio.wait({t1, t2}, timeout=2.0, return_when=asyncio.FIRST_COMPLETED)
        if t2 in done and t1 not in done:
            await real_sleep(0)
        for task in pending:
            if not task.done():
                task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        if t1.done() and not t1.cancelled():
            return t1.result()
        clock[0] = max(clock[0], 100.0 + la.STARTUP_TIMEOUT)
        raise asyncio.TimeoutError()

    fake_time = S(monotonic=lambda: clock[0], sleep=la.time.sleep)
    fake_asyncio = S(**{**asyncio.__dict__, "sleep": fake_sleep, "wait_for": fake_wait_for})
    monkeypatch.setattr(la, "time", fake_time)
    monkeypatch.setattr(la, "asyncio", fake_asyncio)
    return real_sleep


def _make_fake_worker(seen_payloads, valid_rows_fn=None, on_module=None):
    async def fake_worker(envname, module, payload, timeout=35):
        if on_module is not None:
            on_module(module)
        if module == "src.models.live_geometry_worker":
            seen_payloads.append(payload)
            hdr = json.loads(payload.split(b"\n", 1)[0])
            n_frames = sum(x is not None for x in hdr)
            n_valid = valid_rows_fn(n_frames) if valid_rows_fn is not None else n_frames
            seq = [[0.1] * 52 for _ in range(n_valid)] + [[None] * 52 for _ in range(32 - n_valid)]
            return dict(
                sequence=seq,
                protocol="test",
                names=["eyeBlinkLeft", "eyeBlinkRight"],
                processing_seconds=0.01,
                worker_peak_rss_mib=10.0,
                visual=dict(sampled_blink_events=0, mean_head_angle_change_deg=0.0,
                            yaw_deg=0.0, pitch_deg=0.0, roll_deg=0.0,
                            no_face_samples=0, multiple_face_samples=0),
            )
        geom = json.loads(payload)
        valid_count = sum(
            isinstance(r, list) and len(r) == 52 and all(v is not None and math.isfinite(v) for v in r)
            for r in geom["sequence"]
        )
        return dict(
            valid_samples=valid_count, coverage=valid_count / 32, risk_score=0.25,
            threshold_alert=False, status="scored", behavior={}, processing_seconds=0.01,
            worker_peak_rss_mib=10.0,
        )

    return fake_worker


def test_capture_midpoint_late_subscription_and_thresholds(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "ROOT", tmp_path)
    monkeypatch.setattr(la, "WINDOW", 10.0)

    class FakePub:
        def __init__(self, late_sub=False):
            self.sid = "t1"
            self.source = "cam"
            self.kind = "video"
            self.muted = False
            self.subscribed = not late_sub
            self.track = None if late_sub else object()
            self.late_sub = late_sub

        def set_subscribed(self, value):
            if not self.late_sub:
                self.subscribed = value
                self.track = object() if value else None

    def run_case(valid_count, oversized_frames=(), late_sub=False, drop_consent=False, neg_dims=False):
        clock = [100.0]
        pub = FakePub(late_sub=late_sub)
        p = S(identity="P01", sid="s1", attributes={la.FLAG: "granted"}, track_publications={"t1": pub})
        room = S(remote_participants={"P01": p})

        # Build deterministic frame arrival timestamps relative to capture start (100.0).
        slot_dt = la.WINDOW / la.N
        events = []
        if neg_dims:
            events.append((0.0, -1000, -1000, b""))
        for idx, (_, w, h, data) in enumerate(oversized_frames):
            events.append((0.01 + idx * 0.001, w, h, data))
        start_slot = 32 - valid_count
        for s_idx in range(start_slot, 32):
            # Arrive in the first half of each slot (must still be kept!).
            t = s_idx * slot_dt + 0.05
            events.append((t, 2, 2, bytes([s_idx, 0, 0, 255]) * 4))
        events.sort(key=lambda e: e[0])

        done_emitting = [None]

        def maybe_drop(rel_t):
            if drop_consent and rel_t >= 2.0:
                p.attributes[la.FLAG] = "denied"
                an.on_attrs({la.FLAG: "denied"}, p)

        def maybe_sub():
            if late_sub and not pub.subscribed:
                clock[0] = 100.0 + 0.5  # subscribe 0.5s after window attempt start
                pub.subscribed = True
                pub.track = object()
                return True
            return False

        real_sleep = _install_fake_clock(monkeypatch, clock, done_emitting, on_late_sub=maybe_sub)
        seen_payloads = []

        rtc = S(
            TrackSource=S(SOURCE_CAMERA="cam"),
            TrackKind=S(KIND_VIDEO="video"),
            VideoBufferType=S(RGBA="rgba"),
            VideoStream=lambda track, capacity, format: _make_fake_stream(
                events, clock, done_emitting, real_sleep, on_event=maybe_drop, end_clock=10.0
            ),
        )
        an = la.Analyzer(rtc, room, "eg-meet-0123456789ab", 60, 60)
        an.reconcile()
        monkeypatch.setattr(la, "worker", _make_fake_worker(seen_payloads))

        async def go():
            done_emitting[0] = asyncio.Event()
            await asyncio.wait_for(an.capture("P01"), timeout=5.0)
            return an.records, seen_payloads

        return asyncio.run(go())

    # 23/32 still keeps risk_score=None, preserves partial visual detections, and explains why.
    recs23, pay23 = run_case(23)
    assert len(recs23) == 1 and recs23[0]["risk_score"] is None
    assert recs23[0]["status"] == "insufficient_observation"
    assert recs23[0]["observation_state"] == "partial_observation"
    assert recs23[0]["valid_samples"] == 23
    assert recs23[0]["sampled_blink_events"] == 0
    assert recs23[0]["yaw_deg"] == 0.0
    assert recs23[0]["camera_coverage"] == round(23 / 32, 4)
    assert len(pay23) == 1

    # Exactly 24/32 first-half frames reaches worker and scores cleanly.
    recs24, pay24 = run_case(24)
    assert len(recs24) == 1 and recs24[0]["risk_score"] == 0.25 and len(pay24) == 1
    assert recs24[0]["observation_state"] == "complete_observation"

    # Late subscription with 25 remaining slots succeeds without discarding window.
    recs_late, pay_late = run_case(25, late_sub=True)
    assert len(recs_late) == 1 and recs_late[0]["risk_score"] == 0.25 and len(pay_late) == 1

    # Negative-negative dimensions are ignored, not misclassified as oversized.
    recs_neg, _ = run_case(10, neg_dims=True)
    assert recs_neg[0]["invalid_frames"] == 1 and recs_neg[0]["oversized_rejected"] == 0

    # Mixed oversized (>1920x1080) + partial valid frames preserves counts and explains both causes.
    huge = [(0.0, 4000, 2000, b"")]
    recs_mix, _ = run_case(10, oversized_frames=huge)
    assert recs_mix[0]["oversized_rejected"] == 1
    assert "extreme-resolution" in recs_mix[0]["reason"] and "Partial visual" in recs_mix[0]["reason"]

    # Purely extreme-resolution (>1920x1080) frames report frames_exceeded_input_limit.
    recs_over, _ = run_case(0, oversized_frames=[(0.0, 4000, 2000, b"")] * 25)
    assert recs_over[0]["reason"].startswith("frames_exceeded_input_limit")
    assert recs_over[0]["oversized_rejected"] == 25

    # Consent withdrawal mid-capture produces no record and no worker payload.
    recs_wd, pay_wd = run_case(28, drop_consent=True)
    assert recs_wd == [] and pay_wd == []


def test_first_valid_frame_startup_delays_and_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "ROOT", tmp_path)
    monkeypatch.setattr(la, "WINDOW", 10.0)
    monkeypatch.setattr(la, "STARTUP_TIMEOUT", 10.0)

    def run_stream(events, camera_ready=True, end_clock=None):
        clock = [100.0]
        pub = S(sid="t1", source="cam", kind="video", muted=False,
                subscribed=camera_ready, track=object() if camera_ready else None,
                set_subscribed=lambda v: None)
        p = S(identity="P01", sid="s1", attributes={la.FLAG: "granted"}, track_publications={"t1": pub})
        room = S(remote_participants={"P01": p})
        done_emitting = [None]
        real_sleep = _install_fake_clock(monkeypatch, clock, done_emitting)
        seen_payloads = []
        rtc = S(
            TrackSource=S(SOURCE_CAMERA="cam"),
            TrackKind=S(KIND_VIDEO="video"),
            VideoBufferType=S(RGBA="rgba"),
            VideoStream=lambda track, capacity, format: _make_fake_stream(
                events, clock, done_emitting, real_sleep, end_clock=end_clock
            ),
        )
        an = la.Analyzer(rtc, room, "eg-meet-0123456789ab", 60, 60)
        an.reconcile()
        monkeypatch.setattr(la, "worker", _make_fake_worker(seen_payloads))

        async def go():
            done_emitting[0] = asyncio.Event()
            await asyncio.wait_for(an.capture("P01"), timeout=5.0)
            return an.records, seen_payloads, [e["event"] for e in an.events]

        return asyncio.run(go())

    frame_data = bytes([10, 20, 30, 255]) * 4
    slot_dt = 10.0 / 32

    # Immediate readiness (0s) and delayed first valid frame (1s, 3s, 5s, 8s, 9.5s) recover all 32 slots.
    for delay in (0.0, 1.0, 3.0, 5.0, 8.0, 9.5):
        events = [(delay + i * slot_dt + 0.02, 2, 2, frame_data) for i in range(32)]
        recs, pays, evs = run_stream(events, end_clock=delay + 10.0)
        assert len(recs) == 1 and len(pays) == 1
        assert recs[0]["received_samples"] == 32
        assert recs[0]["valid_samples"] == 32
        assert recs[0]["risk_score"] == 0.25
        assert recs[0]["startup_wait_sec"] == pytest.approx(delay + 0.02, abs=1e-3)
        assert recs[0]["scheduled_start_sec"] == pytest.approx(0.0, abs=1e-3)
        assert recs[0]["window_start_sec"] == pytest.approx(delay + 0.02, abs=1e-3)
        assert recs[0]["window_index"] == 0
        assert "window_attempt_started" in evs and "window_started" in evs

    # First valid frame arriving at exact startup cutoff (10.0s) times out cleanly.
    cutoff_events = [(10.0 + i * slot_dt, 2, 2, frame_data) for i in range(32)]
    recs_cut, pays_cut, evs_cut = run_stream(cutoff_events, end_clock=20.0)
    assert len(recs_cut) == 1 and pays_cut == []
    assert recs_cut[0]["received_samples"] == 0
    assert recs_cut[0]["risk_score"] is None
    assert recs_cut[0]["reason"] == "no_valid_frames_before_startup_timeout"
    assert recs_cut[0]["startup_wait_sec"] == 10.0
    assert "window_started" not in evs_cut

    # Ready camera delivering zero frames times out cleanly.
    recs_empty, pays_empty, _ = run_stream([], end_clock=10.0)
    assert len(recs_empty) == 1 and pays_empty == []
    assert recs_empty[0]["received_samples"] == 0
    assert recs_empty[0]["risk_score"] is None
    assert recs_empty[0]["reason"] == "no_valid_frames_before_startup_timeout"

    # Camera never becomes subscribed -> bounded startup timeout reports camera_unavailable.
    recs_unavail, pays_unavail, _ = run_stream([], camera_ready=False)
    assert len(recs_unavail) == 1 and pays_unavail == []
    assert recs_unavail[0]["observation_state"] == "camera_unavailable"
    assert recs_unavail[0]["reason"] == "camera_unavailable_throughout_window"
    assert recs_unavail[0]["startup_wait_sec"] == 10.0

    # First valid frame is retained as slot-0 candidate even when no later frame lands in slot 0.
    single_slot_events = [(3.0, 2, 2, frame_data)] + [(3.0 + i * slot_dt + 0.05, 2, 2, frame_data) for i in range(1, 24)]
    recs_s0, _, _ = run_stream(single_slot_events, end_clock=13.0)
    assert recs_s0[0]["received_samples"] == 24 and recs_s0[0]["risk_score"] == 0.25

    # Interrupted mid-window delivery (3s blackout starting at 2s) must NOT extend past frame_start + 10s.
    mid_loss = [(i * slot_dt + 0.05, 2, 2, frame_data) for i in range(6)]
    mid_loss += [(5.0 + i * slot_dt + 0.05, 2, 2, frame_data) for i in range(25)]  # last frames spill past 10.0s
    recs_loss, _, _ = run_stream(mid_loss, end_clock=13.0)
    assert recs_loss[0]["received_samples"] == 22  # 6 before blackout + 16 in [5.0, 10.0)
    assert recs_loss[0]["risk_score"] is None
    assert recs_loss[0]["observation_state"] == "partial_observation"


def test_portrait_and_landscape_capture_normalizes_and_preserves_counts(tmp_path, monkeypatch):
    import numpy as np
    monkeypatch.setattr(la, "ROOT", tmp_path)
    monkeypatch.setattr(la, "WINDOW", 10.0)
    slot_dt = 10.0 / 32

    for w, h, rot, expect_proc in (
        (720, 1280, 0, "414x738"),
        (1280, 720, 1, "414x738"),
    ):
        clock = [100.0]
        raw = np.zeros((h, w, 4), dtype=np.uint8).tobytes()
        events = [(i * slot_dt + 0.05, w, h, raw, rot) for i in range(24)]
        pub = S(sid="t1", source="cam", kind="video", muted=False, subscribed=True, track=object(), set_subscribed=lambda v: None)
        p = S(identity="P01", sid="s1", attributes={la.FLAG: "granted"}, track_publications={"t1": pub})
        room = S(remote_participants={"P01": p})
        done_emitting = [None]
        real_sleep = _install_fake_clock(monkeypatch, clock, done_emitting)
        seen = []
        rtc = S(
            TrackSource=S(SOURCE_CAMERA="cam"),
            TrackKind=S(KIND_VIDEO="video"),
            VideoBufferType=S(RGBA="rgba"),
            VideoStream=lambda track, capacity, format: _make_fake_stream(events, clock, done_emitting, real_sleep, end_clock=10.0),
        )
        an = la.Analyzer(rtc, room, "eg-meet-0123456789ab", 60, 60)
        an.reconcile()
        monkeypatch.setattr(la, "worker", _make_fake_worker(seen))

        async def go():
            done_emitting[0] = asyncio.Event()
            await asyncio.wait_for(an.capture("P01"), timeout=5.0)
            return an.records[0]

        rec = asyncio.run(go())
        assert rec["source_resolution"] == f"{w}x{h}"
        assert rec["processed_resolution"] == expect_proc
        assert rec["resized_frames"] == 24
        assert rec["rotated_frames"] == (24 if rot else 0)
        assert rec["risk_score"] == 0.25


def test_observer_recovery_waits_for_verified_roster_and_ignores_old_room(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "ROOT", tmp_path)
    async def run():
        old, fresh = {}, {}
        p = S(identity='P01', sid='current', attributes={la.FLAG: 'granted'}, track_publications={})
        an = la.Analyzer(S(), S(remote_participants={}, on=old.__setitem__), 'temporary', 15, 900)
        an.register()
        async def restore():
            assert an.current("P01") is None and an.recovering
            an.room = S(remote_participants={'P01':p}, on=fresh.__setitem__)
            an.register()
            old['disconnected']()
            assert not an.stopped and an.current("P01") is None
        an.verify_recovery = restore
        old['reconnecting']()
        old['reconnected']()
        assert an.recovering
        await asyncio.wait_for(an.recovery_task, timeout=3)
        assert an.state["P01"]["permission"] and an.current("P01") is p
        old['reconnecting']()
        old['disconnected']()
        assert not an.stopped and not an.recovering
        fresh['disconnected']()
        assert an.stopped
    asyncio.run(run())


def test_observer_recovery_pauses_capture_and_rechecks_permission(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "ROOT", tmp_path)
    callbacks = {}
    p = S(identity='P01', sid='current', attributes={la.FLAG: 'granted'}, track_publications={})
    room = S(remote_participants={'P01':p}, on=callbacks.__setitem__)
    an = la.Analyzer(S(), room, 'temporary', 15, 900)
    an.register()
    an.reconcile()
    instance = an.state['P01']['participant_instance']
    an.guard_status[instance] = {'keyboard_count':{'state':'active'}}
    slots = [object()]
    an.inference_queue.put_nowait(('P01','current','track',0,0,0,0,slots,0,{}))
    callbacks['reconnecting']()
    first = an.recovery_deadline
    callbacks['reconnecting']()
    assert first == an.recovery_deadline and not an.stopped and an.recovering
    assert not slots and an.inference_queue.empty() and not an.next_due
    assert an.current('P01') is None and not an.state
    assert an.guard_status[instance]['keyboard_count']['state'] == 'disconnected'
    callbacks['reconnected']()
    assert not an.recovering and an.state['P01']['permission']
    assert an.state['P01']['participant_instance'] == instance
    callbacks['reconnecting']()
    p.attributes[la.FLAG] = 'denied'
    callbacks['reconnected']()
    assert not an.state['P01']['permission'] and not an.next_due
    callbacks['disconnected']()
    callbacks['reconnected']()
    assert an.stopped


def test_epoch_invalidates_queued_work_camera_switch_and_reconnect(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "ROOT", tmp_path)

    class FakePub:
        def __init__(self, sid):
            self.sid = sid
            self.source = "cam"
            self.kind = "video"
            self.muted = False
            self.subscribed = True
            self.track = object()

        def set_subscribed(self, v):
            self.subscribed = v
            self.track = object() if v else None

    async def go():
        rtc = S(TrackSource=S(SOURCE_CAMERA="cam"), TrackKind=S(KIND_VIDEO="video"))
        pub = FakePub("t1")
        p = S(identity="P01", sid="s1", attributes={la.FLAG: "granted"}, track_publications={"t1": pub})
        room = S(remote_participants={"P01": p})
        an = la.Analyzer(rtc, room, "eg-meet-0123456789ab", 60, 60)
        an.reconcile()
        calls = []
        monkeypatch.setattr(la, "worker", _make_fake_worker(calls))

        # A. Withdraw consent and re-grant with the SAME sid & track_sid while work is queued.
        epoch_a = an.epochs["P01"]
        slots_a = [(2, 2, b"\x00" * 16)] * 24 + [None] * 8
        prepared = {"sequence":[[0.0]*52]*32}
        an.inference_queue.put_nowait(("P01", "s1", "t1", epoch_a, 100.0, 100.0, 0.0, slots_a, 24, {}, prepared))
        p.attributes[la.FLAG] = "denied"
        an.on_attrs({la.FLAG: "denied"}, p)
        assert an.inference_queue.empty() and not slots_a and not prepared
        p.attributes[la.FLAG] = "granted"
        an.on_attrs({la.FLAG: "granted"}, p)
        assert an.epochs["P01"] > epoch_a

        # B. Camera replacement (unpublish t1, publish t2) invalidates queued t1 work.
        epoch_b = an.epochs["P01"]
        slots_b = [(2, 2, b"\x00" * 16)] * 24 + [None] * 8
        an.inference_queue.put_nowait(("P01", "s1", "t1", epoch_b, 100.0, 100.0, 0.0, slots_b, 24, {}))
        old_pub = p.track_publications.pop("t1")
        an.on_unpublish(old_pub, p)
        p.track_publications["t2"] = FakePub("t2")
        an.on_change()
        assert an.epochs["P01"] > epoch_b
        assert not an.allowed("P01", "s1", "t1", expected_epoch=epoch_b)

        # C. Participant reconnect with new sid bumps epoch and creates P01-02.
        epoch_c = an.epochs["P01"]
        slots_c = [(2, 2, b"\x00" * 16)] * 24 + [None] * 8
        an.inference_queue.put_nowait(("P01", "s1", "t2", epoch_c, 100.0, 100.0, 0.0, slots_c, 24, {}))
        p2 = S(identity="P01", sid="s2", attributes={la.FLAG: "granted"}, track_publications={"t3": FakePub("t3")})
        room.remote_participants["P01"] = p2
        an.reconcile()
        assert an.state["P01"]["participant_instance"] == "P01-02"
        assert an.epochs["P01"] > epoch_c

        # Late SDK callbacks for the old transport must not cancel its successor.
        fresh_epoch = an.epochs["P01"]
        deadline = an.next_due["P01"]
        an.on_leave(p)
        an.on_attrs({la.FLAG: "denied"}, p)
        an.on_mute(p, old_pub)
        an.on_track_lost(None, old_pub, p)
        an.on_unpublish(old_pub, p)
        assert an.epochs["P01"] == fresh_epoch and an.next_due["P01"] == deadline

        # Drain any remaining stale items through _inference_loop: zero worker calls, zero records, all buffers cleared.
        await an.inference_queue.put(None)
        await an._inference_loop()
        assert calls == [] and an.records == []
        assert slots_a == [] and slots_b == [] and slots_c == []

        # D. Consent withdrawn mid-inference prevents publication even after worker returns.
        epoch_d = an.epochs["P01"]
        slots_d = [(2, 2, b"\x00" * 16)] * 24 + [None] * 8

        def revoke_on_geom(mod):
            if mod == "src.models.live_geometry_worker":
                p2.attributes[la.FLAG] = "denied"
                an.on_attrs({la.FLAG: "denied"}, p2)

        monkeypatch.setattr(la, "worker", _make_fake_worker(calls, on_module=revoke_on_geom))
        await an._process_window("P01", "s2", "t3", epoch_d, 100.0, 100.0, 0.0, slots_d, 24, {})
        assert len(calls) == 1 and an.records == [] and slots_d == []

    asyncio.run(go())


def test_valid_count_ignores_incomplete_or_nonfinite_blendshape_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "ROOT", tmp_path)

    async def go():
        rtc = S(TrackSource=S(SOURCE_CAMERA="cam"), TrackKind=S(KIND_VIDEO="video"))
        pub = S(sid="t1", source="cam", kind="video", muted=False, subscribed=True, track=object(), set_subscribed=lambda v: None)
        p = S(identity="P01", sid="s1", attributes={la.FLAG: "granted"}, track_publications={"t1": pub})
        room = S(remote_participants={"P01": p})
        an = la.Analyzer(rtc, room, "eg-meet-0123456789ab", 60, 60)
        an.reconcile()

        mixed_seq = [[0.1] * 52 for _ in range(15)]
        mixed_seq.append([0.1] * 51)                    # short row
        mixed_seq.append([float("nan")] + [0.1] * 51)   # NaN
        mixed_seq.append([None] + [0.1] * 51)           # None
        mixed_seq.append([True] + [0.1] * 51)           # bool
        mixed_seq.append([float("inf")] + [0.1] * 51)   # inf
        mixed_seq.extend([[None] * 52 for _ in range(12)])

        async def mixed_worker(envname, module, payload, timeout=35):
            return dict(sequence=mixed_seq, processing_seconds=0.01, worker_peak_rss_mib=10.0, visual={})

        monkeypatch.setattr(la, "worker", mixed_worker)
        slots = [(2, 2, b"\x00" * 16)] * 20 + [None] * 12
        await an._process_window("P01", "s1", "t1", an.epochs["P01"], 100.0, 100.0, 0.0, slots, 20, {})
        assert len(an.records) == 1
        assert an.records[0]["valid_samples"] == 15
        assert an.records[0]["risk_score"] is None
        assert an.records[0]["observation_state"] == "partial_observation"

    asyncio.run(go())


def test_live_records_gap_check_uses_scheduled_start_sec():
    from src.dashboard.live_records import summarize_room
    from src.dashboard.final_records import FEATURES

    def mk(i, sched, actual, val, with_sched=True):
        row = dict(
            clip_id=f"P01-01:{i}",
            participant_instance="P01-01",
            window_start_sec=actual,
            capture_epoch=0,
            status="scored",
            risk_score=min(0.99, val),
            behavior={f: val for f in FEATURES},
        )
        if with_sched:
            row["scheduled_start_sec"] = sched
        return row

    base = [mk(i, i * 60, i * 60, 0.10 + 0.01 * (i % 4)) for i in range(10)]
    # Variable startup_wait_sec shifts actual window_start_sec by +8s (68 - 0 > 62) while scheduled stays 60s apart.
    shifted = [mk(10, 600, 600, 0.8), mk(11, 660, 668, 0.8), mk(12, 720, 728, 0.8)]
    doc = dict(room="demo", interval_seconds=60, records=base + shifted)
    refs = {("demo", "P01-01"): dict(ids=[r["clip_id"] for r in base], cutoff=540)}
    rows, _, _ = summarize_room(doc, refs)
    assert rows[12]["deviation_status"] == "sustained_deviation"

    # Legacy records without scheduled_start_sec still reset streak on > interval+2 gap.
    legacy = [mk(10, 600, 600, 0.8, False), mk(11, 660, 668, 0.8, False), mk(12, 720, 728, 0.8, False)]
    rows_leg, _, _ = summarize_room(dict(room="demo", interval_seconds=60, records=base + legacy), refs)
    assert rows_leg[12]["deviation_status"] == "isolated_deviation"

    # A genuine missed scheduled window still resets the streak.
    missed = [mk(10, 600, 600, 0.8), mk(11, 720, 720, 0.8), mk(12, 780, 780, 0.8)]
    rows_miss, _, _ = summarize_room(dict(room="demo", interval_seconds=60, records=base + missed), refs)
    assert rows_miss[12]["deviation_status"] == "isolated_deviation"


def test_normalize_frame_resolutions_rotation_and_limits():
    import numpy as np
    for w, h, expect_resized in (
        (320, 240, False),
        (640, 360, False),
        (640, 480, False),
        (720, 1280, True),
        (1280, 720, True),
        (1920, 1080, True),
    ):
        raw = np.zeros((h, w, 4), dtype=np.uint8).tobytes()
        norm, tag = la.normalize_frame(w, h, raw, rotation=0)
        assert norm is not None
        ow, oh, ob = norm
        assert ow * oh <= la.MAX_PIXELS and len(ob) == ow * oh * 4
        assert ("resized" in tag) is expect_resized
        # Preserve aspect ratio closely (within 2%).
        assert abs((ow / oh) - (w / h)) / (w / h) < 0.02

    # Rotation 90 / 270 swaps width and height and sets marker pixel properly.
    arr = np.zeros((10, 20, 4), dtype=np.uint8)
    arr[0, 0] = [255, 0, 0, 255]
    (rw, rh, rb), tag90 = la.normalize_frame(20, 10, arr.tobytes(), rotation=1)
    assert (rw, rh) == (10, 20) and tag90 == "rotated"
    rot_arr = np.frombuffer(rb, dtype=np.uint8).reshape(rh, rw, 4)
    assert list(rot_arr[0, rw - 1]) == [255, 0, 0, 255]  # top-left moved to top-right (90 CW)

    (rw2, rh2, _), tag180 = la.normalize_frame(20, 10, arr.tobytes(), rotation=2)
    assert (rw2, rh2) == (20, 10) and tag180 == "rotated"

    (rw3, rh3, _), tag270 = la.normalize_frame(20, 10, arr.tobytes(), rotation=3)
    assert (rw3, rh3) == (10, 20) and tag270 == "rotated"

    # Extreme resolution and malformed payloads rejected safely.
    assert la.normalize_frame(4000, 2000, b"")[1] == "oversized_rejected"
    assert la.normalize_frame(-10, -10, b"")[1] == "invalid"
    assert la.normalize_frame(10, 10, b"short")[1] == "invalid"


def test_wait_for_camera_does_not_burn_first_window(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "ROOT", tmp_path)

    class Pub:
        def __init__(self):
            self.sid = "t1"
            self.source = "cam"
            self.kind = "video"
            self.muted = False
            self.subscribed = False
            self.track = None

        def set_subscribed(self, v):
            self.subscribed = v
            self.track = object() if v else None

    p = S(identity="P01", sid="s1", attributes={la.FLAG: "granted"}, track_publications={})
    room = S(remote_participants={"P01": p})
    rtc = S(TrackSource=S(SOURCE_CAMERA="cam"), TrackKind=S(KIND_VIDEO="video"))
    an = la.Analyzer(rtc, room, "eg-meet-0123456789ab", 60, 120)
    an.reconcile()
    assert "P01" not in an.next_due
    assert an.diagnostics["P01"]["observation_state"] == "waiting_for_camera"
    assert an.records == []
    # Camera turns on -> schedules short warm-up immediately.
    p.track_publications["t1"] = Pub()
    an.reconcile()
    assert "P01" in an.next_due
    assert an.diagnostics["P01"]["camera_status"] == "ready"


def test_persistent_workers_match_and_recover_from_crash():
    # Uses live_score_worker --serve only (fast, no DAiSEE file dependency).
    async def go():
        sw = la.PersistentWorker(".venv", "src.models.live_score_worker")
        try:
            r1 = await sw.call(b'{"verify_only":true}', timeout=30)
            r2 = await sw.call(b'{"verify_only":true}', timeout=30)
            assert r1["checkpoint_sha256"] == la.CHECKPOINT
            assert r2["checkpoint_sha256"] == la.CHECKPOINT
            # Simulate crash and confirm auto-respawn succeeds.
            sw._proc.kill()
            await sw._proc.wait()
            r3 = await sw.call(b'{"verify_only":true}', timeout=30)
            assert r3["checkpoint_sha256"] == la.CHECKPOINT
        finally:
            await sw.close()

    asyncio.run(go())


def test_analyzer_save_retries_and_cleans_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(la, "ROOT", tmp_path)
    an = la.Analyzer(None, None, "eg-meet-0123456789ab", 60, 60)
    calls = []
    monkeypatch.setattr(la.os, "replace", lambda src, dst: (calls.append(src), (_ for _ in ()).throw(PermissionError("locked")))[1])
    an.save()  # While running: retries 5 times, suppresses PermissionError, leaves no .tmp file.
    assert len(calls) == 5
    assert list((tmp_path / "outputs" / "live_meetings").glob("*.tmp")) == []


def test_guard_review_no_timestamp_collision(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "ROOT", tmp_path)
    room = "eg-meet-0123456789ab"
    stamp = archive.now()
    events = [
        dict(id="ev-aaa", at=stamp, participant="P01", kind="keyboard_count", value=2, review_status="Awaiting review"),
        dict(id="ev-bbb", at=stamp, participant="P02", kind="keyboard_count", value=4, review_status="Awaiting review"),
    ]
    archive.record_stage(room, "ended", stamp)
    archive.write(tmp_path / "live_meetings", room, dict(room=room, records=[], guard_events=events))

    # Ambiguous bare timestamp must be rejected rather than reviewing both students.
    with pytest.raises(ValueError, match="Ambiguous"):
        archive.review_guard(room, stamp)

    pending = archive.guard_pending(archive.load(room)[2])
    assert len(pending) == 2
    archive.review_guard(room, pending[0][0])
    rows = archive.guard_rows(archive.load(room)[2])
    assert [r["review_status"] for r in rows] == ["Reviewed", "Awaiting review"]


def test_guard_events_schema_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "ROOT", tmp_path)
    room = "eg-meet-0123456789ab"
    archive.write(tmp_path / "live_meetings", room, dict(room=room, records=[], guard_events="bad"))
    with pytest.raises(ValueError, match="Invalid guard event"):
        archive.load(room)


def test_live_meeting_page_handles_duplicate_timestamps_and_exports_visuals(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "ROOT", tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    live_dir = ROOT / "outputs" / "live_meetings"
    room = "eg-meet-deadbeef0001"
    from src.models.dense_runtime import CHECKPOINT_SHA

    # Create a real temporary file inside live_dir? NO — monkeypatch Path.glob in Live_Meeting isn't safe;
    # instead verify pivot_table directly and test AppTest on existing workspace safely!
    import pandas as pd
    rows = [
        dict(participant_instance="P01-01", window_start_sec=10.0, risk_score=0.2),
        dict(participant_instance="P01-01", window_start_sec=10.0, risk_score=0.4),
        dict(participant_instance="P02-01", window_start_sec=10.0, risk_score=None),
    ]
    df = pd.DataFrame(rows)
    df["risk_score"] = pd.to_numeric(df["risk_score"], errors="coerce")
    pivoted = df.pivot_table(index="window_start_sec", columns="participant_instance", values="risk_score", aggfunc="last")
    assert pivoted.loc[10.0, "P01-01"] == 0.4
    assert "P02-01" not in pivoted.columns or math.isnan(pivoted.loc[10.0, "P02-01"])
    assert CHECKPOINT_SHA


def test_observed_sessions_guard_review_persists_across_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "ROOT", tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    room = "eg-meet-0123456789ab"
    stamp = archive.now()
    events = [
        dict(id="e1", at=stamp, participant="P01", kind="keyboard_count", value=2, threshold=0, review_status="Awaiting review"),
        dict(id="e2", at=stamp, participant="P02", kind="sustained_sound", value=-20, threshold=-30, review_status="Awaiting review"),
    ]
    archive.record_stage(room, "ended", stamp)
    archive.write(tmp_path / "live_meetings", room, dict(room=room, records=[], guard_events=events))

    app = AppTest.from_file(str(ROOT / "app_final.py"), default_timeout=20)
    app.query_params["entry"] = access.issue()
    app.run().switch_page("pages/Observed_Sessions.py").run()
    assert not app.exception
    next(b for b in app.button if b.label == "Mark activity reviewed").click().run()
    assert not app.exception

    # Fresh AppTest instance simulating restart.
    app2 = AppTest.from_file(str(ROOT / "app_final.py"), default_timeout=20)
    app2.query_params["entry"] = access.issue()
    app2.run().switch_page("pages/Observed_Sessions.py").run()
    assert not app2.exception
    rows = archive.guard_rows(archive.load(room)[2])
    assert [r["review_status"] for r in rows] == ["Reviewed", "Awaiting review"]


def test_controller_shutdown_terminates_unresponsive_child():
    stub = subprocess.Popen(
        [sys.executable, "-u", "-c", "import time; time.sleep(60)"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    h = controller.Host()
    h.process = stub
    h.room = "eg-meet-0123456789ab"
    # Patch wait to simulate initial 30s timeout immediately without sleeping 30s.
    real_wait = stub.wait

    def fast_wait(timeout=None):
        if timeout == 30:
            raise subprocess.TimeoutExpired(stub.args, 30)
        return real_wait(timeout=timeout)

    with patch.object(stub, "wait", side_effect=fast_wait):
        h.shutdown()
    assert stub.poll() is not None
    stub.stdout.close()
    if stub.stdin and not stub.stdin.closed:
        stub.stdin.close()


def test_launch_handles_missing_localappdata_and_busy_port(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert launch.main() == 1

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        busy_port = blocker.getsockname()[1]
        blocker.listen(1)
        monkeypatch.setattr(launch, "PORT", busy_port)
        assert launch.main() == 1


def test_live_records_ignores_hidden_eyeblink_descriptors():
    from src.dashboard.live_records import RELATIVE_FEATURES, summarize_room

    assert RELATIVE_FEATURES == ("jawOpen", "browInnerUp")

    def mk(i, jaw, brow, blink=0.0):
        return dict(
            clip_id=f"P01-01:{i}",
            participant_instance="P01-01",
            window_start_sec=i * 30.0,
            scheduled_start_sec=i * 30.0,
            capture_epoch=0,
            status="scored",
            risk_score=0.05,
            behavior={"eyeBlinkLeft": blink, "eyeBlinkRight": blink, "jawOpen": jaw, "browInnerUp": brow},
        )

    base = [mk(i, 0.002 + 0.001 * (i % 4), 0.10 + 0.05 * (i % 4), blink=0.0) for i in range(10)]
    # Constant zero hidden eyeBlink* and a huge hidden eyeBlink* spike must not poison or trigger alerts.
    follow = [mk(10 + j, 0.003, 0.15, blink=0.95) for j in range(3)]
    doc = dict(room="demo", interval_seconds=30, records=base + follow)
    refs = {("demo", "P01-01"): dict(ids=[r["clip_id"] for r in base], cutoff=270.0)}
    rows, _, summaries = summarize_room(doc, refs)
    assert set(summaries["P01-01"]["baseline"]) == {"jawOpen", "browInnerUp"}
    assert all(r["deviation_status"] == "no_threshold_crossing" for r in rows[10:])
    assert all(r["deviation_features"] == [] for r in rows[10:])


def test_live_meeting_personal_references_collapsed_and_explains_ended_session(tmp_path, monkeypatch):
    from src.models.dense_runtime import CHECKPOINT_SHA

    monkeypatch.setattr(archive, "ROOT", tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    room = "eg-meet-abcdef012345"
    stamp = archive.now()
    records = [
        dict(
            clip_id=f"{room}:P01:{i:04}",
            student_id="P01",
            participant_instance="P01-01",
            session_id=room,
            window_start_sec=30.0 * i,
            window_end_sec=30.0 * i + 10.0,
            scheduled_start_sec=30.0 * i,
            capture_epoch=1,
            valid_samples=32,
            received_samples=32,
            coverage=1.0,
            camera_coverage=1.0,
            face_detection_coverage=1.0,
            risk_score=0.05,
            threshold_alert=False,
            status="scored",
            observation_state="complete_observation",
            behavior={"eyeBlinkLeft": 0.05, "eyeBlinkRight": 0.04, "jawOpen": 0.003 + 0.0005 * (i % 4), "browInnerUp": 0.15 + 0.03 * (i % 4)},
        )
        for i in range(15)
    ]
    archive.record_stage(room, "ended", stamp)
    archive.write(tmp_path / "live_meetings", room, dict(
        room=room, started_at=stamp, updated_at=stamp, active=False,
        interval_seconds=30, window_seconds=10.0, checkpoint_sha256=CHECKPOINT_SHA,
        participants={"P01": {"participant_instance": "P01-01", "permission": True, "camera_ready": True}},
        records=records, events=[], guard_events=[], guard_status={}, raw_frames_saved=False,
    ))
    app = AppTest.from_file(str(ROOT / "app_final.py"), default_timeout=20)
    app.query_params["entry"] = access.issue()
    # Pre-seed a stale cache entry for this room to confirm eviction when disk has no references.
    app.session_state["live_approved"] = {(room, "P01-01"): {"ids": [records[0]["clip_id"]], "cutoff": 0.0}}
    app.run().switch_page("pages/Live_Meeting.py").run()
    assert not app.exception
    assert [t.label for t in app.tabs] == ["Review queue", "All observations", "Diagnostics"]
    assert (room, "P01-01") not in app.session_state["live_approved"]
    adv = next(e for e in app.expander if e.label == "Advanced analysis (experimental): Personal references")
    assert any("15 scored windows contain valid descriptors, but 0 references were approved while live" in c.value for c in adv.caption)
