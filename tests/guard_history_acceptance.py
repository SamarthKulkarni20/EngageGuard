"""Reopen a controlled browser-test room in an independent Studio process."""
import sys
from pathlib import Path
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from EngageGuard_Host.access import issue
from src.dashboard import archive

if __name__ == "__main__":
    room = sys.argv[1]
    _, status, doc = archive.load(room)
    assert status in ("ended","completed","revocation_error")
    events = archive.guard_rows(doc)
    assert {e["kind"] for e in events} == {"keyboard_count","sustained_sound"}
    assert len({e["participant"] for e in events}) == 1
    app = AppTest.from_file(str(ROOT/"app_final.py"),default_timeout=30)
    app.query_params["entry"] = issue()
    app.run().switch_page("pages/Observed_Sessions.py").run()
    assert not app.exception
    selector = next(s for s in app.selectbox if s.label=="Saved session")
    selector.select_index(next(i for i,v in enumerate(selector.options) if room in v)).run()
    assert not app.exception
    assert any(s.value=="Student-reported Guard activity" for s in app.subheader)
    print("Fresh Studio session reopened the finalized room and its isolated Guard events.")
