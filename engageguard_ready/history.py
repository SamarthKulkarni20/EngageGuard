import json
import pandas as pd
import streamlit as st
from src.dashboard import archive
from engageguard_ready import monitoring
from src.dashboard.live_records import summarize_room
from src.models.dense_runtime import CHECKPOINT_SHA


def show():
    st.subheader("Saved sessions")
    selection=st.selectbox("Session source",["All sources","Live meeting","Video replay","Webcam"])
    sessions=[]
    for key in archive.entries():
        try:
            kind,status,doc=archive.load(key)
            if selection=="All sources" or selection==kind:
                sessions.append((doc.get("started_at") or "",key,kind,status,doc))
        except (KeyError,TypeError,ValueError,OSError):
            st.warning(f"Could not read {key}. Its stored file has been preserved.")
    if not sessions:
        st.caption("No saved sessions match this selection.")
        return
    sessions.sort(key=lambda item:item[:2],reverse=True)
    index=st.selectbox("Saved session",range(len(sessions)),format_func=lambda i:
        f"{sessions[i][0][:19].replace('T',' ')} UTC · {sessions[i][2]} · {sessions[i][1]}")
    date,key,kind,status,doc=sessions[index]
    rows=doc.get("records",[])
    scored=sum(r.get("risk_score") is not None for r in rows)
    st.write(f"{status} · {len(rows)} completed windows · {scored} scored")
    if kind=="Live meeting" and doc.get("checkpoint_sha256")==CHECKPOINT_SHA:
        try:
            rows,queue,refs=summarize_room(doc,archive.approved(key))
        except (ValueError,KeyError,TypeError,OSError):
            st.warning("This snapshot has incomplete review data. The original records are available below.")
            queue={}
        st.page_link("pages/Live_Meeting.py",label="Inspect live analytics and references",query_params={"room":key})
    else:
        queue=doc.get("queue",{})
    if not scored:
        reasons={r.get("reason") or r.get("status") for r in rows}
        events=[e.get("event","") for e in doc.get("events",[])]
        if any("permission_denied" in e for e in events):
            reasons.add("Observation permission was off during the session")
        if "permission_granted_camera_unavailable" in events:
            reasons.add("The camera was unavailable while observation was permitted")
        if "permission_withdrawn" in events: reasons.add("Participant withdrew permission")
        if any(e.startswith("window_error_") for e in events): reasons.add("Analyzer reported a window error")
        if any("cancelled" in e for e in events): reasons.add("Observation window cancelled")
        if not rows: reasons.add("No completed observation windows recorded")
        st.caption(" · ".join(sorted(str(v).replace("_"," ") for v in reasons if v)))
    if doc.get("guard_events"):
        st.subheader("Student-reported Guard activity")
        doc["guard_events"] = archive.guard_rows(doc)
        monitoring.timeline(doc, doc["guard_events"])
        st.download_button("Export Guard reports CSV",pd.DataFrame(doc["guard_events"]).to_csv(index=False),
                           key+"-guard.csv","text/csv",key="history_guard_csv")
    if doc.get("guard_status"):
        with st.expander("Last reported Guard status"):
            st.dataframe([{"Participant": who, "Channel": kind, "State": info["state"].replace("_", " "),
                           "Updated UTC": info["at"][:19], "Last active UTC": info.get("last_active_at", "")[:19]}
                          for who, channels in doc["guard_status"].items() for kind, info in channels.items()],
                         hide_index=True,width="stretch")
    if rows:
        df=pd.DataFrame(rows)
        cols=[c for c in ("clip_id","status","observation_state","reason","received_samples","valid_samples","camera_coverage","face_detection_coverage","source_resolution","risk_score","review_rank","deviation_status","processing_seconds","threshold_alert",*monitoring.SIGNALS) if c in df]
        st.dataframe(df[cols],hide_index=True,width="stretch")
        st.download_button("Export session CSV",df[cols].to_csv(index=False),key+".csv","text/csv",key="history_csv")
    st.download_button("Export session JSON",json.dumps(dict(doc,records=rows,queue=queue),allow_nan=False,indent=2),key+".json","application/json",key="history_json")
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
