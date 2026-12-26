"""Exercise the Studio without opening devices, reading media or running inference."""
from pathlib import Path
from unittest.mock import patch

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
ROOT = Path(__file__).resolve().parents[1]


def test_preview_and_observation_gate(tmp_path, monkeypatch):
    from src.dashboard import archive
    from EngageGuard_Host.access import issue
    monkeypatch.setattr(archive, "ROOT", tmp_path)
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    with patch("src.models.dense_runtime.observe") as observe:
        app = AppTest.from_file(str(ROOT / "app_final.py"), default_timeout=20)
        app.query_params["entry"]=issue()
        app.run()
        assert not app.exception
        source = app.get('segmented_control')[0]
        source.set_value("Sample").run()
        assert not app.exception
        assert len(app.tabs) == 5
        assert not app.get("download_button")
        assert not app.session_state["approved_history"]
        observe.assert_not_called()
        app.get('segmented_control')[0].set_value('Recording').run()
        app.radio[0].set_value('Local file path').run()
        assert next(b for b in app.button if b.label=='Run observations').disabled
        assert not app.get("download_button")
        assert not app.session_state["ui_batches"]
        assert not app.session_state["approved_history"]
        observe.assert_not_called()

        next(i for i in app.text_input if i.label=='Local video path').set_value("fixture.mp4").run()
        assert next(b for b in app.button if b.label=='Run observations').disabled
        observe.assert_not_called()
        app.checkbox[0].check().run()
        observe.assert_not_called()
        observe.return_value = dict(
            source="video", mode="periodic", wall_seconds=1,
            records=[dict(window_start_sec=i*60, window_end_sec=i*60+10,
                          valid_samples=0, risk_score=None, threshold_alert=None,
                          status="insufficient_observation", behavior={})
                     for i in range(5)])
        next(b for b in app.button if b.label=='Run observations').click().run()
        assert not app.exception
        observe.assert_called_once()
        assert len(app.get("download_button")) == 2
        batch = app.session_state["ui_batches"][0]
        assert all(r["risk_score"] is None for r in batch["records"])
        assert batch["queue"]["selected_count"] == 0
        assert not app.session_state["approved_history"]
        next(b for b in app.button if b.label=='Run observations').click().run()
        observe.assert_called_once()
        assert len(app.session_state["ui_batches"]) == 1
        assert app.error


def test_meeting_control_contract():
    import re
    html = (ROOT / "meet/index.html").read_text(encoding="utf8")
    js = (ROOT / "meet/meet.js").read_text(encoding="utf8")
    ids = re.findall(r'id="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r"\$\('([^']+)'\)", js)) <= set(ids)
    assert 'id="adult" type="checkbox" required' in html
    assert 'id="withdraw" class="secondary" disabled' in html
    assert 'id="token" type="password"' in html

def test_history_counts_seats_across_rejoins(tmp_path, monkeypatch):
    from src.dashboard import archive
    from EngageGuard_Host.access import issue
    monkeypatch.setattr(archive, "ROOT", tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    key = "eg-meet-000000000001"
    stamp = archive.now()
    archive.record_stage(key, "ended", stamp)
    archive.write(tmp_path / "live_meetings", key, dict(
        room=key, started_at=stamp, updated_at=stamp,
        participants={"P01": {"participant_instance": "P01-02"}},
        events=[dict(participant="P02", event="permission_denied"),
                dict(participant="observer", event="stopped")],
        records=[dict(student_id="P01", participant_instance=who, risk_score=None,
                      status="insufficient_observation", window_start_sec=i * 15)
                 for i, who in enumerate(["P01-01", "P01-02"])]))
    app = AppTest.from_file(str(ROOT / "app_final.py"), default_timeout=20)
    app.query_params["entry"] = issue()
    with patch("engageguard_ready.metrics") as metrics:
        app.run().switch_page("pages/Observed_Sessions.py").run()
        assert not app.exception
        assert dict(metrics.call_args.args[0])["Participants seen"] == 2
        assert dict(metrics.call_args.args[0])["Scored"] == "0 / 2"
    assert len(archive.load(key)[2]["records"]) == 2


def test_profile_editor_keeps_saved_secrets_out_of_inputs():
    """Exercise the native form with substitutes for Tk widgets and DPAPI storage."""
    from unittest.mock import MagicMock
    from EngageGuard_Host import preferences
    saved = dict(url="wss://example.livekit.cloud", key="test-key", secret="test-secret",
                 base=preferences.store.LOCAL_BASE)
    entries = [MagicMock() for _ in range(4)]
    for field, value in zip(entries, [saved['url'], "", "", ""]):
        field.get.return_value = value
    with (patch.object(preferences, "tk") as tk, patch.object(preferences, "ttk") as widgets,
          patch.object(preferences.store, "load_profile", return_value=saved),
          patch.object(preferences, "validate") as validate,
          patch.object(preferences.store, "save_profile") as save):
        window = tk.Tk.return_value
        window.winfo_screenwidth.return_value = 1366
        window.winfo_screenheight.return_value = 768
        window.winfo_width.return_value = 500
        window.winfo_height.return_value = 500
        widgets.Entry.side_effect = entries
        preferences.main()
        entries[1].insert.assert_not_called()
        entries[2].insert.assert_not_called()
        submit = next(call.kwargs["command"] for call in widgets.Button.call_args_list
                      if call.kwargs["text"] == "Save settings")
        submit()
        validate.assert_called_once_with(saved)
        save.assert_called_once_with(saved)
