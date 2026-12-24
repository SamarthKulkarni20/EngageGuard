"""Private Studio views of consent-scoped activity and the latest observation."""
import datetime as dt

import pandas as pd
import streamlit as st

from src.dashboard import archive

SIGNALS = ("sampled_blink_events", "eye_valid_samples", "eye_valid_seconds", "eye_coverage",
           "yaw_deg", "pitch_deg", "roll_deg", "mean_head_angle_change_deg", "head_motion_pairs",
           "behaviour_target_hz", "behaviour_effective_hz", "behaviour_samples", "behaviour_coverage",
           "behaviour_overload_drops", "behaviour_quality", "geometry_errors", "behaviour_latency_ms")


def _state(channel, active):
    if not channel:
        return "Unknown"
    state = channel["state"]
    if state not in ("disabled", "disconnected") and active:
        age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(channel["at"])
        if age.total_seconds() > 35:
            return "Disconnected"
    return state.replace("_", " ").capitalize()


def _number(value, fmt):
    return "—" if value is None else format(value, fmt)


def summary_rows(doc, rows, events, active):
    latest = {row["participant_instance"]: row for row in rows}
    people = {p.get("participant_instance", seat): p for seat, p in doc["participants"].items()}
    statuses = doc.get("guard_status", {})
    instances = set(latest) | set(people) | set(statuses)
    instances.update(e["participant_instance"] for e in events if e.get("participant_instance"))
    result = []
    for instance in sorted(instances):
        person = people.get(instance)
        row = latest.get(instance, {})
        current = statuses.get(instance, {})
        own = [e for e in events if e.get("participant_instance") == instance]
        keys = [e["value"] for e in own if e["kind"] == "keyboard_count"]
        sound = [e for e in own if e["kind"] == "sustained_sound"]
        key_state = _state(current.get("keyboard_count"), active)
        sound_state = _state(current.get("sustained_sound"), active)
        if not person and active:
            key_state = sound_state = "Disconnected"
        elif person and not person.get("permission") and active:
            key_state = sound_state = "Disabled"
        label = key_state if key_state == sound_state else f"Keys {key_state.lower()} · Mic {sound_state.lower()}"
        observed = row.get("observation_state") or row.get("status") or "waiting"
        if active and not person:
            observed = "disconnected"
        elif active and not person.get("permission"):
            observed = "permission off"
        elif active and not person.get("camera_ready"):
            observed = "waiting for camera"
        elif person and not row:
            observed = person.get("diagnostics", {}).get("observation_state", observed)
        flag = row.get("threshold_alert")
        result.append({
            "Participant": instance, "Observation": observed.replace("_", " ").capitalize(),
            "Frames": _number(row.get("camera_coverage"), ".0%"),
            "Faces": _number(row.get("face_detection_coverage"), ".0%"),
            "Score": _number(row.get("risk_score"), ".3f"),
            "Threshold review": "—" if flag is None else "Review" if flag else "No",
            "Blinks": row.get("sampled_blink_events"),
            "Head Δ°": _number(row.get("mean_head_angle_change_deg"), ".1f"),
            "Keys": sum(keys) if keys or key_state == "Active" else None,
            "Sound warnings": len(sound) if sound or sound_state == "Active" else None,
            "Guard": label, "Last sound UTC": sound[-1]["at"][11:19] if sound else "—",
            "Eye time (s)": _number(row.get("eye_valid_seconds"), ".1f"),
            "Observed Hz": _number(row.get("behaviour_effective_hz"), ".1f"),
            "Sampling": row.get("behaviour_quality", "—"),
        })
    return result


def timeline(doc, events, *, live=False):
    pending = archive.guard_pending(doc)
    if pending:
        new = sum(e["review_status"] == "Awaiting review" for e in events)
        st.caption(f"{new} awaiting acknowledgement · {len(pending)} open for review")
    shown = events[-8:] if live else events
    display = []
    for e in reversed(shown):
        sound = e["kind"] == "sustained_sound"
        display.append({
            "Time UTC": e["at"][11:19],
            "Participant": e.get("participant_instance") or e["participant"],
            "Activity": "Sound warning" if sound else "Keyboard activity",
            "Measurement": f"{e['value']} dBFS · threshold {e.get('threshold','—')}" if sound else f"{e['value']} events",
            "Review": e["review_status"], "Reason": e.get("reason", "—"),
        })
    if display:
        st.dataframe(pd.DataFrame(display), hide_index=True, width="stretch")
    if pending:
        labels = dict(pending)
        selected = st.selectbox("Activity to review", list(labels), format_func=labels.get,
                                key=("live" if live else "history")+doc["room"])
        a, b = st.columns(2)
        ack = a.button("Acknowledge", disabled=labels[selected].endswith("Acknowledged"))
        review = b.button("Mark activity reviewed")
        if ack or review:
            try:
                archive.review_guard(doc["room"], selected, acknowledge=ack)
            except (OSError, ValueError):
                st.warning("Review could not be saved. Refresh and check the report.")
            else:
                st.rerun()


def show(doc, rows, active):
    st.subheader("Behavioural observations" if not active else "Live behavioural observations")
    events = archive.guard_rows(doc)
    summary = summary_rows(doc, rows, events, active)
    if summary:
        # Keep current warnings in the first view. Full precision and timing are in History.
        table = pd.DataFrame(summary)
        table["Frames / faces"] = table["Frames"] + " / " + table["Faces"]
        table["Eyes"] = table["Eye time (s)"] + " s · " + table["Observed Hz"] + " Hz"
        table.loc[table["Eye time (s)"] == "—", "Eyes"] = "—"
        table = table[["Participant", "Observation", "Frames / faces", "Score", "Threshold review", "Blinks",
                       "Head Δ°", "Keys", "Sound warnings", "Guard", "Last sound UTC", "Eyes"]]
        st.dataframe(table, hide_index=True, width="stretch", column_config={
            "Threshold review": st.column_config.TextColumn("Review", help="Frozen model threshold"),
            "Blinks": st.column_config.NumberColumn(format="%d", help="Sampled bilateral sequences"),
            "Head Δ°": st.column_config.TextColumn(help="Mean relative rotation per valid adjacent pair"),
            "Keys": st.column_config.NumberColumn(format="%d", help="Delivered keyboard activity total"),
            "Sound warnings": st.column_config.NumberColumn("Sound", format="%d", help="Delivered warnings"),
            "Eyes": st.column_config.TextColumn(help="Valid eye time and effective behavioural rate"),
        })
    st.caption("Latest window per connection · Frames received out of 32 / usable faces among received frames · "
               "Keys and sound count delivered activity and warnings only. Blank means unavailable. Scores are uncalibrated review cues.")
    if any(row["Sampling"] == "reduced" for row in summary):
        st.caption("Reduced sampling in the latest window. Check observed Hz and valid eye time before interpreting a count.")
    if events:
        st.markdown("**Activity timeline** · Latest eight reports, newest first")
        latest = next((e for e in reversed(events) if e["kind"] == "sustained_sound" and
                       e["review_status"] == "Awaiting review"), None)
        if latest:
            who = latest.get("participant_instance") or latest["participant"]
            st.warning(f"Sound warning awaiting review · {who} · {latest['at'][11:19]} UTC · {latest['value']} dBFS")
        timeline(doc, events, live=True)
    else:
        st.caption("No Guard reports received. Monitoring is optional. A quiet timeline cannot establish what happened.")
