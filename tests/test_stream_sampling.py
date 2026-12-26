"""Tests for camera-relative motion, independent clocks and overload."""
import asyncio
import math
from types import SimpleNamespace as S

import numpy as np
import pytest

from src.models.live_sampling import SamplingWindow, MAX_PENDING
from src.models.visual_signals import visual_summary, eye_ratios, head_rotation

NAMES = ["eyeBlinkLeft", "eyeBlinkRight"]


def test_malformed_aspect_ratio_cannot_exceed_output_cap():
    from livekit_analyzer import normalize_frame
    assert normalize_frame(1, 1_000_000, bytes(4_000_000)) == (None, "invalid")


def timed(eyes, **options):
    rows = [[v,v] if isinstance(v, (float, int)) else v for v in eyes]
    options.setdefault("timestamps", [i/10 for i in range(len(rows))])
    return visual_summary(rows, NAMES, [None]*len(eyes), hz=10, **options)


@pytest.mark.parametrize("sequence,count", [
    ([0,.9,0], 1), ([0,.5,.8,.9,.5,.15], 1), ([0]+[.9]*50+[0], 1),
    ([0]+[.9]*30, 0), ([0,[.98,.05],0], 0), ([0,.65,.3,0], 0),
    ([0,.9,.61,.46,.8,.4,0], 1), ([0,.1,0,.9,None,0], 0),
    ([0,.1,0,.9,[float("nan"),.8],0], 0), ([0,.1,0,.9,[2,1],0], 0),
    ([None]*8, None), ([0], None), ([None,.8,None,0], None),
])
def test_timed_blinks(sequence, count):
    assert timed(sequence)["sampled_blink_events"] == count


def test_break_at_clock_gap_orientation_and_bad_time():
    for options in (dict(timestamps=[0,.1,.2,.3,.65]), dict(timestamps=[0,.1,.2,.3,.3]),
                    dict(orientations=[0,0,0,0,1]), dict(timestamps=[0,.1,.2,.3,float("nan")])):
        summary = timed([0,0,0,1,0], **options)
        assert summary["sampled_blink_events"] == 0
        assert summary["eye_valid_seconds"] == .3
    observed = timed([0,0,0,None,0,1,0,0])
    assert observed["eye_coverage"] == .875
    assert observed["eye_valid_seconds"] == .5
    assert observed["sampled_blink_events"] == 1


def rotation(yaw, pitch, roll):
    y, x, z = np.radians([yaw,pitch,roll])
    cy, cx, cz = np.cos([y,x,z])
    sy, sx, sz = np.sin([y,x,z])
    return (np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]]) @
            np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]]) @
            np.array([[1,0,0],[0,cx,-sx],[0,sx,cx]]))


@pytest.mark.parametrize("start,end,angle", [
    ((89.9,30,-42),(90.1,30,-42),.2), ((90,30,0),(90,60,30),0),
    ((-179,30,0),(179,30,0),2), ((22,89.9,42),(22,90.1,42),.2),
    ((0,0,179),(0,0,-179),2), ((0,0,0),(0,0,180),180),
])
def test_relative_rotation(start,end,angle):
    matrices = [head_rotation(S(face_landmarks=[[1]], facial_transformation_matrixes=[rotation(*a)]))
                for a in (start,end)]
    result = visual_summary([None,None], NAMES, matrices)
    assert result["mean_head_angle_change_deg"] == pytest.approx(angle,abs=1e-8)
    assert result["sampled_blink_events"] is None
    assert visual_summary([None,None],NAMES,matrices,orientations=[0,1])["mean_head_angle_change_deg"] is None


@pytest.mark.parametrize("matrix", [np.zeros((3,3)),np.diag([1,1,-1]),np.ones((3,4)),np.eye(3)*2,[[1],[1,2]]])
def test_malformed_transform(matrix):
    assert head_rotation(S(face_landmarks=[[1]],facial_transformation_matrixes=[matrix])) is None
    assert head_rotation(S(face_landmarks=[[]],facial_transformation_matrixes=[np.eye(4)])) is None


def test_ear_pixel_coordinates_partial_noise_and_nonfinite():
    points=[S(x=0,y=0) for _ in range(478)]
    for indices in ((33,160,158,133,153,144),(362,385,387,263,373,380)):
        for i,(x,y) in zip(indices,((0,5),(4,2),(12,2),(20,5),(12,8),(4,8))):
            points[i]=S(x=x/640,y=y/360)
    assert np.allclose(eye_ratios(points,640,360), [.3,.3])
    points[160].y+=1/360
    assert np.allclose(eye_ratios(points,640,360),[.275,.3])
    points[160].y=math.nan
    assert eye_ratios(points,640,360) is None and eye_ratios(points[:64],640,360) is None


class Worker:
    def __init__(self):
        self.calls=[]

    async def call(self,payload,**kwargs):
        i=payload[-1]
        self.calls.append(i)
        return dict(values=[i/256]*52, names=NAMES, protocol="fixture", faces=1, pose=None,
                    processing_seconds=.01, worker_peak_rss_mib=12)


def owner():
    return S(geometry_worker=Worker(), pending_frames=set(), peak_pending_frames=0)


@pytest.mark.parametrize("hz",[6.4,10.,15.])
def test_midpoint_union_is_detected_once_and_exact_model_sequence(hz):
    async def run():
        engine=owner()
        window=SamplingWindow(engine,lambda:True,hz)
        for i in range(150):
            t=i/15
            await window.flush(t)
            targets=window.targets(t)
            if targets:
                window.accept(t,0,(1,1,bytes([i])*4),targets)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
        data=await window.finish()
        expected = [min((j for j in range(150) if int(j/15*32/10)==i),
                        key=lambda j:abs(j/15-(i+.5)*10/32)) for i in range(32)]
        assert [row[0]*256 for row in data["sequence"]] == expected
        calls=engine.geometry_worker.calls
        assert len(calls)==len(set(calls))==len(set(window.behaviour+window.model)-{None})
        assert all(s.frame is None for s in window.model)
        assert data["visual"]["behaviour_overload_drops"]==0 and len(data["sequence"])==32
    asyncio.run(run())


def test_overload_sheds_extras_and_breaks_continuity():
    async def run():
        engine=owner()
        window=SamplingWindow(engine,lambda:True,10.)
        for i in range(100):
            t=(i+.5)/10
            window.accept(t,0,(1,1,bytes([i])*4),window.targets(t))
        geom=await window.finish()
        assert engine.peak_pending_frames<=MAX_PENDING
        assert geom["visual"]["behaviour_quality"]=="reduced"
        assert geom["visual"]["behaviour_overload_drops"]>0
        assert all(r[0] is not None for r in geom["sequence"])
    asyncio.run(run())


def test_unprocessed_frames_discarded_after_revoke():
    async def run():
        permitted=True
        engine=owner()
        window=SamplingWindow(engine,lambda:permitted,10.)
        window.accept(0,0,(1,1,b"abcd"),window.targets(0))
        await window.flush(.5)
        permitted=False
        window.discard()
        await asyncio.sleep(0)
        assert not engine.geometry_worker.calls
        assert all(s.frame is None for s in window.model if s)
    asyncio.run(run())


def test_bilateral_aperture_confirms_asymmetric_closure_once():
    opened, narrowed = [.25, .30], [.03, .07]
    eyes = [0, .1, .2, [.638, .803], [.55, .77], 0]
    ratios = [opened]*3 + [narrowed]*2 + [opened]
    assert timed(eyes)["sampled_blink_events"] == 0
    result = timed(eyes, apertures=ratios)
    assert result["sampled_blink_events"] == result["aperture_confirmed_events"] == 1
    assert result["eye_valid_seconds"] == .5
    # A stronger intermediate closure must not be double counted.
    eyes[-2] = .9
    result = timed(eyes, apertures=ratios)
    assert result["sampled_blink_events"] == 1 and result["aperture_confirmed_events"] == 0


@pytest.mark.parametrize("peak,ratio", [
    ([.8,.25],[.04,.06]), ([.5,.5],[.04,.06]), ([.8,.55],[.23,.05]),
    ([.48,.8],[.15,.21]), ([.55,.8],[0,.05]), ([.55,.8],[math.nan,.05]),
    ([.55,.8],None),
])
def test_aperture_rejects_wink_noise_and_missing_values(peak, ratio):
    opened = [.25,.30]
    result = timed([0,0,0,peak,0], apertures=[opened]*3+[ratio,opened])
    assert result["sampled_blink_events"] == 0


def test_aperture_needs_contiguous_baseline_and_reopening():
    opened, narrowed = [.25,.30], [.05,.06]
    series = [0,0,0,[.55,.8],0]
    ratios = [opened]*3+[narrowed,opened]
    for options in (dict(orientations=[0,0,1,1,1]), dict(timestamps=[0,.1,.3,.4,.5]),
                    dict(orientations=[0,0,0,0,1])):
        assert timed(series, apertures=ratios, **options)["sampled_blink_events"] == 0
    for index in (1,3,4):
        damaged = ratios.copy()
        damaged[index] = None
        assert timed(series, apertures=damaged)["sampled_blink_events"] == 0
    assert timed(series, apertures=ratios[:-1]+[narrowed])["sampled_blink_events"] == 0
    with pytest.raises(ValueError):
        timed(series, apertures=[])


def test_camera_quality_only_for_permitted_simulcast_student(tmp_path, monkeypatch):
    import livekit_analyzer as live
    monkeypatch.setattr(live, "output_root", lambda _:tmp_path)
    qualities, subscriptions = [], []
    publication = S(sid="t", kind="video", source="camera", muted=False, subscribed=False, track=None,
                    simulcasted=True, set_subscribed=subscriptions.append, set_video_quality=qualities.append)
    participant = S(identity="P01", sid="s", attributes={live.FLAG:"denied"}, track_publications={"t":publication})
    rtc = S(TrackSource=S(SOURCE_CAMERA="camera"), TrackKind=S(KIND_VIDEO="video"),
            VideoQuality=S(VIDEO_QUALITY_HIGH=2))
    analyzer = live.Analyzer(rtc, S(remote_participants={"P01":participant}), "fixture", 60, 120)
    analyzer.reconcile()
    assert not subscriptions and not qualities
    participant.attributes[live.FLAG]="granted"
    analyzer.reconcile()
    analyzer.reconcile()
    assert subscriptions == [True] and qualities == [2]
    participant.attributes[live.FLAG]="denied"
    analyzer.reconcile()
    assert subscriptions == [True,False]
    publication.simulcasted = False
    participant.attributes[live.FLAG]="granted"
    analyzer.reconcile()
    assert subscriptions[-1] and qualities == [2]
