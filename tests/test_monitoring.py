"""Real Streamlit fragment and archive boundary, with synthetic state only."""
from pathlib import Path

import pytest

from EngageGuard_Host.access import issue
from engageguard_ready.monitoring import summary_rows
from src.dashboard import archive
from src.models.dense_runtime import CHECKPOINT_SHA


def snapshot():
    now=archive.now()
    key="eg-meet-abcdef123456"
    activity=dict(id="a"*32,at=now,participant="P01",participant_instance="P01-01",
                  session_id=key,review_status="Awaiting review")
    return dict(room=key,active=True,updated_at=now,started_at=now,interval_seconds=15,events=[],
        checkpoint_sha256=CHECKPOINT_SHA,
        participants={"P01":dict(permission=True,camera_ready=True,participant_instance="P01-01"),
                      "P02":dict(permission=False,camera_ready=False,participant_instance="P02-01")},
        records=[dict(participant_instance="P01-01",clip_id="demo",session_id=key,window_start_sec=1,
                 received_samples=32,valid_samples=1,risk_score=None,threshold_alert=None,behavior={},
                 camera_coverage=1,face_detection_coverage=.03125,status="insufficient_observation",
                 observation_state="partial_observation",sampled_blink_events=None)],
        guard_status={"P01-01":{kind:dict(state="active",at=now) for kind in ("keyboard_count","sustained_sound")}},
        guard_events=[dict(activity,kind="keyboard_count",value=4,edit_count=3,keydown_count=1),
                      dict(activity,id="b"*32,kind="sustained_sound",value=-10,threshold=-30)])


def visibility_snapshot():
    doc = snapshot()
    activity = doc["guard_events"][0]
    doc["guard_status"]["P01-01"]["page_visibility"] = dict(state="active", at=archive.now(), page_state="visible")
    for tag, action, duration in (("c","hidden",None), ("d","sustained_absence",30000), ("e","returned",32500)):
        doc["guard_events"].append(dict(id=tag*32, at=archive.now(), participant="P01",
            participant_instance=activity["participant_instance"], session_id=doc["room"], review_status="Awaiting review",
            kind="page_visibility", action=action, absence_id="c"*32, observed_ms=1700000000000+(duration or 0),
            duration_ms=duration, threshold=30))
    return doc


def test_visibility_summary_counts_only_paired_returns_and_isolates_connections():
    from engageguard_ready.monitoring import guard_groups
    events = visibility_snapshot()["guard_events"]
    totals = guard_groups(events)["P01-01"]
    assert totals["visibility_transitions"] == 2 and totals["absence_warnings"] == 1
    assert totals["observed_away_seconds"] == totals["longest_absence_seconds"] == 32.5
    assert totals["incomplete_absences"] == 0
    assert totals["pad_edits"] == 3 and totals["control_keydowns"] == 1
    second = [dict(e,absence_id="f"*32) for e in (events[-3],events[-1])]
    second[-1]["duration_ms"]=1100
    totals = guard_groups(events+second)["P01-01"]
    assert totals["observed_away_seconds"] == 33.6 and totals["longest_absence_seconds"] == 32.5
    second[-1]["participant_instance"]="P01-02"
    separated = guard_groups(second)
    assert all(t["observed_away_seconds"] is None and t["incomplete_absences"]==1 for t in separated.values())
    unknown = guard_groups(events[:-1]+[dict(events[-1],duration_ms=None)])["P01-01"]
    assert unknown["incomplete_absences"]==1 and unknown["observed_away_seconds"] is None
    legacy = guard_groups([dict(participant="P01",kind="keyboard_count",value=4)])["P01"]
    assert legacy["visibility_transitions"] is None and legacy["pad_edits"] is None


def test_summary_isolated_and_expired():
    doc=snapshot()
    doc["guard_status"]["P01-01"]["keyboard_count"]["at"]="2020-01-01T00:00:00+00:00"
    a,b=summary_rows(doc,doc["records"],doc["guard_events"],True)
    assert a["Keyboard actions"]==4 and a["Sound warnings"]==1 and a["Score"]=="—"
    assert a["Blinks"] is None and "disconnected" in a["Guard"]
    assert b["Keyboard actions"] is None and b["Sound warnings"] is None and b["Guard"]=="Disabled"
    doc["participants"]["P01"]["participant_instance"]="P01-02"
    old,new,_=summary_rows(doc,doc["records"],doc["guard_events"],True)
    assert old["Guard"]=="Disconnected" and new["Keyboard actions"] is None and new["Score"]=="—"


def test_live_ack_and_review_survive_reload(tmp_path,monkeypatch):
    app_test=pytest.importorskip("streamlit.testing.v1").AppTest
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    monkeypatch.setattr(archive,"ROOT",tmp_path)
    doc=snapshot()
    key=doc["room"]
    archive.write(tmp_path/"live_meetings",key,doc)
    app=app_test.from_file(str(Path(__file__).resolve().parents[1]/"app_final.py"),default_timeout=25)
    app.query_params["entry"]=issue()
    app.run().switch_page("pages/Live_Meeting.py").run()
    assert not app.exception
    assert any("Sound warning" in w.value for w in app.warning)
    assert "Sound warnings" in app.dataframe[0].value.columns
    assert app.dataframe[0].value.iloc[0]["Keyboard actions"]==4
    for action, expected in [("Acknowledge","Acknowledged"),("Mark activity reviewed","Reviewed")]:
        next(b for b in app.button if b.label==action).click().run()
        assert not app.exception
        assert archive.guard_rows(archive.load(key)[2])[0]["review_status"]==expected
    assert len(archive.guard_pending(doc))==1
    event = archive.guard_rows(archive.load(key)[2])[0]
    assert (event["value"], event["edit_count"], event["keydown_count"]) == (4, 3, 1)


def test_live_missed_faces_and_legacy_eyes_are_preserved():
    from engageguard_ready.monitoring import observations, coverage_cell, guidance, reason
    row = dict(received_samples=32, valid_samples=20, no_face_samples=12,
               observation_state="partial_observation", source_resolution="320x180",
               sampled_blink_events=0, eye_valid_seconds=3.47, risk_score=None)
    assert "20/32" in coverage_cell(row)
    assert reason(row) == "Face missed in 12 frames"
    assert "move closer" in guidance(row).lower()
    from unittest.mock import patch
    with patch("engageguard_ready.monitoring.table") as table, patch("engageguard_ready.monitoring.st") as ui:
        observations([row])
        assert "Blinks" not in table.call_args.args[0]
        assert "None seen" not in str(table.call_args)
        assert "blink" not in str(ui.dataframe.call_args).lower()
    assert row["sampled_blink_events"] == 0 and row["risk_score"] is None


def test_video_failures_are_distinct_from_usable_eyes_and_scores():
    from engageguard_ready.monitoring import reason
    assert reason(dict(received_samples=0, observation_state="camera_unavailable")) == "Camera unavailable"
    assert reason(dict(received_samples=0, observation_state="processing_failure")) == "Processing error"
    assert reason(dict(received_samples=9)) == "9/32 slots filled"
    assert reason(dict(received_samples=32, multiple_face_samples=12)) == "Multiple faces"
    assert reason(dict(received_samples=32, no_face_samples=32)) == "No face detected"
    assert reason(dict(received_samples=32, valid_samples=24, risk_score=0.0)) == ""
