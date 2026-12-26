"""Private Studio views of consent-scoped activity and the latest observation."""
import datetime as dt

from html import escape
import engageguard_ready as ui
import pandas as pd
import streamlit as st

from src.dashboard import archive
from engageguard_ready import analytics

PIPELINE = ("inspected_frames", "received_samples", "invalid_frames", "oversized_rejected", "failed_reads",
            "longest_arrival_gap_sec", "single_face_samples", "no_face_samples", "multiple_face_samples",
            "geometry_samples", "unprocessed_samples", "rotated_frames", "resized_frames")
SIGNALS = ("sampled_blink_events", "aperture_confirmed_events", "eye_valid_samples", "eye_valid_seconds", "eye_coverage",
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


def guard_totals(events):
    """Combine delivered events for one connection. Only a paired return closes an absence."""
    page = [e for e in events if e.get("kind") == "page_visibility"]
    keys = [e for e in events if e.get("kind") == "keyboard_count"]
    sounds = [e for e in events if e.get("kind") == "sustained_sound"]
    split = bool(keys) and all("edit_count" in e and "keydown_count" in e for e in keys)
    pending, complete = set(), []
    transitions = warnings = incomplete = 0
    for e in page:
        action, span = e.get("action"), e.get("absence_id")
        if action == "sustained_absence":
            warnings += 1
        elif action == "hidden":
            transitions += 1
            pending.add(span)
        elif action == "returned":
            transitions += 1
            elapsed = e.get("duration_ms")
            if span and span in pending and type(elapsed) is int and elapsed >= 0:
                complete.append(elapsed)
            else:
                incomplete += 1
            pending.discard(span)
    return dict(keyboard_actions=sum(e["value"] for e in keys) if keys else None,
                pad_edits=sum(e["edit_count"] for e in keys) if split else None,
                control_keydowns=sum(e["keydown_count"] for e in keys) if split else None,
                sound_warnings=len(sounds) if sounds else None,
                visibility_transitions=transitions if page else None,
                observed_away_seconds=sum(complete)/1000 if complete else None,
                longest_absence_seconds=max(complete)/1000 if complete else None,
                incomplete_absences=incomplete+len(pending) if page else None,
                absence_warnings=warnings if page else None)


def guard_groups(events):
    groups = {}
    for event in events:
        who = event.get("participant_instance") or event.get("participant")
        if who:
            groups.setdefault(who, []).append(event)
    return {who: guard_totals(group) for who, group in groups.items()}


def activity_line(totals):
    parts = []
    if totals["pad_edits"] is not None:
        parts.append(f"Pad edits {totals['pad_edits']} · Keydowns {totals['control_keydowns']}")
    elif totals["keyboard_actions"] is not None:
        parts.append(f"Keyboard actions {totals['keyboard_actions']}")
    if totals["sound_warnings"]:
        parts.append(f"Sound warnings {totals['sound_warnings']}")
    if totals["visibility_transitions"] is not None:
        parts.append(f"Page changes {totals['visibility_transitions']}")
        if totals["observed_away_seconds"] is not None:
            parts.append(f"Away {totals['observed_away_seconds']:.1f}s · Longest {totals['longest_absence_seconds']:.1f}s")
        if totals["incomplete_absences"]:
            parts.append(f"Open or incomplete {totals['incomplete_absences']}")
        if totals["absence_warnings"]:
            parts.append(f"Absence warnings {totals['absence_warnings']}")
    return " · ".join(parts)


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
        page_state = _state(current.get("page_visibility"), active)
        if page_state == "Active" and current["page_visibility"].get("page_state") == "hidden":
            page_state = "Hidden"
        if not person and active:
            key_state = sound_state = page_state = "Disconnected"
        elif person and not person.get("permission") and active:
            key_state = sound_state = page_state = "Disabled"
        label = key_state if key_state == sound_state == page_state else (
            f"Keyboard {key_state.lower()} · Mic {sound_state.lower()} · Page {page_state.lower()}")
        observed = row.get("observation_state") or row.get("status") or "waiting"
        if not active and not row:
            observed = "permission off" if person and person.get("permission") is False else "no completed window"
        elif active and not person:
            observed = "disconnected"
        elif active and not person.get("permission"):
            observed = "permission off"
        elif active and not person.get("camera_ready"):
            observed = "waiting for camera"
        elif active and person and person.get('diagnostics', {}).get('observation_state') in ('capturing','processing','queued','processing_failure','waiting_for_camera','camera_unavailable'):
            observed = person['diagnostics']['observation_state']
        elif person and not row:
            observed = person.get("diagnostics", {}).get("observation_state", observed)
        flag = None if analytics.score(row) is None else analytics.category(row) == 1
        result.append({
            "Participant": instance, "Observation": observed.replace("_", " ").capitalize(),
            "Frames": _number(row.get("camera_coverage"), ".0%"),
            "Faces": _number(row.get("face_detection_coverage"), ".0%"),
            "Score": _number(analytics.score(row), ".3f"),
            "Threshold review": "—" if flag is None else "Review" if flag else "No",
            "Blinks": row.get("sampled_blink_events"),
            "Head Δ°": _number(row.get("mean_head_angle_change_deg"), ".1f"),
            "Keyboard actions": sum(keys) if keys or key_state == "Active" else None,
            "Sound warnings": len(sound) if sound or sound_state == "Active" else None,
            "Activity": activity_line(guard_totals(own)),
            "Permission": ("Unknown" if not person or person.get("permission") is None else
                           "Allowed" if person["permission"] else "Off"),
            "Guard": label, "Last sound UTC": sound[-1]["at"][11:19] if sound else "—",
            "Eye time (s)": _number(row.get("eye_valid_seconds"), ".1f"),
            "Observed Hz": _number(row.get("behaviour_effective_hz"), ".1f"),
            "Sampling": row.get("behaviour_quality", "—"),
        })
    return result


def table(headers, cells):
    # Cell contents are built from escaped strings or trusted, controlled markup.
    head = ''.join('<th scope="col">'+escape(h)+'</th>' for h in headers)
    body = ''.join('<tr>'+''.join(f'<td>{v}</td>' for v in row)+'</tr>' for row in cells)
    st.html(f'<div class="eg-table-wrap"><table class="eg-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')


def _save_review(room, event_key, acknowledge):
    # Persist the event selected when this button was rendered, before the
    # next fragment refresh can reorder the open reports.
    try:
        archive.review_guard(room, event_key, acknowledge=acknowledge)
    except (OSError, ValueError):
        st.session_state["guard_review_error"] = room


def timeline(doc, events, *, live=False):
    if st.session_state.pop("guard_review_error", None) == doc["room"]:
        st.warning("Review could not be saved. Refresh and check the report.")
    if not events:
        st.caption("No Guard reports received. Observation requires student permission.")
        return
    pending = archive.guard_pending(doc)
    shown = events[-8:] if live else events
    if live:
        warning = next((e for e in reversed(events) if e["kind"] == "sustained_sound" and
                        e["review_status"] == "Awaiting review"), None)
        if warning:
            count = sum(e["kind"]=="sustained_sound" and e["review_status"]=="Awaiting review" for e in events)
            st.warning(f"Sound warnings awaiting acknowledgement · {count}")
        absences = sum(e.get("action")=="sustained_absence" and e["review_status"]=="Awaiting review"
                       for e in events)
        if absences:
            st.warning(f"Page absence warnings awaiting acknowledgement · {absences}")
    if any(e.get("kind")=="page_visibility" for e in events):
        st.caption("Page visibility is context only. It cannot establish cheating or disengagement. Away times include completed intervals only.")
    if len(events)>8 and live:
        st.caption("Latest eight reports. See session history for earlier activity.")
    cells = []
    for event in reversed(shown):
        sound = event['kind']=='sustained_sound'
        value = escape(str(event.get('value', '—')))
        label = 'Sustained sound' if sound else 'Keyboard activity'
        measurement = (f"{value} dBFS · limit {escape(str(event.get('threshold','—')))}"
                       if sound else f"{value} actions")
        if not sound and 'edit_count' in event and 'keydown_count' in event:
            measurement = (f"Pad edits {escape(str(event['edit_count']))} · "
                           f"Keydowns {escape(str(event['keydown_count']))}")
        if event.get('kind')=='page_visibility':
            action = event.get('action')
            label = {'hidden':'Page hidden', 'returned':'Page visible again',
                     'sustained_absence':'Absence warning'}.get(action,'Page visibility')
            ms = event.get('duration_ms')
            measurement = f"{ms/1000:.1f}s away" if type(ms) is int else (
                "Duration unavailable" if action=='returned' else "Hidden")
            if action=='sustained_absence':
                measurement += f" · limit {escape(str(event.get('threshold','—')))}s"
            stamp = event.get('observed_ms')
            if type(stamp) is int and 0 < stamp < 10**13:
                measurement += " · device " + dt.datetime.fromtimestamp(stamp/1000,dt.timezone.utc).strftime("%H:%M:%S UTC")
        who = event.get('participant_instance') or event.get('participant','—')
        status = event['review_status']
        cells.append([escape(str(who)), label,
                      measurement, escape(event['at'][11:19]), ui.badge(status,'warn' if status=='Awaiting review' else '')])
    table(['Participant','Activity','Reported','Received UTC','Status'],cells)
    if pending:
        labels = dict(pending)
        selected = st.selectbox(f"Activity to review · {len(pending)} open", list(labels), format_func=labels.get,
                                key=("live" if live else "history")+doc["room"])
        a, b = st.columns(2)
        a.button("Acknowledge", disabled=labels[selected].endswith("Acknowledged"),
                 help="Confirm you saw this report. It stays open for review.",
                 on_click=_save_review, args=(doc["room"], selected, True))
        b.button("Mark activity reviewed", icon=":material/done:",
                 on_click=_save_review, args=(doc["room"], selected, False))
    with st.expander('About these reports'):
        st.caption("One permission enables available measurements. Pad edits can include a whole suggestion or composition. Keydowns cover meeting controls and cannot identify hardware. Older totals have no breakdown. A sound warning means five seconds at or above the selected level. Neither establishes intent.")
        st.dataframe([{'Time UTC': e['at'][:19], 'Participant':e.get('participant_instance') or e.get('participant'),
                       'Reason':e.get('reason', '—')} for e in reversed(shown)], hide_index=True, width='stretch')


STATES = {
    'Permission off':'No permission', 'Permission missing':'No permission', 'Capturing':'Collecting',
    'Queued':'Processing', 'Processing failure':'Processing error','Complete observation':'Available',
    'Scored':'Available', 'Camera unavailable':'Camera unavailable', 'Waiting':'Waiting for camera',
}


def reason(row):
    """Explain the actual bottleneck independently of the visual and Guard channels."""
    if not row or analytics.score(row) is not None:
        return ''
    state = row.get('observation_state')
    if state == 'processing_failure':
        return 'Processing error'
    if state == 'camera_unavailable':
        return 'Camera unavailable'
    if row.get('oversized_rejected') and not row.get('received_samples'):
        return 'Frame size too large'
    if len(row.get('missing_decode_slots') or []) > 8:
        return 'Video decoding gaps'
    received = row.get('received_samples')
    if received is not None and received < 24:
        if row.get('invalid_frames') or row.get('oversized_rejected'):
            return 'Invalid camera frames'
        if row.get('inspected_frames') == 0:
            return 'No camera frames'
        return f'{received}/32 slots filled' if received else 'No usable frames'
    if row.get('unprocessed_samples') or (row.get('single_face_samples') or 0) >= 24:
        return 'Geometry incomplete'
    if (row.get('multiple_face_samples') or 0) > 0:
        return 'Multiple faces'
    if (row.get('no_face_samples') or 0) > 0:
        return f"Face missed in {int(row['no_face_samples'])} frames" if row.get('valid_samples') else 'No face detected'
    if row.get('geometry_errors'):
        return 'Detection errors'
    return 'Too few usable samples' if (row.get('valid_samples') or 0) < 24 else 'Score unavailable'


def coverage_cell(row):
    valid = row.get('valid_samples')
    if valid is None:
        return '—'
    count = max(0, min(32, int(valid)))
    style = 'good' if count >= 24 else 'short'
    return (f'<div class="eg-coverage {style}"><b>{count}/32</b>'
            f'<span aria-hidden="true"><i style="width:{100*count/32:.3f}%"></i></span></div>')


def guidance(row):
    if not row or analytics.score(row) is not None:
        return ''
    issue = reason(row)
    if issue in ('Processing error','Geometry incomplete','Detection errors'):
        return 'Check the local analysis service and the diagnostics tab.'
    if issue == 'Camera unavailable':
        return 'The student can turn on their camera if they choose to share video.'
    if issue in ('Frame size too large','Invalid camera frames'):
        return 'Try a lower camera resolution and check that the video plays normally.'
    if issue == 'Video decoding gaps':
        return 'Check that the original recording plays through this section.'
    if row.get('received_samples') is not None and row['received_samples'] < 24:
        if 'failed_reads' in row:
            return 'Check the webcam connection and close other apps using the camera.'
        return 'Keep the meeting tab visible and check the connection. If the video freezes, restart the camera.'
    if row.get('multiple_face_samples'):
        return 'Keep only one face in the frame.'
    if row.get('source_resolution') in ('320x180','180x320'):
        return 'Video resolution is low. Move closer and check the connection.'
    return 'Centre one face, check focus and move bright lights away from reflections on glasses.'


def quality_hint(rows):
    missing = [row for row in rows if analytics.score(row) is None]
    if not missing:
        return
    hints = [guidance(row) for row in missing]
    dominant = max(dict.fromkeys(hints), key=hints.count)
    sample = missing[hints.index(dominant)]
    ui.notice(reason(sample), dominant)


def session_time(doc):
    try:
        end = doc.get("updated_at") if doc.get("active") else doc.get("lifecycle", {}).get("updated_at") or doc["updated_at"]
        seconds = int((dt.datetime.fromisoformat(end)-dt.datetime.fromisoformat(doc["started_at"])).total_seconds())
        return f"{seconds//60}:{seconds%60:02d}" if seconds >= 0 else "—"
    except (KeyError, TypeError, ValueError):
        return "—"


def overview_note(doc, all_rows, events):
    cancelled = max(sum(analytics.cancelled(r) for r in all_rows),
                    sum(str(e.get("event","")).startswith(("window_cancelled_", "window_canceled_"))
                        for e in doc.get("events", [])))
    count = len(analytics.completed(all_rows))
    notes = [f"{count} completed window" + ("" if count == 1 else "s"),
             f"{len(events)} Guard report" + ("" if len(events) == 1 else "s")]
    if cancelled:
        notes.append(f"{cancelled} cancelled separately")
    return " · ".join(notes)


def stats_cells(stats):
    if not stats or not stats["total"]:
        return ["—", "—", "—"]
    movement = _number(stats["movement"], ".1f")
    return [f'{stats["assessed"]}/{stats["total"]} <small>{stats["coverage"]:.0%} scored</small>',
            f'{stats["elevated"]} elevated<small>{stats["queued"]} queued</small>',
            movement + ('°' if movement != "—" else '')]


def participant_table(rows, events=None):
    people = analytics.participant_stats(rows, events or [])
    if not people:
        return
    headers = ["Participant", "Assessed", "Review", "Head Δ"]
    if events is not None:
        headers.append("Guard reports")
    cells = []
    for who, stats in people.items():
        row = [escape(who), *stats_cells(stats)]
        if events is not None:
            row.append(f'{stats["reports"]} <small>{stats["pending"]} open</small>')
        cells.append(row)
    table(headers, cells)
    st.caption("Head Δ averages available window movements. The ranked queue is separate from the threshold.")


def observations(rows):
    if not rows:
        st.caption("No completed observations.")
        return
    cells=[]
    for v in rows:
        score = analytics.score(v)
        flag = None if score is None else analytics.category(v) == 1
        cue = "—" if flag is None else "Review" if flag else "No"
        explanation = f'<small>{escape(reason(v))}</small>' if score is None else ''
        cells.append([escape(str(v.get('participant_instance') or v.get('student_id','—'))),
                      _number(v.get('window_start_sec'),'.1f'), coverage_cell(v),
                      _number(score,'.3f') + explanation, cue,
                      _number(v.get('mean_head_angle_change_deg'),'.1f')])
    table(['Participant','Start (s)','Usable','Score','Threshold','Movement (°)'],cells)
    st.caption("Scores need 24/32 usable samples. A dash means unavailable. Movement is the mean angle per valid pair.")
    with st.expander("Measurement details"):
        st.caption("Inspected counts incoming frames. Selected counts filled model slots. Older records may lack stage counts.")
        fields = ('participant_instance','window_start_sec',*PIPELINE,'valid_samples','reason','observation_state',
                  'camera_coverage','face_detection_coverage','source_resolution','review_rank','processing_seconds',
                  'behaviour_effective_hz','geometry_errors','head_motion_pairs')
        st.dataframe([{("Selected slots" if k=="received_samples" else k.replace('_',' ').capitalize()): row.get(k) for k in fields if k in row}
                      for row in rows],hide_index=True,width='stretch')


def show(doc, rows, active):
    events = archive.guard_rows(doc)
    actual = analytics.completed(rows)
    summary = summary_rows(doc, actual, events, active)
    people = doc['participants']
    scored = sum(analytics.score(r) is not None for r in actual)
    stats = analytics.participant_stats(actual, events)
    ui.metrics([("Present" if active else "Last present", len(people)),
                ("Duration", session_time(doc)), ("Scored",f"{scored} / {len(actual)}"),
                ("Open Guard reports",sum(e['review_status']!='Reviewed' for e in events))])
    context = overview_note(doc, rows, events)
    if active:
        granted = sum(bool(p.get("permission")) for p in people.values())
        ready = sum(bool(p.get("permission") and p.get("camera_ready")) for p in people.values())
        context += f" · Cameras ready {ready}/{granted} permitted"
    analytics.charts(actual, interval=doc.get('interval_seconds'), key="charts-live-"+doc['room'],
                     participants=[item["Participant"] for item in summary], context=context)
    st.subheader("Participants")
    if summary:
        cells=[]
        latest = {row["participant_instance"]: row for row in actual}
        diagnostics = {p.get("participant_instance", seat): p.get('diagnostics', {}) for seat,p in people.items()}
        hints = {}
        for item in summary:
            who = item['Participant']
            row = latest.get(who, {})
            label = STATES.get(item["Observation"], item["Observation"])
            if label in ('Partial observation','Insufficient facial detections',
                         'Insufficient received frames','Insufficient observation'):
                label = reason(row) or 'Available'
            tone = 'good' if label == 'Available' else 'warn' if label in (reason(row), 'Processing error') else ''
            state = ui.badge(label, tone)
            if label == 'Collecting':
                progress = int(diagnostics.get(who, {}).get('progress_slots') or 0)
                state += f'<small>{progress}/32 frames</small>'
            elif label == 'Waiting for camera':
                state += '<small>Camera off or connecting</small>'
            elif label not in ('No permission', 'Disconnected', 'Processing'):
                hint = guidance(row)
                if hint:
                    hints.setdefault(hint, []).append(str(who))
            activity = escape(item['Guard'])
            if item["Activity"]:
                activity += '<small>'+escape(item["Activity"])+'</small>'
            score = item['Score']
            if item['Threshold review']=='Review':
                score += ' ' + ui.badge('Review','warn')
            if row:
                state += coverage_cell(row)
            cells.append([escape(str(who)), state, score, *stats_cells(stats.get(who)), activity])
        table(["Participant","Observation","Last score","Assessed","Review","Head Δ","Guard"],cells)
        for hint, ids in hints.items():
            ui.notice(', '.join(ids), hint)
        st.caption("24/32 usable samples needed. Head Δ averages available window movements. Review and Guard totals cover the session. Never use scores for grading or discipline.")
        with st.expander("Participant details", icon=":material/person:"):
            who=st.selectbox("Participant", [v['Participant'] for v in summary])
            own=[v for v in actual if v['participant_instance']==who]
            group=[v for v in summary if v['Participant']==who]
            st.dataframe(pd.DataFrame(group)[['Participant','Permission','Keyboard actions','Sound warnings','Last sound UTC','Frames','Faces','Observed Hz']],
                         hide_index=True,width='stretch')
            camera=next((p for seat,p in people.items() if p.get('participant_instance',seat)==who),{})
            camera_state = 'Unknown' if not active or not camera else 'Ready' if camera.get('camera_ready') else 'Unavailable' if camera.get('permission') else 'Not observed'
            st.caption(f"Camera · {camera_state}. Keyboard actions combine delivered pad edits and meeting keydowns. Frame and face coverage refer to the latest observation.")
            if group[0]['Sampling']=='reduced':
                st.caption("Fewer movement samples were available in the latest window.")
            observations(own)
    else:
        st.caption("No participants in this room yet.")
    st.subheader("Guard activity")
    timeline(doc, events, live=True)
