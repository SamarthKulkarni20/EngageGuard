"""Recorded evidence, independent series, missing observations and permission boundaries."""
import copy
import math
from types import SimpleNamespace as S
from unittest.mock import patch

import pytest

from engageguard_ready import analytics as charts
from src.models.dense_runtime import THRESHOLD


def row(who, t, risk, **kw):
    return dict(participant_instance=who, window_start_sec=t, risk_score=risk, **kw)


def test_distribution_uses_frozen_rule_unrounded_and_excludes_non_windows():
    boundary = 1 - THRESHOLD
    records = [row("a",0,boundary,valid_samples=24), row("b",0,boundary+.0000001),
               row("a",15,None), row("a",30,0), row("b",30,1,valid_samples=23),
               row("a",45,None,status="cancelled"), row("b",45,None,permission=False),
               row("c",0,None,observation_state="permission_missing"),
               row("d",0,None,consent="denied")]
    before = copy.deepcopy(records)
    assert charts.distribution(records) == [(2,40.),(1,20.),(2,40.)]
    assert charts.category(records[0]) == 0
    assert charts.category(records[1]) == 1
    assert "2 · 40.0%" in charts.donut(records)
    assert records == before


def test_empty_invalid_and_legacy_scores():
    assert charts.distribution([]) == [(0,None)]*3
    assert "<svg" not in charts.donut([])
    missing = [row("a",i,s) for i,s in enumerate([None,math.nan,False,1.2,-1])]
    assert charts.distribution(missing)[2] == (5,100.)
    assert not charts.score(missing[1])
    assert "100.0%" in charts.donut(missing)
    assert "eg-segment" not in charts.trend(missing)
    legacy = [dict(student_id="legacy",risk_score=.1),dict(student_id="legacy",risk_score=None)]
    assert charts.distribution(legacy) == [(1,50.), (0,0.), (1,50.)]
    assert "times unavailable" in charts.trend(legacy)
    assert charts.participant_stats(legacy)["legacy"]["coverage"] == .5


def test_visible_gaps_real_times_threshold_and_isolated_participants():
    rows = [row("a",0,.1),row("a",20,None),row("a",40,.2),row("a",60,.7),
            row("b",0,.4),row("b",80,.5),row("b",100,.3,capture_epoch=2)]
    svg = charts.trend(rows,20)
    assert svg.count('class="eg-segment"') == 1
    assert "Unavailable" in svg and "0.1625" in svg and "100.0s" in svg
    assert svg.count("<circle ") == 6
    assert "<script>" not in charts.trend([row("<script>",2,.5)])
    assert "eg-segment" not in charts.trend([row("a",0,None),row("a",60,.2)])


def test_report_coverage_review_activity_and_selector_update():
    rows = [row("a",0,.02,head_motion_pairs=2,mean_head_angle_change_deg=3.),
            row("b",0,.3,review_rank=1),row("b",15,None),row("c",0,None,status="opted_out")]
    reports = [dict(participant_instance="a",review_status="Reviewed")]
    stats = charts.participant_stats(rows,reports)
    assert set(stats)=={"a","b"}
    assert stats["a"]["movement"]==3 and stats["a"]["reports"]==1 and not stats["a"]["pending"]
    assert stats["b"]["coverage"]==.5 and stats["b"]["queued"]==stats["b"]["elevated"]==1
    with patch.object(charts,"st") as ui:
        ui.selectbox.return_value="b"
        assert charts.charts(rows,key="test")==rows[1:3]
        assert "1 · 50.0%" in ui.markdown.call_args.args[0]
        rows.append(row("b",30,.3))
        charts.charts(rows,key="test")
        assert "2 · 66.7%" in ui.markdown.call_args.args[0]
        ui.selectbox.return_value=None
        assert len(charts.charts(rows,key="test"))==4


def test_phase_locked_webcam_uses_distinct_samples_without_filling_gaps(monkeypatch):
    import src.models.dense_worker as dense
    # One real read in the first half of each occupied slot.
    for available in (32,24,23):
        frames=iter(range(available+1))
        times=[(i+.15)*10/32 for i in range(available)]
        assert sum(t >= (i+.5)*10/32 for i,t in enumerate(times)) == 0
        ticks=iter([0,*times,10])
        monkeypatch.setattr(dense,"time",S(monotonic=lambda:next(ticks),perf_counter=lambda:0))
        cap=S(isOpened=lambda:True,read=lambda:(True,next(frames)))
        calls=[]
        def detect(frame):
            calls.append(frame)
            return [frame/32]*52
        result,=dense.camera_windows(cap,detect,dict(windows=1,interval=15))
        assert calls == list(range(available))
        assert result["inspected_frames"] == available
        assert [r[0] for r in result['sequence']] == [i/32 for i in range(available)]+[None]*(32-available)


def test_silent_track_refresh_requires_same_consent_and_keeps_schedule(tmp_path, monkeypatch):
    import livekit_analyzer as live
    monkeypatch.setattr(live,"output_root",lambda _:tmp_path)
    calls=[]
    pub=S(sid="t",source="cam",kind="video",muted=False,subscribed=True,track=object(),set_subscribed=calls.append)
    p=S(sid="s",identity="P01",attributes={live.FLAG:"granted"},track_publications={"t":pub})
    rtc=S(TrackSource=S(SOURCE_CAMERA="cam"),TrackKind=S(KIND_VIDEO="video"))
    an=live.Analyzer(rtc,S(remote_participants={"P01":p}),"test",60,120)
    an.reconcile()
    epoch=an.epochs["P01"]
    due=live.time.monotonic()+45
    an.next_due["P01"]=due
    an._refresh_silent_camera(p,pub,epoch)
    assert calls == [True,False]
    pub.subscribed=False
    an.on_track_lost(pub.track,pub,p)
    pub.subscribed=True
    an.reconcile()
    assert calls == [True,False,True]
    assert an.next_due["P01"]==due
    an._refresh_silent_camera(p,pub,epoch)
    assert calls == [True,False,True]
    p.attributes[live.FLAG]="denied"
    an._refresh_silent_camera(p,pub,an.epochs["P01"])
    assert calls == [True,False,True]
    an.reconcile()
    assert calls[-1] is False and not an.refresh_due


def test_head_movement_independent_of_eye_processing():
    from src.models.visual_signals import visual_summary
    poses=[[0,0,0],[2,0,0],None,[80,0,0],[81,0,0]]
    result=visual_summary([None]*5,[],poses,track_eyes=False,hz=10,timestamps=[0,.1,.2,.3,.4])
    assert result["head_motion_pairs"]==2
    assert result["mean_head_angle_change_deg"]==pytest.approx(1.5)
    assert result["sampled_blink_events"] is result["eye_valid_samples"] is None
