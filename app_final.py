"""EngageGuard Studio: local instructor workspace. UI only; frozen runtime unchanged."""
import html
import tempfile
from pathlib import Path
import json
import math
import pandas as pd
import streamlit as st
from src.models.dense_runtime import observe, CHECKPOINT_SHA, THRESHOLD
from src.dashboard.final_records import attach_review, FEATURES

st.set_page_config(page_title='EngageGuard | Instructor Studio', layout='wide', initial_sidebar_state='auto')

def esc(x): return html.escape(str(x), quote=True)
def render(s): st.markdown(s, unsafe_allow_html=True)
def panel(title, sub, body): return f'<section class="eg-card"><h3>{esc(title)}</h3><div class="eg-sub">{esc(sub)}</div>{body}</section>'
def quality_row(label,value): return f'<div class="eg-quality-row"><span>{esc(label)}</span><strong>{esc(value)}</strong></div>'

def rank_panel(rows,queue):
    lookup={r['clip_id']:r for r in rows}; cards=[]
    for v in queue['selected']:
        r=lookup[v['clip_id']]; score=float(v['risk_score']); alert='Threshold alert' if r['threshold_alert'] else 'Review priority'
        cards.append(f'<div class="eg-rank"><span class="eg-rank-number">{v["rank"]:02d}</span><div class="eg-rank-main"><div class="eg-rank-title">Window {rows.index(r)+1} <span class="eg-pill {"amber" if r["threshold_alert"] else ""}">{alert}</span></div><div class="eg-rank-meta">{r["window_start_sec"]:g}–{r["window_end_sec"]:g}s · {r["valid_samples"]}/32 samples</div></div><div class="eg-rank-score">{score:.3f}</div></div>')
    if not cards: cards.append('<div class="eg-chart-empty">'+('At least five windows are needed for one review slot.' if queue['capacity']==0 else 'No usable scores to rank.')+'</div>')
    return ''.join(cards)

LABELS={'scored':'Scored','insufficient_observation':'Unavailable','no_threshold_crossing':'No threshold crossing','isolated_deviation':'Isolated deviation','sustained_deviation':'Sustained deviation','insufficient_data':'Insufficient data','available':'Available','insufficient_history':'Insufficient history','zero_or_invalid_scale':'Invalid reference scale'}
FEATURE_NAMES={'jawOpen':'Jaw-open coefficient','browInnerUp':'Inner-brow coefficient'}
def readable(x): return LABELS.get(x,str(x).replace('_',' '))

def demo_result():
    # Explicitly synthetic interface sample. Never saved, approved or exported.
    scores=[.09,.11,.07,.26,.18,None,.08,.44,.31,.15,.06,.22]
    past=[dict(student_id='Sample participant',session_id='sample-reference',clip_id=f'ref-{i}',behavior={f:.12+.009*(i%6)+.004*j for j,f in enumerate(FEATURES)}) for i in range(12)]
    records=[]
    for i,s in enumerate(scores):
        b={f:.14+.003*j+.006*(i%4) for j,f in enumerate(FEATURES)} if s is not None else {}
        if i in (7,8,9): b['jawOpen']=.30+.01*(i-7)
        records.append(dict(window_start_sec=i*60.,window_end_sec=i*60.+10,valid_samples=32 if s is not None else 0,coverage=1. if s is not None else 0.,risk_score=s,threshold_alert=(1-s<THRESHOLD) if s is not None else None,status='scored' if s is not None else 'insufficient_observation',behavior=b,processing_seconds=None))
    rows,q,b=attach_review(records,student='Sample participant',session='preview',history=past)
    return dict(records=rows,queue=q,baseline=b,source='video',mode='periodic',wall_seconds=None,worker_peak_rss_mib=None)

import engageguard_ready as ui
from engageguard_ready.monitoring import SIGNALS
ui.apply()
from EngageGuard_Host.access import require_instructor
from src.dashboard import archive
from engageguard_ready import analytics, monitoring
require_instructor()
state=st.session_state
if 'approved_history' not in state:state.approved_history={}
if 'used_sessions' not in state:state.used_sessions=set()
if 'ui_batches' not in state:
    old=state.get('final_result');state.ui_batches=[old] if old and old.get('records') else []

with st.sidebar:
    ui.navigation()

ui.title('Local analysis', 'Review a recording or capture observations with this computer’s camera.')
source=st.segmented_control("Source",["Recording","Webcam","Sample"],required=True,default="Recording",label_visibility="collapsed")
preview=source=="Sample"
is_video=source=="Recording"
run=False
upload=None


def clear_session():
    for k in ['final_result','approved_history','used_sessions','ui_batches','ui_batch_index']:
        state.pop(k,None)
    for k in list(state.keys()):
        if str(k).startswith(('eg_approve_','eg_consent_','eg_batch_','eg_view_','eg_filter_')):
            state.pop(k,None)


def process():
    options=dict(source='video' if is_video else 'camera', mode='clip' if mode=='Single complete clip' else 'periodic',
                 interval=int(interval),windows=int(windows),camera=int(camera))
    if upload is None:
        return observe(path=path.strip().strip('"') if is_video else None,**options)
    # OpenCV's file decoder needs a path in the geometry subprocess.
    with tempfile.TemporaryDirectory(prefix="eg-video-") as folder:
        video=Path(folder)/("input"+Path(upload.name).suffix.lower())
        video.write_bytes(upload.getbuffer())
        return observe(path=str(video),**options)


if not preview:
    with st.container(key='setup'):
        left,right=st.columns([1,1],gap="large")
        with left:
            st.subheader('Recording' if is_video else 'Webcam capture')
            path=''
            if is_video:
                method=st.radio("Choose recording",['Upload file','Local file path'],horizontal=True,label_visibility='collapsed')
                if method=='Upload file':
                    upload=st.file_uploader("Single-participant video",type=['avi','mp4','mov','mkv','webm'])
                    st.caption("Uses a temporary local copy during processing. Choose a file path to avoid copying.")
                else:
                    path=st.text_input('Local video path',placeholder='Paste a path on this computer')
            else:
                st.caption("Experimental capture. Keep one face in view. Results appear after capture.")
            student=st.text_input('Participant alias','student-01',help='Use a pseudonym in place of a real name.').strip()
            session=st.text_input('Session ID','session-01',help='Choose a unique ID for this participant.').strip()
        with right:
            st.subheader('Observation settings')
            mode=st.radio('Video processing',['Periodic 10-second windows','Single complete clip']) if is_video else 'Periodic 10-second windows'
            if mode=='Single complete clip':
                interval,windows=60,1
                st.caption('Choose a clip around 10 seconds long. Ranking needs at least five observations.')
            else:
                interval=st.number_input('Interval (seconds)',10,300,60,step=10)
                windows=st.number_input('Maximum windows',1,30,5 if is_video else 2,key='windows_video' if is_video else 'windows_camera')
                required=(int(windows)-1)*int(interval)+10
                st.caption(f'{required}s requested · up to {math.floor(int(windows)*.20)} ranked observations')
            camera=st.number_input('Camera index',0,10,0) if not is_video else 0
            consent=st.checkbox('I have permission to analyse this participant.',key='eg_consent_'+repr((student,session,source,upload.file_id if upload else path,camera)))
            run=st.button('Run observations',icon=':material/play_arrow:',type='primary',disabled=not consent or (is_video and upload is None and not path.strip()),width='stretch')
    with st.expander('Session data controls'):
        st.caption(f'{len(state.approved_history.get(student,[]))}/30 approved references for this participant. Clearing the workspace keeps saved reports in Session history.')
        clear=st.checkbox('Confirm clearing in-memory observations and references')
        st.button('Clear in-memory session data',disabled=not clear,on_click=clear_session)

if run:
    if not student or not session or (student,session) in state.used_sessions or (archive.ROOT/"local_sessions"/(archive.local_key(student,session)+".json")).exists():
        st.error('Enter nonempty IDs and use a new session ID for each participant batch.')
    elif is_video and upload is None and not path.strip():st.error('Enter a local video path.')
    elif not consent:st.error('Participant authorization is required.')
    else:
        try:
            with st.spinner('Analysing observations on this computer…'):
                out=process()
                if not out['records']:raise ValueError('No complete observations returned')
                rows,queue,baseline=attach_review(out['records'],student=student,session=session,history=state.approved_history.get(student,[]))
                result=dict(out,records=rows,queue=queue,baseline=baseline,interval_seconds=int(interval))
                archive.save_local(result)
                state.final_result=result;state.ui_batches=(state.ui_batches+[result])[-20:];state.used_sessions.add((student,session))
            st.success('Analysis complete. Results saved to session history.')
        except Exception as exc:
            st.error('Analysis failed. Check the recording or camera and try again. Previous results are unchanged.')
            with st.expander('Error details'):
                st.text(str(exc))

batches=state.ui_batches
if preview:
    ui.notice('Synthetic sample', 'Illustrative results only. Export and reference approval are disabled.')
    r=demo_result()
    ix=None
elif batches:
    ix=st.selectbox('Completed analysis',options=list(range(len(batches))),index=len(batches)-1,
                    format_func=lambda i:f"{batches[i]['records'][0]['student_id']} / {batches[i]['records'][0]['session_id']} · {len(batches[i]['records'])} windows",key='eg_batch_'+str(len(state.used_sessions)))
    r=batches[ix]
else:
    r=None


def research_panel():
    st.caption('Secondary diagnostic evaluation on the historically inspected official DAiSEE test: 1,784 clips, 21 subjects, 88 lower-engagement clips.')
    st.dataframe(pd.DataFrame({'Metric':['Accuracy','Average precision','Balanced accuracy','Macro-F1','Minority precision','Minority recall','ROC-AUC','Review-budget recall'],'Observed (%)':[93.16,20.27,63.54,63.54,30.68,30.68,79.50,60.23],'Original target (%)':[None,None,70,70,40,65,80,60]}),hide_index=True,width='stretch')
    st.caption('32 samples × 52 facial coefficients → 156 temporal statistics → frozen logistic regression. Personal reference comparisons are separate.')
    with st.expander('Evaluation protocol & limitations'):
        st.write('One of six original targets met. Validation advancement failed. The original test decoding gate failed: 19 clips from one subject each lost one sampled frame. The secondary protocol deviation was recorded before candidate inference. The test split was historically inspected; no independent confirmation or real-world cognitive engagement validation is claimed.')
        st.write('Eight training-clip runtime checks showed exact parity and 151.43 MiB peak worker memory. The constructed 50-second replay took 4.106 s. These are engineering tests, not natural longitudinal or classroom validation.')
        st.write('Facial observations cannot establish actual attention, intent or misconduct. The score is not a calibrated probability. Behavioural changes are independent statistical indicators, not a disengagement classifier.')
    with st.expander('Checkpoint and operating point'):
        st.code(CHECKPOINT_SHA,language=None)
        st.write(f'Engaged-score threshold: {THRESHOLD:.10f}; class-0 risk score alert condition: 1 − score < threshold. Minimum 24/32 valid samples; review capacity = floor(20% × completed windows). No retraining or threshold changes.')

if r is None:
    with st.expander('Research evidence and limitations'):
        research_panel()
else:
    rows,q=r['records'],r['queue'];df=pd.DataFrame(rows);n=len(rows);scored=sum(x['risk_score'] is not None for x in rows);unavailable=n-scored;alerts=sum(x['threshold_alert'] is True for x in rows);sustained=sum(x['deviation_status']=='sustained_deviation' for x in rows)
    sid,sess=rows[0]['student_id'],rows[0]['session_id'];source_name='Local video replay' if r['source']=='video' else 'Experimental webcam'
    if not preview:
        ui.notice(sid, f'{sess} · {source_name} · Completed batch')
    wall=r.get('wall_seconds');wall_value='—' if wall is None else f'{wall:.2f} s'
    ui.metrics([('Observations',n),('Scored',scored),('Unavailable',unavailable),('Review queue',q["selected_count"])])
    if not preview:
        end = max((row["window_end_sec"] for row in rows), default=0)
        st.caption(f"Last window ends at {end:g}s · Processing time {wall_value}")
    if not preview and r['mode']=='clip' and any(not 8<=x['window_end_sec']-x['window_start_sec']<=12 for x in rows):st.caption('Clip duration is outside the nominal 10-second training domain; demonstration only.')
    overview,review,history,behavior,evidence=st.tabs(ui.tabs('Model & evidence'))
    with overview:
        analytics.charts(rows, interval=r.get("interval_seconds"))
        if not preview:
            monitoring.quality_hint(rows)
            monitoring.participant_table(rows)
        a,b=st.columns([1.85,1],gap='small')
        with a:render(panel('Priority review','Highest scores within the 20% review limit',rank_panel(rows,q)))
        with b:
            available=sum(v['status']=='available' for k,v in r['baseline'].items() if k in FEATURE_NAMES)
            render(panel('Behaviour monitoring','Changes from the approved personal reference',quality_row('Reference descriptors ready',f'{available}/{sum(k in FEATURE_NAMES for k in r["baseline"])}')+quality_row('Isolated deviations',sum(x['deviation_status']=='isolated_deviation' for x in rows))+quality_row('Sustained deviations',sustained)+quality_row('Threshold alerts',alerts)))
    with review:
        render(panel('Ranked instructor review',f'{q["selected_count"]} selected · {q["capacity"]} slots · {q["not_selected_count"]} other scored windows · {unavailable} unavailable',rank_panel(rows,q)))
        st.caption('Ranking is separate from threshold alerts. Not selected does not imply engaged or safe.')
        if q['selected']:
            lookup={x['clip_id']:x for x in rows}
            selected=st.selectbox('Inspect queued observation',[x['clip_id'] for x in q['selected']],key='eg_filter_review')
            v=lookup[selected]
            render(panel('Observation detail',selected,quality_row('Model score',f'{v["risk_score"]:.4f}')+quality_row('Window',f'{v["window_start_sec"]:g}–{v["window_end_sec"]:g}s')+quality_row('Valid samples',f'{v["valid_samples"]}/32')+quality_row('Threshold alert','Yes' if v['threshold_alert'] else 'No')+quality_row('Behaviour change',readable(v['deviation_status']))))
    with history:
        filter_value=st.radio('Filter observations',['All','Scored','Unavailable','Threshold alerts','Queued'],horizontal=True,key='eg_filter_history')
        table=df
        if filter_value=='Scored':table=table[table.risk_score.notna()]
        elif filter_value=='Unavailable':table=table[table.risk_score.isna()]
        elif filter_value=='Threshold alerts':table=table[table.threshold_alert.eq(True)]
        elif filter_value=='Queued':table=table[table.review_rank.notna()]
        if table.empty: st.caption('No observations match this filter.')
        else:
            monitoring.observations([rows[i] for i in table.index])
        if not preview and len(batches)>1:
            st.subheader('Completed sessions')
            st.dataframe(pd.DataFrame([{'Student':x['records'][0]['student_id'],'Session':x['records'][0]['session_id'],'Windows':len(x['records']),'Scored':sum(y['risk_score'] is not None for y in x['records']),'Review items':x['queue']['selected_count']} for x in reversed(batches)]),hide_index=True,width='stretch')
    with behavior:
        st.caption('Experimental and limited in practical value (Phase 31 student-relative AP 0.1248 vs 0.1525 absolute control; failed all six advancement gates). Personal-reference deviation checks remain separate from the frozen model.')
        available=sum(v['status']=='available' for k,v in r['baseline'].items() if k in FEATURE_NAMES)
        retained=len(state.approved_history.get(sid,[]))
        if not preview and available<sum(k in FEATURE_NAMES for k in r['baseline']):
            st.caption(f'Prerequisite status: {retained}/10 approved scored reference observations retained for this participant. Until 10 comparable earlier observations are manually approved (and each descriptor has nonzero robust scale), readiness shows insufficient history and subsequent windows show insufficient data.')
        render(panel('Personal reference',f'{available}/{sum(k in FEATURE_NAMES for k in r["baseline"])} descriptors ready for this batch',''.join(quality_row(FEATURE_NAMES.get(k,k),f'{v["count"]} refs · {readable(v["status"])}') for k,v in r['baseline'].items() if k in FEATURE_NAMES)))
        st.dataframe(pd.DataFrame([{'Observation':x['clip_id'],'Change status':readable(x['deviation_status']),'Sustained descriptors':', '.join(FEATURE_NAMES.get(f,f) for f in x['deviation_features'] if f in FEATURE_NAMES) or '—'} for x in rows]),hide_index=True,width='stretch')
        with st.expander('Reference statistics and method'):
            st.dataframe(pd.DataFrame([{'Descriptor':FEATURE_NAMES.get(k,k),'Count':v['count'],'Status':readable(v['status']),'Median':v.get('center'),'Robust scale':v.get('scale')} for k,v in r['baseline'].items() if k in FEATURE_NAMES]),hide_index=True,width='stretch')
            st.caption('Fixed approved historical reference: minimum 10 observations per descriptor and nonzero robust scale. Three consecutive same-direction crossings at |z| ≥ 3.5 trigger a sustained-change alert; missing data resets persistence. These descriptors cannot establish attention.')
        if preview:st.caption('Sample references are illustrative only and cannot be approved.')
        else:
            with st.expander('Approve reference for future sessions'):
                latest=max(i for i,x in enumerate(batches) if x['records'][0]['student_id']==sid)
                approved=st.checkbox('These scored observations are authorized, comparable references for future sessions.',key='eg_approve_'+repr((sid,sess)),disabled=ix!=latest or not scored)
                if ix!=latest:st.caption('Only the latest completed batch for this participant can be approved.')
                if st.button('Approve scored batch',disabled=not approved or ix!=latest or not scored):
                    old=state.approved_history.get(sid,[]);seen={x['clip_id'] for x in old};new=[x for x in rows if x['status']=='scored' and x['clip_id'] not in seen];state.approved_history[sid]=(old+new)[-30:];st.success('Approved reference retained for future sessions; current results unchanged.')
                st.caption(f'Currently retained: {len(state.approved_history.get(sid,[]))}/30. No automatic baseline updates.')
    with evidence:research_panel()
    if not preview:
        st.subheader('Export session report')
        a,b=st.columns(2)
        a.download_button('Download JSON report',json.dumps(r,indent=2,allow_nan=False),'engageguard_observations.json','application/json',width='stretch')
        csv_cols=['student_id','session_id','clip_id','window_start_sec','window_end_sec','valid_samples','risk_score','threshold_alert','review_rank','deviation_status']+[c for c in ('reason',*monitoring.PIPELINE,*SIGNALS) if c in df]
        b.download_button('Download CSV summary',df[csv_cols].to_csv(index=False),'engageguard_observations.csv','text/csv',width='stretch')

render('<div class="eg-footer">Uncalibrated scores support instructor review only. Never use for grading, discipline or automated decisions.</div>')
