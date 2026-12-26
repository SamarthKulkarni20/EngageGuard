"""EngageGuard Studio live room monitoring page; derived records only."""
import datetime as dt
import json
import pandas as pd
import streamlit as st
from src.dashboard import archive
from src.dashboard.live_records import summarize_room
from src.models.dense_runtime import CHECKPOINT_SHA

st.set_page_config(page_title='EngageGuard | Live Meeting',layout='wide')
import engageguard_ready as ui
from engageguard_ready import analytics, monitoring
ui.apply()
from EngageGuard_Host.access import require_instructor
require_instructor()
with st.sidebar:
    ui.navigation()
ui.title('Live analytics')
root=archive.ROOT/'live_meetings'
if 'live_approved' not in st.session_state:
    st.session_state.live_approved={}
files=sorted(root.glob('eg-meet-*.json'),key=lambda x:x.stat().st_mtime,reverse=True)
if not files:
    ui.notice('No meetings yet', 'Start a meeting to see permissions, observations and Guard activity.')
    st.page_link('pages/Meetings.py', label='Host a meeting', icon=':material/video_call:')
    st.button('Refresh', icon=':material/refresh:')
    st.stop()


def session_name(path):
    try:
        return ui.session_label(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError):
        return 'Unavailable'


requested=st.query_params.get('room','')
index=next((i for i,p in enumerate(files) if p.stem==requested),0)
if requested and files[index].stem!=requested:
    st.warning("Requested meeting unavailable. Showing the newest meeting.")
with st.sidebar:
    st.markdown('**Meeting**')
    file=st.selectbox('Start time · local',files,index=index,format_func=session_name)
    auto=st.toggle('Auto-refresh',value=True,help="Refresh every three seconds.")
    st.button('Refresh now',icon=':material/refresh:',width='stretch')


def show():
    try:
        doc=json.loads(file.read_text(encoding='utf-8'))
        if doc['checkpoint_sha256']!=CHECKPOINT_SHA or doc['room']!=file.stem:raise ValueError('Snapshot identity mismatch')
        age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(doc['updated_at'])).total_seconds()
        room_approved=archive.approved(doc["room"])
        st.session_state.live_approved={k:v for k,v in st.session_state.live_approved.items() if k[0]!=doc["room"]}
        st.session_state.live_approved.update(room_approved)
        rows,q,refs=summarize_room(doc,room_approved)
    except (OSError,ValueError,KeyError,TypeError):st.warning('Snapshot unavailable or being updated. Refresh shortly.');return
    active=doc['active'] and 0<=age<8
    if not active:
        st.warning('Updates interrupted. Permissions may have changed.' if doc['active'] else
                   'Saved meeting · Participant states reflect the last update.')
    st.html('<div class="eg-sub">' + (ui.badge("Live","good") if active else "") +
            ' &nbsp; Updated ' + ui.stamp(doc['updated_at']) + ' · Local time</div>')
    monitoring.show(doc,rows,active)
    review,history,events=st.tabs(['Review queue','All observations','Diagnostics'])
    with review:
        lookup={r['clip_id']:r for r in rows}
        st.subheader('Session review priorities')
        if q['selected']:
            st.dataframe(pd.DataFrame([{'Rank':v['rank'],'Participant':lookup[v['clip_id']]['participant_instance'],'Start (s)':lookup[v['clip_id']]['window_start_sec'],'Model score':v['risk_score'],'Valid samples':lookup[v['clip_id']]['valid_samples']} for v in q['selected']]),hide_index=True,width='stretch')
        else:st.caption('The queue uses floor(20% × completed windows). At least five windows are needed for one slot.')
    with history:
        if rows:
            monitoring.observations(analytics.completed(rows))
            df=pd.DataFrame(rows)
            export_cols=[c for c in ('participant_instance','session_id','window_start_sec','window_end_sec',
                         'valid_samples','risk_score','threshold_alert','review_rank','status','deviation_status',
                         'observation_state','camera_coverage','face_detection_coverage','source_resolution',
                         'processed_resolution','reason',*monitoring.PIPELINE,*monitoring.SIGNALS) if c in df]
            st.download_button('Export derived observation CSV',df[export_cols].to_csv(index=False),'live_observations.csv','text/csv')
        else:st.caption('Awaiting observations.')
    with events:
        st.caption(f"Room {doc['room']} · {doc.get('interval_seconds', '—')} seconds between observations")
        details=[dict(Participant=k,Permission='Granted' if p.get('permission') else 'Off',
                      Camera='Ready' if p.get('camera_ready') else 'Unavailable',
                      **(p.get('diagnostics') or {})) for k,p in doc['participants'].items()]
        if details:
            st.dataframe(pd.DataFrame(details),hide_index=True,width='stretch')
        if rows:
            with st.expander("Observation diagnostics"):
                st.dataframe(pd.DataFrame(rows).drop(columns=['behavior','deviation_features',*monitoring.SIGNALS],errors='ignore'),hide_index=True,width='stretch')
        st.subheader("Connection log")
        if doc['events']:
            st.dataframe(pd.DataFrame(doc['events'][-60:]),hide_index=True,width='stretch')
        else:
            st.caption('No connection events recorded.')
        st.caption('Cancellation events are recorded separately from completed observation windows.')
    with st.expander('Advanced analysis (experimental): Personal references',expanded=False):
        st.caption('Experimental and limited in practical value: exploratory student-relative evaluation (Phase 31) did not beat absolute features (mean AP 0.1248 vs 0.1525) and failed all six advancement gates. Context-sensitive facial descriptors (jawOpen, browInnerUp) cannot establish attention or intent. Each connection instance requires its own manually approved fixed reference (minimum 10 scored windows, up to 30; no reuse across rooms or reconnects; no automatic baseline updates).')
        if not refs:
            st.caption('No participant observations yet.')
        for instance,ref in refs.items():
            group=[r for r in rows if r['participant_instance']==instance]
            usable=[r for r in group if r['status']=='scored'][-30:]
            key=(doc['room'],instance)
            already=key in room_approved
            permit=any(v.get('participant_instance')==instance and v['permission'] for v in doc['participants'].values())
            eligible=active and permit and len(usable)>=10 and not already
            if already:
                status_note=f'Fixed reference approved ({ref["reference_count"]} windows). Only windows after the approval cutoff are evaluated; the reference never updates automatically.'
            elif not active and len(usable)>=10:
                status_note=f'Meeting has ended. {len(usable)} scored windows contain valid descriptors, but 0 references were approved while live. Live approval applies only to future windows during an active session, so ended sessions remain insufficient_data (references are never fabricated or backdated).'
            elif not active:
                status_note=f'Meeting ended with {len(usable)}/10 scored windows. Minimum 10 scored reference observations are required.'
            elif not permit:
                status_note=f'Permission is currently off ({len(usable)}/10 scored windows collected). Active permission is required to approve a reference.'
            elif len(usable)<10:
                status_note=f'Collecting scored windows: {len(usable)}/10 needed before manual reference approval is enabled.'
            else:
                span=f'{usable[0]["window_start_sec"]:.1f}–{usable[-1]["window_start_sec"]:.1f}s'
                status_note=f'Ready for manual approval: {len(usable)} scored windows ({span}) will be locked as the fixed reference for future windows.'
            st.markdown(f'**{instance} · {ref["reference_count"]} approved references**')
            st.caption(status_note)
            st.dataframe(pd.DataFrame([{'Descriptor':k,'Reference count':v['count'],'Readiness':v['status'],'Median':v.get('center'),'Robust scale':v.get('scale')} for k,v in ref['baseline'].items() if not k.startswith('eyeBlink')]),hide_index=True,width='stretch')
            st.dataframe(pd.DataFrame([{'Start (s)':r['window_start_sec'],'Change status':r['deviation_status'],'Descriptors':', '.join(f for f in r['deviation_features'] if not f.startswith('eyeBlink'))} for r in group]),hide_index=True,width='stretch')
            authorized=st.checkbox('These observations are authorized and suitable as a fixed personal reference.',key='live_ref_'+repr(key),disabled=not eligible)
            if st.button('Approve reference for future windows',key='live_approve_'+repr(key),disabled=not(authorized and eligible)):
                reference={'ids':[r['clip_id'] for r in usable],'cutoff':max(max(r['window_start_sec'] for r in group),(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(doc['started_at'])).total_seconds())}
                try: archive.approve(doc['room'],instance,reference)
                except (ValueError,OSError): st.warning('Reference could not be saved. Refresh to check its status.')
                else: st.rerun()
            st.caption('Minimum 10 scored reference observations; threshold |z| ≥ 3.5 for 3 consecutive comparable windows. New windows do not update the reference automatically.')

if auto:st.fragment(run_every='3s')(show)()
else:show()
