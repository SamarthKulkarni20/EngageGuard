"""No cloud, credential files, cameras or live data needed."""
from unittest.mock import patch
from pathlib import Path
import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest


def page():
    from EngageGuard_Host.access import issue
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app_final.py"), default_timeout=15)
    app.query_params["entry"] = issue()
    return app.run().switch_page("pages/Meetings.py").run()


def test_missing_profile():
    with patch("EngageGuard_Host.preferences.profile_status", return_value=("missing",None)):
        app = page()
        assert not app.exception
        assert "Set up LiveKit" in [b.label for b in app.button]


def test_start_options():
    with (patch("EngageGuard_Host.preferences.profile_status",return_value=("saved","http://127.0.0.1:8765/")),
          patch("EngageGuard_Host.controller.host.start") as start):
        app = page()
        assert not app.exception
        next(b for b in app.button if b.label == "Start meeting").click().run()
        assert not app.exception
        start.assert_called_once_with(2,60,15)
