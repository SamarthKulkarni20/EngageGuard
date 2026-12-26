"""Instructor-only controls. The separate guest server cannot access Studio."""
import datetime as dt
import json
import time

import streamlit as st

import engageguard_ready as ui
from EngageGuard_Host.controller import ROOT, host, run_diagnostics
from EngageGuard_Host.host_support import LOCAL_BASE
from EngageGuard_Host.preferences import profile_status
from EngageGuard_Host import tunnel_config as tstore
from EngageGuard_Host.tunnels import find_executable
from src.models.dense_runtime import CHECKPOINT_SHA
from src.dashboard import archive

st.set_page_config(page_title="EngageGuard | Meetings", layout="wide")
ui.apply()
from EngageGuard_Host.access import require_instructor
require_instructor()
if st.get_option("server.address") not in ("127.0.0.1", "localhost", "::1"):
    st.error("Host controls require the local launcher. Open Start EngageGuard.cmd on the host computer.")
    st.stop()

try:
    _saved_tunnel = tstore.load_config()
    _tunnel_load_error = None
except Exception:
    _saved_tunnel = dict(tstore.DEFAULT_CONFIG)
    _tunnel_load_error = "Saved tunnel configuration could not be read. Re-save or clear it below."

with st.sidebar:
    ui.navigation()
profile, base = profile_status()
info = host.status()

MESSAGES = {
    "settings_error": "Couldn’t open settings. Check the LiveKit Python environment and Tkinter.",
    "runtime_error": "A local Python environment is missing. Restore .venv, .venv-livekit and .venv-geometry.",
    "setup_error": "Meeting settings are unavailable. Open Connection settings and save your LiveKit details.",
    "lobby_error": "Couldn’t open the guest page. Close any previous server on port 8765 and try again.",
    "tunnel_error": "Couldn’t establish the public guest tunnel. Check your tunnel settings, executable installation, and internet connection. Local analysis and history remain available.",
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
    "checkpoint": "Preparing observations…",
    "tunnel": "Checking the student invitation link…",
    "connection": "Connecting to the room… This can take up to two minutes.",
    "closing": "Ending the meeting and saving observations…",
}


def snapshot(room):
    try:
        path = archive.ROOT / "live_meetings" / (room + ".json")
        doc = json.loads(path.read_text(encoding="utf-8"))
        age = (dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(doc["updated_at"])).total_seconds()
        if (doc["room"] == room and doc["checkpoint_sha256"] == CHECKPOINT_SHA
                and doc["active"] and 0 <= age < 8):
            return doc
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return None


def _render_connection_settings(current):
    if _tunnel_load_error:
        st.warning(_tunnel_load_error)
    expanded = (profile != "saved") or bool(_tunnel_load_error) or (current["state"] == "tunnel_error")
    with st.expander("Connection settings", expanded=expanded, icon=":material/settings:"):
        st.caption("Settings belong to this Windows account. Saved secrets stay encrypted. Leave a saved token blank to keep it.")
        if profile == 'saved':
            st.write("**LiveKit** · Credentials saved")
            if st.button("Edit LiveKit credentials", key="conn_edit_lk", disabled=current["running"] or current["editing"]):
                host.settings()
                st.rerun()
        st.divider()
        st.markdown("**Guest access**")
        providers = list(tstore.PROVIDERS)
        cur_idx = providers.index(_saved_tunnel["provider"]) if _saved_tunnel["provider"] in providers else 0
        chosen = st.selectbox(
            "Tunnel provider", providers, index=cur_idx,
            format_func=lambda p: tstore.PROVIDER_LABELS[p],
            disabled=current["running"],
        )
        domain_val = ""
        token_input = ""
        tunnel_name = ""
        exe_override = _saved_tunnel.get("executable", "")
        if chosen in ("ngrok", "cloudflare_named"):
            placeholder = "your-name.ngrok-free.dev" if chosen == "ngrok" else "meet.example.org"
            domain_val = st.text_input("Persistent public domain", value=_saved_tunnel.get("domain", ""), placeholder=placeholder, disabled=current["running"])
            saved_flag = _saved_tunnel.get("authtoken") if chosen == "ngrok" else _saved_tunnel.get("cf_token")
            tok_label = "ngrok authtoken (optional if already configured via ngrok CLI)" if chosen == "ngrok" else "Cloudflare Tunnel token"
            token_input = st.text_input(
                tok_label, value="", type="password",
                key=f"tunnel_tok_{chosen}_{st.session_state.get('token_revision', 0)}",
                placeholder="Saved securely — leave blank to keep" if saved_flag else "Paste token once (stored encrypted)",
                disabled=current["running"],
            )
        if chosen != "local":
            with st.expander("Advanced options"):
                try:
                    exe = find_executable(chosen, _saved_tunnel.get("executable", ""))
                    st.caption(f"Installed at {exe}" if exe else "Install the provider software before hosting.")
                except (ValueError, FileNotFoundError) as exc:
                    st.warning(str(exc))
                st.caption(tstore.auth_status(dict(_saved_tunnel, provider=chosen))[1])
                if chosen == "cloudflare_named":
                    tunnel_name = st.text_input("Existing named tunnel (optional, instead of token)", value=_saved_tunnel.get("tunnel_name", ""), disabled=current["running"])
                exe_override = st.text_input("Executable path override (optional; do not use Downloads)", value=_saved_tunnel.get("executable", ""), disabled=current["running"])
        if st.button("Save tunnel settings", disabled=current["running"]):
            new_cfg = {
                "provider": chosen,
                "domain": domain_val,
                "tunnel_name": tunnel_name,
                "executable": exe_override,
                "authtoken": (token_input.strip() or _saved_tunnel.get("authtoken", "")) if chosen == "ngrok" else "",
                "cf_token": (token_input.strip() or _saved_tunnel.get("cf_token", "")) if chosen == "cloudflare_named" else "",
            }
            try:
                if exe_override.strip():
                    find_executable(chosen, exe_override.strip())
                tstore.save_config(new_cfg)
            except (ValueError, FileNotFoundError, OSError) as exc:
                st.error(str(exc))
            else:
                st.session_state.pop("eg_diagnostics", None)
                st.session_state["token_revision"] = st.session_state.get("token_revision", 0) + 1
                st.rerun()
        if tstore.has_saved_config():
            confirm_clear = st.checkbox("Confirm clearing saved tunnel settings and switching to local access", key="confirm_clear_tunnel", disabled=current["running"])
            if st.button("Clear tunnel configuration", disabled=not confirm_clear or current["running"]):
                tstore.clear_config()
                st.session_state.pop("eg_diagnostics", None)
                st.rerun()


        st.divider()
        if st.button("Test connection", icon=":material/network_check:"):
            with st.spinner("Checking access…"):
                st.session_state.eg_diagnostics = run_diagnostics(current, network=True)
        diag = st.session_state.get("eg_diagnostics")
        if diag:
            st.caption("Last connection test")
            st.table([{"Check": label, "Result": str(diag.get(key) or "Not checked").replace("_", " ")}
                      for label, key in (("Internet", "internet"), ("LiveKit", "livekit_host"),
                                         ("Guest service", "guest_local"), ("Public address", "public_url_check"))])
        st.caption("Only the guest page on port 8765 can be shared. Keep Studio on port 8541 private.")


def new_meeting(current):
    left, right = st.columns([1.6, 1], gap="medium")
    with left, st.container(key="host_panel"):
        st.subheader("New meeting")
        if profile != "saved":
            st.write("Connect your LiveKit project to host a meeting. Local analysis and saved sessions are available now.")
            if st.button("Set up LiveKit", type="primary"):
                host.settings()
                st.rerun()
        else:
            a, b = st.columns(2, vertical_alignment="bottom")
            seats = a.selectbox("Student seats", [2, 3, 4], help="Your instructor seat is separate.")
            minutes = b.number_input("Duration (minutes)", 1, 30, 15)
            interval = st.number_input("Observation interval (seconds)", 15, 300, 60,
                                       help="Each observation lasts 10 seconds. The room closes after 120 observations or when time runs out.")
            if st.button("Start meeting", icon=":material/videocam:", type="primary", width="stretch"):
                host.start(seats, interval, minutes)
                st.rerun()
    with right:
        if profile == 'saved':
            st.html(f"""<section class="eg-plan"><h3>Session preview</h3>
                <div class="eg-cycle">
                    <div class="eg-ring" style="--share:{3600/interval:.2f}deg" aria-hidden="true"><b>10s</b></div>
                    <div><strong>Every {interval}s</strong>
                    <p>10s of video per observation</p><p>{interval-10}s between windows</p></div>
                </div>
                <div class="eg-plan-facts"><span>{seats} student seats</span><span>{minutes} min</span></div>
                <p>Students choose what to share. For clearer observations, keep one face in view with light from the front.</p>
                </section>""")
        else:
            ui.notice("Hosting a session", "After setup, start a meeting to get a shared student invitation and a private instructor link.")
    _render_connection_settings(current)


def controls(current, room):
    left, middle, right = st.columns([1, 1, .8], vertical_alignment="center")
    presenter = current["codes"].get("instructor")
    if presenter:
        left.link_button("Enter as instructor", LOCAL_BASE+"#code="+presenter, type="primary", width="stretch")
    elif left.button("Renew instructor link", width="stretch"):
        host.send("REPLACE instructor", room)
    middle.page_link("pages/Live_Meeting.py", query_params={"room":room}, label="View live analytics", icon=":material/monitoring:")
    if right.button("End meeting", icon=":material/call_end:", width="stretch"):
        st.session_state["confirm_end"] = room


def live(current, room):
    doc = snapshot(room)
    remaining = max(0, int(current["expires"]-time.time()))
    tunnel = current.get("tunnel") or {}
    if tunnel.get("provider") not in ("local", None) and tunnel.get("state") != "ready":
        st.warning(tunnel.get("detail") or "Remote guests may be unable to join. Reconnect guest access.")
        if st.button("Reconnect", icon=":material/refresh:"):
            host.reconnect_tunnel()
    if doc is None or not remaining:
        st.warning("Waiting for a current room update. Invitations are temporarily hidden.")
        if st.button("End meeting"):
            st.session_state["confirm_end"] = room
    else:
        people = doc["participants"]
        seats = [s for s in current["codes"] if s.startswith("P")]
        issued = set(current.get("issued", []))
        ui.metrics([("Time left", f"{remaining//60}:{remaining%60:02}"), ("Present", f"{len(people)} / {len(seats)}"),
                    ("Permission granted", sum(p["permission"] is True for p in people.values())),
                    ("Observations", len(doc["records"]))])
        controls(current, room)
    if st.session_state.get("confirm_end") == room:
        st.warning("End this meeting for everyone? Completed observations will remain in session history.")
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
    with st.container(key="invite"):
        st.subheader("Shared student invitation")
        shared = current["codes"].get("shared")
        if shared:
            st.caption("This link works only on this computer." if current["base"] == LOCAL_BASE else
                       "Use the copy button to invite students. Keep the instructor link private.")
            st.code(current["base"]+"#code="+shared, language=None, wrap_lines=True)
            st.link_button("Join on this computer", LOCAL_BASE+"#code="+shared)
        else:
            st.info("Shared invitation disabled.")
        with st.expander("Manage invitations"):
            st.link_button("Open guest page", current["base"])
            if shared and st.button("Revoke shared link"):
                host.send("REVOKE_SHARED", room)
            if st.button("Generate new shared link"):
                host.send("ROTATE_SHARED", room)
    st.subheader("Student seats")
    st.caption("Assigned seats stay reserved. Send a recovery link only to the original student.")
    for seat in seats:
        code = current["codes"].get(seat)
        if seat in people:
            st.write(f"**{seat}** · Present · Observation " + ("granted" if people[seat]["permission"] else "off"))
        elif seat in issued:
            st.write(f"**{seat}** · Assigned, currently away")
            wait = max(0, int(current.get("recovery_after", {}).get(seat, 0)-time.time()+0.999))
            if wait:
                st.caption(f"Recovery available in {wait}s if the seat remains absent.")
            if st.button("Issue recovery code", key=f"replace_{room}_{seat}", disabled=bool(wait)):
                host.send("REPLACE " + seat, room)
            if code:
                st.code(current["base"]+"#code="+code, language=None, wrap_lines=True)
        else:
            st.caption(f"{seat} · Available")
    with st.expander("Connection diagnostics"):
        st.text(f"Room {room}")
        st.text(f"Guest access · {tunnel.get('state') or 'Local'}")
        if st.button("Test connection"):
            st.session_state.eg_diagnostics = run_diagnostics(current, network=True)
        diag = st.session_state.get("eg_diagnostics")
        if diag:
            st.write("Last test · " + " / ".join(str(diag.get(k) or "Not checked") for k in ("internet","livekit_host","public_url_check")))


def dashboard():
    current = host.status()
    if (current["running"], current["editing"]) != (info["running"], info["editing"]):
        st.rerun()
    state, room = current["state"], current["room"]
    local = _saved_tunnel["provider"] == "local" and base == LOCAL_BASE
    label = "Local access only" if local else "Configured"
    if profile != "saved" or _tunnel_load_error:
        label = "Setup needed"
    if current["running"]:
        label = "Ending" if state=="closing" else "In progress" if state=="live" else "Starting"
    if state in MESSAGES:
        label = "Needs attention"
    ui.title("Meetings", dt.datetime.now().strftime("%A, %d %B %Y"), status=label, tone="warn" if label in ("Setup needed","Needs attention") else "good")
    if current["editing"]:
        st.info("Finish setup in the Meeting settings window. This page will update automatically.")
        return
    if state in MESSAGES:
        msg = MESSAGES[state]
        if state == "tunnel_error" and current.get("error_detail"):
            msg += " " + current["error_detail"]
        st.error(msg)
    elif state in ("ended", "completed", "cancelled"):
        st.success({"ended":"Meeting ended.", "completed":"Meeting complete. The duration or observation limit was reached.",
                    "cancelled":"Meeting setup cancelled."}[state])
    if current["running"]:
        if state in PROGRESS:
            st.info(PROGRESS[state])
            if state != "closing" and st.button("Cancel setup"):
                host.send("STOP", room)
                st.rerun()
        else:
            live(current, room)
        return
    if room:
        st.page_link("pages/Live_Meeting.py", query_params={"room":room}, label="Review last meeting", icon=":material/history:")
    new_meeting(current)


if info["running"] or info["editing"]:
    st.fragment(run_every="2s")(dashboard)()
else:
    dashboard()
