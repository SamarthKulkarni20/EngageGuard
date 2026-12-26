import json
import re
import engageguard_ready as ui
import pandas as pd
import streamlit as st
from src.dashboard import archive
from engageguard_ready import analytics, monitoring
from src.dashboard.live_records import summarize_room
from src.models.dense_runtime import CHECKPOINT_SHA


def show():
    source, choice=st.columns([1,2])
    selection=source.selectbox("Session source",["All sources","Live meeting","Video replay","Webcam"])
    sessions=[]
    for key in archive.entries():
        try:
            kind,status,doc=archive.load(key)
            if selection=="All sources" or selection==kind:
                sessions.append((doc.get("started_at") or "",key,kind,status,doc))
        except (KeyError,TypeError,ValueError,OSError):
            st.warning("A saved session could not be read. Its original file has been preserved.")
    if not sessions:
        ui.notice("No sessions here yet", "Completed meetings, video and webcam analyses appear here. Try another source or start a session.")
        return
    sessions.sort(key=lambda item:item[:2],reverse=True)
    def name(i):
        stamp,key,kind,status,doc=sessions[i]
        ident=''
        if kind!='Live meeting' and doc.get('records'):
            ident=' · '+str(doc['records'][0].get('session_id',''))
        return f"{ui.stamp(stamp)} · {kind}{ident} · {status.replace('_',' ').capitalize()}"
    index=choice.selectbox("Saved session", range(len(sessions)), format_func=name)
    date,key,kind,status,doc=sessions[index]
    rows=doc.get("records",[])
    if kind=="Live meeting" and doc.get("checkpoint_sha256")==CHECKPOINT_SHA:
        try:
            rows,queue,refs=summarize_room(doc,archive.approved(key))
        except (ValueError,KeyError,TypeError,OSError):
            st.warning("This snapshot has incomplete review data. The original records are available below.")
            queue={}

    else:
        queue=doc.get("queue",{})
    if doc.get("guard_events"):
        doc["guard_events"] = archive.guard_rows(doc)
    # A rejoin creates a new observation stream but occupies the same student seat.
    people = {r['student_id'] for r in rows if r.get('student_id')}
    if kind == 'Live meeting':
        people.update(doc.get('participants', {}))
        for entry in rows + doc.get('guard_events', []) + doc.get('events', []):
            seat = entry.get('participant') or entry.get('participant_instance') or ''
            match = re.fullmatch(r'(P[0-9]+)(?:-[0-9]+)?', str(seat))
            if match:
                people.add(match.group(1))
    actual = analytics.completed(rows)
    scored = sum(analytics.score(r) is not None for r in actual)
    duration = monitoring.session_time(doc)
    if kind != 'Live meeting':
        seconds = max((r["window_end_sec"] for r in actual if analytics.finite(r.get("window_end_sec"))),default=None)
        duration = f"{int(seconds)//60}:{int(seconds)%60:02d}" if seconds is not None else "—"
    events = doc.get("guard_events", [])
    ui.metrics([("Duration" if kind=='Live meeting' else "Last window end",duration),
                ("Participants seen",len(people) or "—"), ("Scored",f"{scored} / {len(actual)}"),
                ("Open reports",sum(e['review_status']!='Reviewed' for e in events) if kind=='Live meeting' else "—")])
    if kind == "Live meeting":
        st.caption(monitoring.overview_note(doc, rows, events))
    exports = st.container(horizontal=True)
    overview, activity, details = st.tabs(["Observations","Guard activity","Session details"])
    with overview:
        if actual:
            selected = analytics.charts(actual, interval=doc.get('interval_seconds'), key="charts-history-"+key)
            monitoring.quality_hint(selected)
            monitoring.participant_table(actual, events if kind == 'Live meeting' else None)
            monitoring.observations(selected)
            if queue.get('selected'):
                st.caption(f"{len(queue['selected'])} selected for priority review. See measurement details for rank.")
        else:
            st.caption("No observations saved for this session.")
    with activity:
        if doc.get("guard_events"):
            st.subheader("Student-reported Guard activity")
            summaries = doc["guard_summary"] = monitoring.guard_groups(events)
            for who, totals in summaries.items():
                st.caption(f"{who} · {monitoring.activity_line(totals)}")
            monitoring.timeline(doc, events)
            # Keep one CSV row per real event. Prefix repeated connection totals
            # so a warning is never mistaken for a second completed absence.
            export_rows = []
            for event in events:
                who = event.get("participant_instance") or event.get("participant")
                totals = {"connection_"+k:v for k,v in summaries.get(who, {}).items()}
                export_rows.append(dict(event, **totals))
            exports.download_button("Guard CSV",pd.DataFrame(export_rows).to_csv(index=False),
                                    key+"-guard.csv","text/csv",key="history_guard_csv")
        else:
            st.caption("No Guard reports recorded.")
        if doc.get("guard_status"):
            with st.expander("Last reported Guard status"):
                st.dataframe([{"Participant": who, "Channel": kind.replace('_',' '), "State": info["state"].replace("_", " "),
                               "Updated UTC": info["at"][:19], "Last active UTC": info.get("last_active_at", "")[:19]}
                              for who, channels in doc["guard_status"].items() for kind, info in channels.items()],
                             hide_index=True,width="stretch")
    if rows:
        df=pd.DataFrame(rows)
        cols=[c for c in ("clip_id","participant_instance","student_id","window_start_sec","window_end_sec","status","observation_state","reason",*monitoring.PIPELINE,"valid_samples","camera_coverage","face_detection_coverage","source_resolution","risk_score","review_rank","deviation_status","processing_seconds","threshold_alert",*monitoring.SIGNALS) if c in df]
        exports.download_button("Observation CSV",df[cols].to_csv(index=False),key+".csv","text/csv",key="history_csv")
    exports.download_button("Export session JSON",json.dumps(dict(doc,records=rows,queue=queue),allow_nan=False,indent=2),key+".json","application/json",key="history_json")
    with details:
        st.caption(f"Session ID · {key}")
        if kind=="Live meeting" and doc.get("checkpoint_sha256")==CHECKPOINT_SHA:
            st.page_link("pages/Live_Meeting.py",label="See review queue and references",query_params={"room":key})
        if rows:
            with st.expander("Observation diagnostics"):
                st.dataframe(df[[c for c in cols if c not in monitoring.SIGNALS]],hide_index=True,width='stretch')
    with st.expander("Delete saved session"):
        confirm=st.checkbox("Permanently delete these saved records",key="delete_"+key)
        if st.button("Delete from history",disabled=not confirm):
            try: archive.delete(key)
            except (ValueError,OSError) as exc: st.error(str(exc))
            else:
                if kind != "Live meeting" and rows:
                    student,session=rows[0]["student_id"],rows[0]["session_id"]
                    def matches(batch):
                        first=batch["records"][0]
                        return (first["student_id"],first["session_id"])==(student,session)
                    st.session_state["ui_batches"]=[b for b in st.session_state.get("ui_batches",[]) if not matches(b)]
                    if st.session_state.get("final_result") and matches(st.session_state.final_result):
                        del st.session_state["final_result"]
                    st.session_state.get("used_sessions",set()).discard((student,session))
                    history=st.session_state.get("approved_history",{})
                    if student in history: history[student]=[r for r in history[student] if r.get("session_id")!=session]
                else:
                    approved=st.session_state.get("live_approved",{})
                    for ref in list(approved):
                        if ref[0]==key: del approved[ref]
                st.rerun()
