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
        guard_events=[dict(activity,kind="keyboard_count",value=4),
                      dict(activity,id="b"*32,kind="sustained_sound",value=-10,threshold=-30)])


def test_summary_isolated_and_expired():
    doc=snapshot()
    doc["guard_status"]["P01-01"]["keyboard_count"]["at"]="2020-01-01T00:00:00+00:00"
    a,b=summary_rows(doc,doc["records"],doc["guard_events"],True)
    assert a["Keys"]==4 and a["Sound warnings"]==1 and a["Score"]=="—"
    assert a["Blinks"] is None and "disconnected" in a["Guard"]
    assert b["Keys"] is None and b["Sound warnings"] is None and b["Guard"]=="Disabled"
    doc["participants"]["P01"]["participant_instance"]="P01-02"
    old,new,_=summary_rows(doc,doc["records"],doc["guard_events"],True)
    assert old["Guard"]=="Disconnected" and new["Keys"] is None and new["Score"]=="—"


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
    assert app.dataframe[0].value.iloc[0]["Keys"]==4
    for action, expected in [("Acknowledge","Acknowledged"),("Mark activity reviewed","Reviewed")]:
        next(b for b in app.button if b.label==action).click().run()
        assert not app.exception
        assert archive.guard_rows(archive.load(key)[2])[0]["review_status"]==expected
    assert len(archive.guard_pending(doc))==1
