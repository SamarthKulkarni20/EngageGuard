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
from engageguard_ready import monitoring
ui.apply()
from EngageGuard_Host.access import require_instructor
require_instructor()
with st.sidebar:
    ui.navigation()
    st.html('<div class="eg-section">Room settings</div>')
with st.container(key='studio_banner'):
    ui.title('Live analytics', 'Monitor participant permissions and review periodic observations.')
root=archive.ROOT/'live_meetings'
st.caption('Controlled adult-volunteer demonstration · Optional permission · Local derived observations only · Not for grading or discipline.')
if 'live_approved' not in st.session_state:st.session_state.live_approved={}
files=sorted(root.glob('eg-meet-*.json'),key=lambda x:x.stat().st_mtime,reverse=True)
if not files:
    ui.notice('Waiting for a room', 'Start a meeting to see live permissions and observations.')
    st.page_link('pages/Meetings.py', label='Host a meeting', icon=':material/groups:')
    st.button('Refresh', icon=':material/refresh:')
    st.stop()
with st.sidebar:
    requested=st.query_params.get('room', '')
    index=next((i for i, path in enumerate(files) if path.stem == requested), 0)
    if requested and files[index].stem != requested:
        st.caption('Requested room snapshot unavailable. Showing the newest available room.')
    file=st.selectbox('Meeting session',files,index=index,format_func=lambda p:p.stem)
    auto=st.toggle('Refresh every 3 seconds',value=True) if hasattr(st,'fragment') else False
    st.button('Refresh now',icon=':material/refresh:',width='stretch')
    st.caption('The newest snapshot appears first. Camera access and observation permission are separate.')

def show():
    try:
        doc=json.loads(file.read_text(encoding='utf-8'))
        if doc['checkpoint_sha256']!=CHECKPOINT_SHA or doc['room']!=file.stem:raise ValueError('Snapshot identity mismatch')
        age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(doc['updated_at'])).total_seconds()
        st.session_state.live_approved.update(archive.approved(doc["room"]))
        rows,q,refs=summarize_room(doc,st.session_state.live_approved)
    except (OSError,ValueError,KeyError,TypeError):st.warning('Snapshot unavailable or being updated. Refresh shortly.');return
    active=doc['active'] and 0<=age<8
    with st.container(key='room_current' if active else 'room_history'):
        ui.notice('Receiving updates' if active else 'Historical snapshot', doc['room'] + (' · Permission status may be out of date.' if not active else ''))
    scored=sum(r['risk_score'] is not None for r in rows)
    cols=st.columns(4)
    for c,(label,value) in zip(cols,[('Students',len(doc['participants'])),('Permission granted',sum(v['permission'] for v in doc['participants'].values()) if active else '—'),('Scored observations',f'{scored}/{len(rows)}'),('Review queue',f'{q["selected_count"]}/{q["capacity"]}')]):c.metric(label,value)
    monitoring.show(doc,rows,active)
    overview,review,history,behavior,events=st.tabs(ui.tabs('Connection log'))
    with overview:
        st.subheader('Camera and connection details')
        updated = dt.datetime.fromisoformat(doc['updated_at']).astimezone(dt.timezone.utc)
        st.caption(updated.strftime('%d %b %Y · %H:%M:%S UTC') + (' · Live permissions' if active else ' · Last known permissions'))
        if not doc['participants']:
            st.info('No participants in this snapshot.')
        else:
            STATE_LABELS = {
                'permission_missing': 'Permission missing',
                'waiting_for_camera': 'Waiting for camera',
                'camera_unavailable': 'Camera unavailable',
                'capturing': 'Capturing',
                'queued': 'Queued',
                'processing': 'Processing',
                'complete_observation': 'Complete',
                'partial_observation': 'Partial observation',
                'insufficient_received_frames': 'Insufficient frames',
                'insufficient_facial_detections': 'Insufficient faces',
                'processing_failure': 'Processing failure',
                'scored': 'Complete',
                'insufficient_observation': 'Insufficient',
            }
            def _dash(v):
                return '—' if v is None or v == '' else v
            p_rows = []
            for k, v in doc['participants'].items():
                d = v.get('diagnostics') or {}
                obs_state = d.get('observation_state')
                res = d.get('detected_resolution')
                proc_res = d.get('processed_resolution')
                res_text = f'{res} → {proc_res}' if (res and proc_res and res != proc_res) else _dash(res)
                rej_over = d.get('oversized_rejected')
                rej_inv = d.get('invalid_frames')
                rej_text = f'{rej_over}/{rej_inv}' if (rej_over is not None or rej_inv is not None) else '—'
                prog = f"{d.get('progress_slots')}/32" if obs_state == 'capturing' and d.get('progress_slots') is not None else '—'
                last_ok = str(d.get('last_success_at'))[:19].replace('T', ' ') + ' UTC' if d.get('last_success_at') else '—'
                p_rows.append({
                    'Participant': k,
                    'Instance': v.get('participant_instance', '—'),
                    'Permission': ('Granted' if v['permission'] else 'Not granted') if active else 'Last seen: ' + ('Granted' if v['permission'] else 'Not granted'),
                    'Camera': _dash(d.get('camera_status') if d else ('ready' if v['camera_ready'] else ('unavailable' if v['permission'] else 'not_subscribed'))),
                    'State': STATE_LABELS.get(obs_state, _dash(obs_state)),
                    'Progress': prog,
                    'Received': _dash(d.get('received_samples')),
                    'Valid': _dash(d.get('valid_samples')),
                    'Resolution': res_text,
                    'Resized': _dash(d.get('resized_frames')) if d else '—',
                    'Rejected (over/inv)': rej_text,
                    'Last scored': last_ok,
                    'Reason': _dash(d.get('last_reason')),
                })
            st.dataframe(pd.DataFrame(p_rows), hide_index=True, width='stretch')
        st.subheader('Observation score timeline')
        if scored:
            df=pd.DataFrame(rows);df['risk_score']=pd.to_numeric(df['risk_score'],errors='coerce');st.line_chart(df.pivot_table(index='window_start_sec',columns='participant_instance',values='risk_score',aggfunc='last'), x_label='Window start (seconds)', y_label='Uncalibrated score')
        else:st.caption('No scored windows yet. Scoring requires optional observation permission and usable camera samples.')
        st.caption(f'10-second windows · {doc["interval_seconds"]}-second interval · Snapshot age {max(age,0):.1f}s')
    with review:
        lookup={r['clip_id']:r for r in rows}
        st.subheader('Session review priorities')
        if q['selected']:
            st.dataframe(pd.DataFrame([{'Rank':v['rank'],'Participant':lookup[v['clip_id']]['participant_instance'],'Start (s)':lookup[v['clip_id']]['window_start_sec'],'Model score':v['risk_score'],'Valid samples':lookup[v['clip_id']]['valid_samples']} for v in q['selected']]),hide_index=True,width='stretch')
        else:st.caption('The queue uses floor(20% × completed windows). At least five windows are needed for one slot.')
    with history:
        if rows:
            df=pd.DataFrame(rows)
            cols=['participant_instance','window_start_sec','observation_state','received_samples','valid_samples','camera_coverage','face_detection_coverage','source_resolution','no_face_samples','multiple_face_samples','resized_frames','oversized_rejected','invalid_frames','reason','risk_score','threshold_alert','review_rank','status','deviation_status',*monitoring.SIGNALS]
            st.dataframe(df.reindex(columns=[c for c in cols if c in df or c in ('participant_instance','window_start_sec','received_samples','valid_samples','reason','risk_score','threshold_alert','review_rank','status','deviation_status')]),hide_index=True,width='stretch')
            st.caption('Missing measurements stay blank (never zero). Engagement score stays blank below 24/32 valid single-face samples while independently valid visual counts remain visible. yaw_deg, pitch_deg and roll_deg are the final valid pose sample per window (camera-relative). Check the effective sample rate and valid eye time. Brief closures can be missed.')
            export_cols=['participant_instance','session_id','window_start_sec','received_samples','valid_samples','risk_score','threshold_alert','review_rank','status','deviation_status']+[c for c in ('observation_state','camera_coverage','face_detection_coverage','source_resolution','processed_resolution','no_face_samples','multiple_face_samples','resized_frames','rotated_frames','oversized_rejected','invalid_frames','reason',*monitoring.SIGNALS) if c in df]
            st.download_button('Export derived observation CSV',df[export_cols].to_csv(index=False),'live_observations.csv','text/csv')
        else:st.caption('Awaiting observations.')
    with behavior:
        st.caption('Separate personal reference channel. Each connection instance has its own reference; no reuse across rooms or reconnects.')
        if not refs: st.caption("No participant references yet.")
        for instance,ref in refs.items():
            group=[r for r in rows if r['participant_instance']==instance];usable=[r for r in group if r['status']=='scored'][-30:]
            with st.expander(f'{instance} · {ref["reference_count"]} approved references',expanded=True):
                st.dataframe(pd.DataFrame([{'Descriptor':k,'Reference count':v['count'],'Readiness':v['status']} for k,v in ref['baseline'].items()]),hide_index=True,width='stretch')
                st.dataframe(pd.DataFrame([{'Start (s)':r['window_start_sec'],'Change status':r['deviation_status'],'Descriptors':', '.join(r['deviation_features'])} for r in group]),hide_index=True,width='stretch')
                key=(doc['room'],instance);permit=any(v.get('participant_instance')==instance and v['permission'] for v in doc['participants'].values())
                authorized=st.checkbox('These observations are authorized and suitable as a fixed personal reference.',key='live_ref_'+repr(key),disabled=not(active and permit and len(usable)>=10 and key not in st.session_state.live_approved))
                if st.button('Approve reference for future windows',key='live_approve_'+repr(key),disabled=not(authorized and active and permit and len(usable)>=10 and key not in st.session_state.live_approved)):
                    reference={'ids':[r['clip_id'] for r in usable],'cutoff':max(max(r['window_start_sec'] for r in group),(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(doc['started_at'])).total_seconds())}
                    try: archive.approve(doc['room'],instance,reference)
                    except (ValueError,OSError): st.warning('Reference could not be saved. Refresh to check its status.')
                    else: st.rerun()
                st.caption('Minimum ten scored reference observations; new windows do not update the reference automatically.')
    with events:
        if doc['events']:
            st.dataframe(pd.DataFrame(doc['events'][-60:]),hide_index=True,width='stretch')
        else:
            st.caption('No connection events recorded.')
        st.caption('Cancellation events are recorded separately from completed observation windows.')

if auto:st.fragment(run_every='3s')(show)()
else:show()
