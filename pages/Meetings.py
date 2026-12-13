"""Instructor-only controls. The separate guest server cannot access Studio."""
import datetime as dt
import json
import time
import re

import streamlit as st

import engageguard_ready as ui
from EngageGuard_Host.controller import ROOT, host
from EngageGuard_Host.host_support import LOCAL_BASE
from EngageGuard_Host.preferences import profile_status
from src.models.dense_runtime import CHECKPOINT_SHA

st.set_page_config(page_title="EngageGuard | Meetings", layout="wide")
ui.apply()
from EngageGuard_Host.access import require_instructor
require_instructor()
if st.get_option("server.address") not in ("127.0.0.1", "localhost", "::1"):
    st.error("Host controls require the local launcher. Open Start EngageGuard.cmd on the host computer.")
    st.stop()
with st.sidebar:
    ui.navigation()
    st.html('<div class="eg-section">Meeting settings</div>')
    profile, base = profile_status()
    info = host.status()
    if profile == "saved":
        st.caption("Saved for this Windows account. The connection is checked when you start a meeting.")
    elif profile == "invalid":
        st.warning("The saved profile needs attention. Check the project and guest addresses.")
    else:
        st.caption("Set up LiveKit once on this computer.")
    if st.button("Connection settings", icon=":material/settings:", width="stretch",
                 disabled=info["running"] or info["editing"]):
        host.settings()
        st.rerun()
    st.caption("Project credentials are entered in a separate Windows dialog. Share only the student invitation. Keep the instructor link private.")

ui.title("Meetings", "Host a private session for adult volunteers, and review their authorized observations.")
MESSAGES = {
    "settings_error": "Couldn’t open settings. Check the LiveKit Python environment and Tkinter.",
    "runtime_error": "A local Python environment is missing. Restore .venv, .venv-livekit and .venv-geometry.",
    "setup_error": "Meeting settings are unavailable. Open Connection settings and save your project details.",
    "lobby_error": "Couldn’t open the guest page. Close any previous server on port 8765 and try again.",
    "connection_error": "The observer couldn’t connect. Check your internet connection and the LiveKit project URL, key and secret.",
    "checkpoint_error": "The frozen model check failed. Check the original model files and Studio environment.",
    "analysis_error": "Observation stopped because the analyzer encountered an error. Check the local runtime and snapshot folder.",
    "snapshot_error": "Observation stopped, but the final snapshot could not be written. Check free disk space and access to the snapshot folder. The last saved version is available in history.",
    "cleanup_error": "The local analyzer stopped. Room closure is unconfirmed. Check the room in the LiveKit dashboard and ask guests to leave.",
    "revocation_error": "The room closed, but token revocation could not be confirmed for every seat. Check the LiveKit dashboard.",
    "unexpected": "The meeting service exited unexpectedly. Check the LiveKit dashboard for an open room before restarting.",
    "interrupted": "The observer lost its connection. The meeting ended. Start a new session to resume.",
}
PROGRESS = {
    "lobby": "Opening the private guest page…",
    "checkpoint": "Verifying the frozen model…",
    "connection": "Connecting the observer to LiveKit… This can take up to two minutes.",
    "closing": "Stopping observation and closing the room…",
}


def snapshot(room):
    try:
        path = ROOT / "outputs" / "live_meetings" / (room + ".json")
        doc = json.loads(path.read_text(encoding="utf-8"))
        age = (dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(doc["updated_at"])).total_seconds()
        if (doc["room"] == room and doc["checkpoint_sha256"] == CHECKPOINT_SHA
                and doc["active"] and 0 <= age < 8):
            return doc
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return None


def dashboard():
    current = host.status()
    if (current["running"], current["editing"]) != (info["running"], info["editing"]):
        st.rerun()
    state, room = current["state"], current["room"]
    if current["editing"]:
        st.info("Finish setup in the Meeting settings window. This page will update when you close it.")
        return
    if state in MESSAGES:
        st.error(MESSAGES[state])
    elif state in ("ended", "completed", "cancelled"):
        st.success({"ended":"Meeting ended.", "completed":"Meeting complete. The duration or observation limit was reached.",
                    "cancelled":"Meeting setup cancelled."}[state])
    if current["running"]:
        if state in PROGRESS:
            st.info(PROGRESS[state])
            if state != "closing" and st.button("Cancel setup"):
                host.send("STOP", room)
                st.rerun()
            return
        doc = snapshot(room)
        remaining = max(0, int(current["expires"]-time.time()))
        if doc is None or not remaining:
            st.warning("Waiting for a current analyzer snapshot. Invitations are hidden.")
        else:
            people = doc["participants"]
            ui.notice("Observer connected", f'{room} · {remaining//60}:{remaining%60:02} remaining')
            st.markdown(f'**{len(people)} students present** · {sum(p["permission"] is True for p in people.values())} with observation permission · {len(doc["records"])} completed windows')
        left, right = st.columns(2)
        left.page_link("pages/Live_Meeting.py", query_params={"room":room}, label="View live analytics", icon=":material/monitoring:")
        if right.button("End meeting", width="stretch"):
            st.session_state["confirm_end"] = room
        if st.session_state.get("confirm_end") == room:
            st.warning("End this meeting for everyone? Completed observations will remain available.")
            yes, no = st.columns(2)
            if yes.button("End for everyone", type="primary"):
                host.send("STOP", room)
                st.session_state.pop("confirm_end", None)
                st.rerun()
            if no.button("Keep meeting open"):
                st.session_state.pop("confirm_end", None)
                st.rerun()
        if doc is None or not remaining:
            return
        st.subheader("Meeting invitations")
        st.caption("Share one student link with all invited students. The instructor link is private.")
        if current["base"] == LOCAL_BASE:
            st.info("These invitations work only on this computer.")
        st.link_button("Open guest page", current["base"])
        presenter=current["codes"].get("instructor")
        if presenter:
            st.link_button("Enter as instructor", LOCAL_BASE+"#code="+presenter, type="primary")
        elif st.button("Renew my instructor invitation"):
            host.send("REPLACE instructor",room)
        seats = [s for s in current["codes"] if s.startswith("P")]
        issued = set(current.get("issued", []))
        shared = current["codes"].get("shared")
        with st.container(border=True):
            st.markdown("**Shared student invitation**")
            st.caption(f"{sum(s in issued for s in seats)} / {len(seats)} student seats assigned · {len(people)} currently present")
            if shared:
                st.code(current["base"]+"#code="+shared, language=None, wrap_lines=True)
                st.link_button("Join on this computer", LOCAL_BASE+"#code="+shared)
                st.caption("The same link works for each new student until all seats are assigned.")
                if st.button("Revoke shared link"):
                    host.send("REVOKE_SHARED",room)
            else:
                st.info("Shared invitation disabled.")
            if st.button("Generate new shared link"):
                host.send("ROTATE_SHARED",room)
        with st.expander("Student status and private rejoin invitations"):
            st.caption("A seat stays assigned for this meeting. For a disconnected student, wait at least 95 seconds after their last code exchange, then issue a private recovery link to that same student. Never share it with someone else.")
            for seat in seats:
                code = current["codes"].get(seat)
                if seat in people:
                    st.write(f"**{seat}** · Present · Observation " + ("granted" if people[seat]["permission"] else "not granted"))
                elif seat in issued:
                    st.write(f"**{seat}** · Assigned, not currently present")
                    wait = max(0, int(current.get("recovery_after", {}).get(seat, 0)-time.time()+0.999))
                    if wait:
                        st.caption(f"Recovery available in {wait}s if the seat remains absent.")
                    if st.button("Issue recovery code", key=f"replace_{room}_{seat}", disabled=bool(wait)):
                        host.send("REPLACE " + seat, room)
                    if code:
                        st.code(current["base"]+"#code="+code, language=None, wrap_lines=True)
                else:
                    st.caption(f"{seat} · Available")
        return

    if room:
        st.caption("Last room · " + room)
        st.page_link("pages/Live_Meeting.py", query_params={"room":room}, label="Review saved observations", icon=":material/history:")
    with st.container(key="host_panel", border=True):
        st.subheader("Host a meeting")
        if profile != "saved":
            st.write("Connect your LiveKit Cloud project to create a room. You’ll only need to enter your credentials once.")
            if st.button("Set up LiveKit", type="primary"):
                host.settings()
                st.rerun()
        else:
            if base == LOCAL_BASE:
                st.caption("Local invitations · this computer only")
            else:
                st.caption("Guest service · " + base)
                st.caption("Remote guests need a working HTTPS proxy to port 8765.")
            with st.form("meeting_options"):
                seats = st.selectbox("Student seats", [2, 3, 4], help="Maximum student identities for this meeting. Instructor and observer have separate connections.")
                minutes = st.number_input("Duration (minutes)", 1, 30, 15)
                interval = st.number_input("Observation interval (seconds)", 15, 300, 60)
                st.caption("10-second windows · Up to 120 completed observations. Each participant controls their own permission.")
                if st.form_submit_button("Start meeting", type="primary", width="stretch"):
                    host.start(seats, interval, minutes)
                    st.rerun()
    st.divider()
    st.page_link("app_final.py", label="Review a local recording or explore the sample", icon=":material/space_dashboard:")
    st.page_link("pages/Observed_Sessions.py", label="Browse meeting history", icon=":material/history:")


if info["running"] or info["editing"]:
    st.fragment(run_every="2s")(dashboard)()
else:
    dashboard()
