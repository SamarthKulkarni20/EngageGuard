import os
import time
from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest
from EngageGuard_Host import access
from src.dashboard import archive

ROOT = Path(__file__).resolve().parents[1]


def test_ticket_one_use(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    ticket = access.issue()
    assert access.consume(ticket)
    assert not access.consume(ticket)
    assert not access.consume("invalid")
    expired = access.issue()
    past = time.time() - 121
    os.utime(access.ticket_file(expired), (past, past))
    assert not access.consume(expired)


@pytest.mark.parametrize("page",["app_final.py","pages/Meetings.py","pages/Live_Meeting.py","pages/Observed_Sessions.py"])
def test_direct_request_locked(page):
    app = AppTest.from_file(str(ROOT/page),default_timeout=15).run()
    assert not app.exception
    assert app.title[0].value == "Instructor workspace"
    assert not app.get("download_button") and not app.button


def test_local_history_restart_duplicate_export_and_delete(tmp_path,monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    monkeypatch.setattr(archive,"ROOT",tmp_path)
    batch=dict(source="camera",records=[dict(student_id="demo",session_id="a",clip_id="a:1",risk_score=None,status="insufficient_observation")])
    key=archive.save_local(batch)
    with pytest.raises(FileExistsError): archive.save_local(batch)
    app=AppTest.from_file(str(ROOT/"app_final.py"),default_timeout=15)
    app.query_params["entry"]=access.issue()
    app.run().switch_page("pages/Observed_Sessions.py").run()
    assert not app.exception
    assert len(app.get("download_button"))==2
    app.selectbox[0].select("Live meeting").run()
    assert not app.get("download_button")
    app.selectbox[0].select("Webcam").run()
    assert len(app.get("download_button"))==2
    app.checkbox[0].check().run()
    next(b for b in app.button if b.label=="Delete from history").click().run()
    assert archive.entries()==[]
    assert not app.exception


def test_meeting_lifecycle_zero_results(tmp_path,monkeypatch):
    monkeypatch.setattr(archive,"ROOT",tmp_path)
    key="eg-meet-0123456789ab"
    started=archive.now()
    archive.record_stage(key,"starting",started)
    with pytest.raises(ValueError):archive.delete(key)
    archive.record_stage(key,"connection_error",started)
    assert archive.load(key)[1]=="connection_error"
    archive.write(tmp_path/"live_meetings",key,dict(active=False,room=key,records=[],updated_at=started))
    archive.record_stage(key,"ended",started)
    assert archive.entries()==[key] and archive.load(key)[2]["records"]==[]
    archive.delete(key)
    assert archive.entries()==[]

def test_fixed_reference_survives_reload_and_isolated_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "ROOT", tmp_path)
    room = "eg-meet-0123456789ab"
    instance = "P01-01"
    approved = {"ids": ["fixture"], "cutoff": 300}
    archive.record_stage(room, "ended", archive.now())
    archive.approve(room, instance, approved)
    assert archive.approved(room) == {(room, instance): approved}
    with pytest.raises(ValueError):
        archive.approve(room, instance, {"ids": [], "cutoff": 999})
    assert not archive.approved("eg-meet-0123456789ac")
    archive.delete(room)
    assert not archive.approved(room)


def test_guard_review_survives_new_archive_read(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "ROOT", tmp_path)
    room="eg-meet-0123456789ab"
    stamp=archive.now()
    event=dict(at=stamp,participant="P01",kind="keyboard_count",value=3,review_status="Awaiting review")
    archive.record_stage(room,"ended",stamp)
    archive.write(tmp_path/"live_meetings",room,dict(room=room,records=[],guard_events=[event]))
    archive.review_guard(room,stamp)
    assert archive.guard_rows(archive.load(room)[2])[0]["review_status"]=="Reviewed"
    archive.delete(room)
    assert not (tmp_path/"guard_reviews"/(room+".json")).exists()
