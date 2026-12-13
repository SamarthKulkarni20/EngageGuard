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
        assert len(app.tabs) == 5
        assert app.sidebar.button[0].disabled
        assert not app.get("download_button")
        assert not app.session_state["ui_batches"]
        assert not app.session_state["approved_history"]
        observe.assert_not_called()

        app.sidebar.text_input[2].set_value("fixture.mp4").run()
        assert app.sidebar.button[0].disabled
        observe.assert_not_called()
        app.sidebar.checkbox[0].check().run()
        observe.assert_not_called()
        observe.return_value = dict(
            source="video", mode="periodic", wall_seconds=1,
            records=[dict(window_start_sec=i*60, window_end_sec=i*60+10,
                          valid_samples=0, risk_score=None, threshold_alert=None,
                          status="insufficient_observation", behavior={})
                     for i in range(5)])
        app.sidebar.button[0].click().run()
        assert not app.exception
        observe.assert_called_once()
        assert len(app.get("download_button")) == 2
        batch = app.session_state["ui_batches"][0]
        assert all(r["risk_score"] is None for r in batch["records"])
        assert batch["queue"]["selected_count"] == 0
        assert not app.session_state["approved_history"]
        app.sidebar.button[0].click().run()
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
