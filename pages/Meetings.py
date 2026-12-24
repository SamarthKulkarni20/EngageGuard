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
    st.html('<div class="eg-section">Connection status</div>')
    profile, base = profile_status()
    info = host.status()
    st.caption(f"LiveKit: {'Configured' if profile == 'saved' else 'Needs attention' if profile == 'invalid' else 'Not configured'}")
    st.caption(f"Tunnel: {tstore.PROVIDER_LABELS[_saved_tunnel['provider']].split(' (')[0]}")
    if profile == "saved":
        st.caption("LiveKit credentials stay encrypted in Windows DPAPI on this account.")
    elif profile == "invalid":
        st.warning("The saved LiveKit profile needs attention. Open Connection settings.")
    if st.button("Edit LiveKit credentials", icon=":material/settings:", width="stretch",
                 disabled=info["running"] or info["editing"]):
        host.settings()
        st.rerun()
    st.caption("Share only the student invitation. Keep the instructor link private.")

ui.title("Meetings", "Host a private session for adult volunteers, and review their authorized observations.")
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
    "checkpoint": "Verifying the frozen model…",
    "tunnel": "Establishing the public guest tunnel and verifying connectivity…",
    "connection": "Connecting the observer to LiveKit… This can take up to two minutes.",
    "closing": "Stopping observation, closing the tunnel, and closing the room…",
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


def _render_status_strip(current, diag):
    tinfo = current.get("tunnel") or {}
    provider = tinfo.get("provider") if current["running"] else _saved_tunnel["provider"]
    guest_state = "Running" if current["running"] else ("Port busy" if diag["guest_local"] == "port_busy" else "Standby")
    if diag.get("checked_network"):
        net_label = "Online" if diag["internet"] == "reachable" else "Offline"
        lk_map = {"reachable": "Reachable", "missing": "Not set", "dns_error": "DNS error", "unreachable": "Unreachable", "invalid_url": "Invalid URL"}
        lk_label = "Connected" if (current["running"] and current["state"] == "live") else lk_map.get(diag["livekit_host"], "Unknown")
    else:
        net_label = "Not checked"
        lk_label = "Connected" if (current["running"] and current["state"] == "live") else ("Configured" if profile == "saved" else "Not set")
    if provider == "local":
        tun_label = "Local-only"
    elif current["running"]:
        tun_label = {"ready": "Ready", "connecting": "Connecting", "verifying": "Verifying", "disconnected": "Disconnected", "error": "Error"}.get(tinfo.get("state"), "Starting")
    elif current["state"] == "tunnel_error":
        tun_label = "Error"
    else:
        tun_label = "Standby" if diag.get("executable") else "CLI missing"
    meeting_label = "Live" if (current["running"] and current["state"] == "live") else ("Starting" if current["running"] else ("Ready" if profile == "saved" else "Setup needed"))
    public_url = (current["base"] if current["running"] else tstore.effective_default_base(_saved_tunnel, base))
    if provider == "cloudflare_quick" and not current["running"]:
        public_url = "Assigned on start"
    cols = st.columns(5)
    cols[0].metric("Workspace", "Ready")
    cols[1].metric("Guest gateway", guest_state)
    cols[2].metric("Internet / LiveKit", f"{net_label} · {lk_label}")
    cols[3].metric("Public tunnel", tun_label)
    cols[4].metric("Meeting", meeting_label)
    st.caption(f"Guest address: `{public_url}` · Provider: {tstore.PROVIDER_LABELS.get(provider, provider).split(' (')[0]}")
    if tinfo.get("state") in ("disconnected", "error") and tinfo.get("detail"):
        st.warning(tinfo["detail"])
    bar_l, bar_r = st.columns([1, 1])
    if bar_l.button("Test connection", icon=":material/network_check:", width="stretch"):
        st.session_state["eg_diagnostics"] = run_diagnostics(current, network=True)
        st.rerun()
    can_reconnect = current["running"] and current["state"] == "live" and provider != "local" and tinfo.get("state") != "ready"
    if can_reconnect and bar_r.button("Reconnect", icon=":material/refresh:", width="stretch"):
        host.reconnect_tunnel()
        st.rerun()
    elif current["running"] and current["state"] == "live" and current["codes"].get("shared"):
        bar_r.caption("Use the copy icon on the student invitation below to share.")
    if diag.get("checked_network") and diag.get("public_url_check"):
        st.caption("Public URL probe: " + ("Reachable" if diag["public_url_check"] == "reachable" else diag["public_url_check"]))


def _render_connection_settings(current):
    if _tunnel_load_error:
        st.warning(_tunnel_load_error)
    expanded = (profile != "saved") or bool(_tunnel_load_error) or (current["state"] == "tunnel_error")
    with st.expander("Connection settings", expanded=expanded):
        st.caption("Configure LiveKit and your guest tunnel once. Credentials are stored with Windows DPAPI on this account and never echoed to the browser.")
        lc, rc = st.columns(2)
        with lc:
            st.markdown("**LiveKit project**")
            st.caption(f"Status: {'Saved' if profile == 'saved' else 'Invalid profile' if profile == 'invalid' else 'Not configured'}")
            if st.button("Edit LiveKit credentials" if profile == "saved" else "Configure LiveKit",
                         key="conn_edit_lk", disabled=current["running"] or current["editing"]):
                host.settings()
                st.rerun()
        with rc:
            st.markdown("**Quick mode**")
            if st.button("Use local-only mode", disabled=current["running"] or _saved_tunnel["provider"] == "local"):
                try:
                    tstore.save_config(dict(tstore.DEFAULT_CONFIG))
                except (ValueError, OSError) as exc:
                    st.error(f"Could not save local-only mode: {exc}")
                else:
                    st.session_state.pop("eg_diagnostics", None)
                    st.rerun()
        st.divider()
        st.markdown("**Public guest tunnel** (exposes only `127.0.0.1:8765`, never Studio `8541`)")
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
                key=f"tunnel_tok_{chosen}_{int(bool(saved_flag))}",
                placeholder="Saved securely — leave blank to keep" if saved_flag else "Paste token once (stored encrypted)",
                disabled=current["running"],
            )
        if chosen != "local":
            with st.container():
                exe_info = None
                exe_err = None
                try:
                    exe_info = find_executable(chosen, _saved_tunnel.get("executable", ""))
                except (ValueError, FileNotFoundError) as exc:
                    exe_err = str(exc)
                acode, adetail = tstore.auth_status(dict(_saved_tunnel, provider=chosen))
                st.caption(f"CLI installation: {'Installed (`' + exe_info + '`)' if exe_info else ('Issue: ' + exe_err if exe_err else 'Not installed — see docs/FIRST_TIME_SETUP.md')}")
                st.caption(f"Authentication: {adetail}")
            with st.expander("Advanced options"):
                if chosen == "cloudflare_named":
                    tunnel_name = st.text_input("Existing named tunnel (optional, instead of token)", value=_saved_tunnel.get("tunnel_name", ""), disabled=current["running"])
                exe_override = st.text_input("Executable path override (optional; do not use Downloads)", value=_saved_tunnel.get("executable", ""), disabled=current["running"])
        if st.button("Save tunnel settings", type="primary", disabled=current["running"]):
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
                st.success("Tunnel settings saved securely with Windows DPAPI.")
                st.rerun()
        if tstore.has_saved_config():
            confirm_clear = st.checkbox("Confirm clearing saved tunnel configuration (preserves LiveKit credentials and saved observations)", key="confirm_clear_tunnel", disabled=current["running"])
            if st.button("Clear tunnel configuration", disabled=not confirm_clear or current["running"]):
                tstore.clear_config()
                st.session_state.pop("eg_diagnostics", None)
                st.rerun()


def dashboard():
    current = host.status()
    if (current["running"], current["editing"]) != (info["running"], info["editing"]):
        st.rerun()
    state, room = current["state"], current["room"]
    diag = st.session_state.get("eg_diagnostics")
    if diag is None or (current["running"] and diag.get("provider") != _saved_tunnel["provider"]):
        diag = run_diagnostics(current, network=False)
    _render_status_strip(current, diag)
    if current["editing"]:
        st.info("Finish setup in the Meeting settings window. This page will update when you close it.")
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
            if _saved_tunnel["provider"] == "local" and base == LOCAL_BASE:
                st.caption("Local invitations · this computer only")
            elif _saved_tunnel["provider"] == "cloudflare_quick":
                st.caption("Guest tunnel · Cloudflare Quick Tunnel (URL assigned automatically at start)")
            else:
                target_label = _saved_tunnel["domain"] or base
                st.caption(f"Guest tunnel · {tstore.PROVIDER_LABELS[_saved_tunnel['provider']].split(' (')[0]} · {target_label}")
            with st.form("meeting_options"):
                seats = st.selectbox("Student seats", [2, 3, 4], help="Maximum student identities for this meeting. Instructor and observer have separate connections.")
                minutes = st.number_input("Duration (minutes)", 1, 30, 15)
                interval = st.number_input("Observation interval (seconds)", 15, 300, 60)
                st.caption("10-second windows · Up to 120 completed observations. Each participant controls their own permission.")
                if st.form_submit_button("Start meeting", type="primary", width="stretch"):
                    host.start(seats, interval, minutes)
                    st.rerun()
    _render_connection_settings(current)
    st.divider()
    st.page_link("app_final.py", label="Review a local recording or explore the sample", icon=":material/space_dashboard:")
    st.page_link("pages/Observed_Sessions.py", label="Browse meeting history", icon=":material/history:")


if info["running"] or info["editing"]:
    st.fragment(run_every="2s")(dashboard)()
else:
    dashboard()
