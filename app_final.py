"""EngageGuard Studio: local instructor workspace. UI only; frozen runtime unchanged."""
import html
import json
import math
import pandas as pd
import streamlit as st
from src.models.dense_runtime import observe, CHECKPOINT_SHA, THRESHOLD
from src.dashboard.final_records import attach_review, FEATURES

st.set_page_config(page_title='EngageGuard | Instructor Studio', page_icon='🛡️', layout='wide', initial_sidebar_state='auto')

def esc(x): return html.escape(str(x), quote=True)
def render(s): st.markdown(s, unsafe_allow_html=True)
def panel(title, sub, body): return f'<section class="eg-card"><h3>{esc(title)}</h3><div class="eg-sub">{esc(sub)}</div>{body}</section>'
def kpi(label, value, hint):
    return (f'<div class="eg-stat"><div class="eg-kpi-head">{esc(label)}</div>'
            f'<div class="eg-value">{esc(value)}</div><div class="eg-hint">{esc(hint)}</div></div>')


def quality_row(label,value): return f'<div class="eg-quality-row"><span>{esc(label)}</span><strong>{esc(value)}</strong></div>'

def risk_chart(rows):
    if not any(r['risk_score'] is not None for r in rows):
        return '<div class="eg-chart-empty">No scored observations in this batch</div>'
    # Keep gaps explicit. Every point corresponds to one completed window.
    ceiling = max(.5, math.ceil(max(r['risk_score'] or 0 for r in rows)*10)/10)
    y = lambda v: 228 - 206*v/ceiling
    svg = ['<svg class="eg-chart" viewBox="0 0 640 265" role="img" aria-label="Scores by window start, with breaks for unavailable observations"><defs><linearGradient id="area" x2="0" y2="1"><stop stop-color="#7da58d" stop-opacity=".32"/><stop offset="1" stop-color="#7da58d" stop-opacity=".02"/></linearGradient></defs>']
    for i in range(6):
        value = ceiling*i/5
        line = y(value)
        svg.append(f'<path d="M47 {line}H626" stroke="#e5e5db"/><text x="36" y="{line+4}" text-anchor="end">{value:.2f}</text>')
    marks, segment = [], []
    for i,row in enumerate(rows):
        x = 53 + 565*i/(len(rows)-1) if len(rows)>1 else 334
        score = row['risk_score']
        label = f'{row["window_start_sec"]:g}s'
        if i % math.ceil(len(rows)/12) == 0:
            marks.append(f'<text x="{x}" y="252" text-anchor="middle">{label}</text>')
        if score is None:
            marks.append(f'<g><title>{label} · Unavailable</title><path d="M{x-4} 224l8 8m0-8-8 8" stroke="#81837b" stroke-width="2.5"/></g>')
        else:
            segment.append((x,y(score)))
            queued = row['review_rank'] is not None
            color = '#245340' if queued else 'white'
            radius = 6 if queued else 4.5
            marks.append(f'<g><title>{label} · {score:.4f}{" · Queued" if queued else ""}</title><circle cx="{x}" cy="{y(score)}" r="{radius}" fill="{color}" stroke="#376b55" stroke-width="2.5"/></g>')
        if segment and (score is None or i==len(rows)-1):
            path = 'M'+' L'.join(f'{a} {b}' for a,b in segment)
            svg.append(f'<path d="{path} V228 H{segment[0][0]} Z" fill="url(#area)"/><path d="{path}" fill="none" stroke="#376b55" stroke-width="3.5" stroke-linejoin="round"/>')
            segment.clear()
    svg.append(f'<path d="M47 {y(1-THRESHOLD)}H626" stroke="#ba633f" stroke-width="1.8" stroke-dasharray="6 5"/>')
    return ''.join(svg+marks) + '</svg><div class="eg-legend eg-score-key"><span>Model score</span><span>Queued</span><span>Unavailable</span><span>Alert threshold</span></div>'

def quality_chart(rows):
    n=len(rows); scored=sum(r['risk_score'] is not None for r in rows); valid=sum(r['valid_samples'] for r in rows); coverage=valid/(32*n) if n else 0
    c=2*math.pi*49; arc=c*(scored/n if n else 0)
    donut=f'''<svg class="eg-chart eg-donut" viewBox="0 0 190 150" role="img" aria-label="{scored} of {n} observations scored"><circle cx="95" cy="70" r="49" fill="none" stroke="#ecebe3" stroke-width="14"/><circle cx="95" cy="70" r="49" fill="none" stroke="#487963" stroke-width="14" stroke-dasharray="{arc:.3f} {c:.3f}" transform="rotate(-90 95 70)"/><text x="95" y="69" text-anchor="middle" font-size="28" font-weight="730" fill="#233d32">{scored/n:.0%}</text><text x="95" y="86" text-anchor="middle" font-size="10" fill="#61695e">scored</text></svg>'''
    return donut+quality_row('Scored observations',scored)+quality_row('Unavailable',n-scored)+quality_row('Valid frame coverage',f'{coverage:.1%}')

def rank_panel(rows,queue):
    lookup={r['clip_id']:r for r in rows}; cards=[]
    for v in queue['selected']:
        r=lookup[v['clip_id']]; score=float(v['risk_score']); alert='Threshold alert' if r['threshold_alert'] else 'Review priority'
        cards.append(f'<div class="eg-rank"><span class="eg-rank-number">{v["rank"]:02d}</span><div class="eg-rank-main"><div class="eg-rank-title">{esc(v["clip_id"])} <span class="eg-pill {"amber" if r["threshold_alert"] else ""}">{alert}</span></div><div class="eg-rank-meta">{r["window_start_sec"]:g}–{r["window_end_sec"]:g}s · {r["valid_samples"]}/32 samples</div><div class="eg-track"><div class="eg-fill" style="width:{score*100:.2f}%"></div></div></div><div class="eg-rank-score">{score:.3f}</div></div>')
    if not cards: cards.append('<div class="eg-chart-empty">'+('At least five windows are needed for one review slot.' if queue['capacity']==0 else 'No usable scores to rank.')+'</div>')
    return ''.join(cards)

LABELS={'scored':'Scored','insufficient_observation':'Unavailable','no_threshold_crossing':'No threshold crossing','isolated_deviation':'Isolated deviation','sustained_deviation':'Sustained deviation','insufficient_data':'Insufficient data','available':'Available','insufficient_history':'Insufficient history','zero_or_invalid_scale':'Invalid reference scale'}
FEATURE_NAMES={'eyeBlinkLeft':'Left-eye blink coefficient','eyeBlinkRight':'Right-eye blink coefficient','jawOpen':'Jaw-open coefficient','browInnerUp':'Inner-brow coefficient'}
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
from engageguard_ready.history import show as show_history
require_instructor()
state=st.session_state
if 'approved_history' not in state:state.approved_history={}
if 'used_sessions' not in state:state.used_sessions=set()
if 'ui_batches' not in state:
    old=state.get('final_result');state.ui_batches=[old] if old and old.get('records') else []

with st.sidebar:
    ui.navigation()
    render('<div class="eg-section">Session setup</div>')
    student=st.text_input('Participant ID (pseudonym)','student-01').strip()
    session=st.text_input('Session ID','session-01').strip()
    n_approved=len(state.approved_history.get(student,[]))
    render(f'<div class="eg-hint">Approved reference observations · {n_approved}/30</div><div class="eg-progress"><div style="width:{min(n_approved/30,1)*100:.1f}%"></div></div>')
    render('<div class="eg-section">Observation source</div>')
    source=st.selectbox('Source',['Local video replay','Local webcam (experimental)'],label_visibility='collapsed')
    is_video=source=='Local video replay'
    path=st.text_input('Local video path',placeholder='Enter file path',help='Permitted single-participant recording on this computer.') if is_video else None
    mode=st.radio('Video processing',['Periodic 10-second windows','Single complete clip']) if is_video else 'Periodic 10-second windows'
    if mode=='Single complete clip':
        interval,windows=60,1
        st.caption('Use a clip near 10 seconds; no ranked review slot for a single window.')
    else:
        interval=st.number_input('Observation interval (seconds)',10,300,60,step=10)
        windows=st.number_input('Maximum windows',1,30,5 if is_video else 2,key='windows_video' if is_video else 'windows_camera')
        required=(int(windows)-1)*int(interval)+10
        st.caption(f'{required}s requested duration · up to {math.floor(int(windows)*.20)} review slots. '+('Replay runs faster than playback.' if is_video else 'Results appear after capture; timing is experimental.'))
    camera=st.number_input('Camera index',0,10,0) if not is_video else 0
    render('<div class="eg-section">Permission</div>')
    consent=st.checkbox('I have permission to process this participant’s observations.',key='eg_consent_'+repr((student,session)))
    ui.readiness(student,session,state.used_sessions,is_video,path,consent,mode,interval,windows,camera)
    run=st.button('Run observations',icon=':material/play_arrow:',type='primary',disabled=not consent,width='stretch')
    with st.expander('Session data controls'):
        st.caption('Up to 20 batches and approved references are retained in session memory. Saved records are available in Observed sessions.')
        clear=st.checkbox('Confirm clearing stored observations and references')
        def clear_session():
            for k in ['final_result','approved_history','used_sessions','ui_batches','ui_batch_index']:state.pop(k,None)
            for k in list(state.keys()):
                if str(k).startswith(('eg_approve_','eg_consent_','eg_batch_','eg_view_','eg_filter_')):state.pop(k,None)
        st.button('Clear in-memory session data',disabled=not clear,on_click=clear_session)
    st.caption('Local processing · consent required · no raw video saved')


if run:
    if not student or not session or (student,session) in state.used_sessions or (archive.ROOT/"local_sessions"/(archive.local_key(student,session)+".json")).exists():
        st.error('Enter nonempty IDs and use a new session ID for each participant batch.')
    elif is_video and not path.strip():st.error('Enter a local video path.')
    elif not consent:st.error('Participant authorization is required.')
    else:
        try:
            with st.spinner('Processing observation batch locally…'):
                out=observe(source='video' if is_video else 'camera',path=path.strip().strip('"') if is_video else None,mode='clip' if mode=='Single complete clip' else 'periodic',interval=int(interval),windows=int(windows),camera=int(camera))
                if not out['records']:raise ValueError('No complete observations returned')
                rows,queue,baseline=attach_review(out['records'],student=student,session=session,history=state.approved_history.get(student,[]))
                result=dict(out,records=rows,queue=queue,baseline=baseline)
                archive.save_local(result)
                state.final_result=result;state.ui_batches=(state.ui_batches+[result])[-20:];state.used_sessions.add((student,session))
            st.success('Observation batch completed.')
        except Exception as exc:st.error(f'Observation failed: {exc}. Previous results are unchanged.')

batches=state.ui_batches
# Key changes on new completed batch so real data automatically takes precedence.
with st.container(key='studio_banner'):
    heading, switch = st.columns([3, 2], vertical_alignment='center')
    with heading:
        ui.title('Session analytics', 'Check recording quality and see which moments to review.')
    with switch.container(horizontal=True, horizontal_alignment='right'):
        view = st.segmented_control('Workspace view', ['Sample preview', 'Observed sessions'],
            default='Observed sessions' if batches or archive.entries() else 'Sample preview', required=True,
            key='eg_view_'+str(len(state.used_sessions)), label_visibility='collapsed')
preview = view == 'Sample preview'
if preview:
    ui.notice('Synthetic data', 'You can explore the sample, but you can’t export it or approve it as a reference.')
    r=demo_result();ix=None
elif archive.entries() and (not batches or st.radio("Browse observations", ["Current batch","Saved sessions"], horizontal=True) == "Saved sessions"):
    show_history()
    st.stop()
elif batches:
    ix=st.selectbox('Completed batch',options=list(range(len(batches))),index=len(batches)-1,format_func=lambda i:f"{batches[i]['records'][0]['student_id']} / {batches[i]['records'][0]['session_id']} · {len(batches[i]['records'])} windows",key='eg_batch_'+str(len(state.used_sessions)))
    r=batches[ix]
else:
    r=None;ix=None

def research_panel():
    render('<div class="eg-kpis">'+kpi('ROC-AUC','79.50%','Official test · secondary evaluation')+kpi('Review recall','60.23%','At 20% review capacity')+kpi('Balanced accuracy','63.54%','Frozen decision threshold')+kpi('Median inference','1.67 s','Eight-clip runtime parity test')+'</div>')
    st.caption('Secondary diagnostic evaluation on the historically inspected official DAiSEE test: 1,784 clips, 21 subjects, 88 lower-engagement clips.')
    st.dataframe(pd.DataFrame({'Metric':['Accuracy','Average precision','Balanced accuracy','Macro-F1','Minority precision','Minority recall','ROC-AUC','Review-budget recall'],'Observed (%)':[93.16,20.27,63.54,63.54,30.68,30.68,79.50,60.23],'Original target (%)':[None,None,70,70,40,65,80,60]}),hide_index=True,width='stretch')
    render(panel('Model architecture','Frozen, CPU-based inference','<div class="eg-steps"><div class="eg-step"><strong>01 · Extract</strong>32 sampled frames × 52 facial coefficients</div><div class="eg-step"><strong>02 · Summarise</strong>156 temporal statistics</div><div class="eg-step"><strong>03 · Predict</strong>Frozen logistic regression + independent median/MAD monitoring</div></div>'))
    with st.expander('Evaluation protocol & limitations'):
        st.write('One of six original targets met. Validation advancement failed. The original test decoding gate failed: 19 clips from one subject each lost one sampled frame. The secondary protocol deviation was recorded before candidate inference. The test split was historically inspected; no independent confirmation or real-world cognitive engagement validation is claimed.')
        st.write('Eight training-clip runtime checks showed exact parity and 151.43 MiB peak worker memory. The constructed 50-second replay took 4.106 s. These are engineering tests, not natural longitudinal or classroom validation.')
        st.write('Facial observations cannot establish actual attention, intent or misconduct. The score is not a calibrated probability. Behavioural changes are independent statistical indicators, not a disengagement classifier.')
    with st.expander('Checkpoint and operating point'):
        st.code(CHECKPOINT_SHA,language=None)
        st.write(f'Engaged-score threshold: {THRESHOLD:.10f}; class-0 risk score alert condition: 1 − score < threshold. Minimum 24/32 valid samples; review capacity = floor(20% × completed windows). No retraining or threshold changes.')

if r is None:
    render('<div class="eg-kpis">'+kpi('Observations','0','No completed batches')+kpi('Scored','0','Awaiting observations')+kpi('Review queue','0','Awaiting observations')+kpi('Processing time','—','No run yet')+'</div>')
    setup,evidence=st.tabs(['Getting started','Model & evidence'])
    with setup:
        render(panel('Start your first session','Configure the observation in the sidebar.','<div class="eg-steps"><div class="eg-step"><strong>01 · Configure</strong>Enter a participant pseudonym and unique session ID.</div><div class="eg-step"><strong>02 · Observe</strong>Select local replay or webcam, authorize processing and run.</div><div class="eg-step"><strong>03 · Review</strong>Open session analytics and export authorized results.</div></div>'))
        st.caption('Choose Sample preview above to explore the dashboard without collecting participant data.')
    with evidence:research_panel()
else:
    rows,q=r['records'],r['queue'];df=pd.DataFrame(rows);n=len(rows);scored=sum(x['risk_score'] is not None for x in rows);unavailable=n-scored;alerts=sum(x['threshold_alert'] is True for x in rows);sustained=sum(x['deviation_status']=='sustained_deviation' for x in rows)
    sid,sess=rows[0]['student_id'],rows[0]['session_id'];source_name='Local video replay' if r['source']=='video' else 'Experimental webcam'
    if not preview:
        ui.notice(sid, f'{sess} · {source_name} · Completed batch')
    wall=r.get('wall_seconds');wall_value='—' if wall is None else f'{wall:.2f} s'
    render('<div class="eg-kpis">'+kpi('Observations',n,'Sample windows' if preview else source_name)+kpi('Scored windows',f'{scored}/{n}',f'{unavailable} unavailable')+kpi('Review queue',f'{q["selected_count"]}/{q["capacity"]}',f'{alerts} threshold alerts')+kpi('Processing time',wall_value,'Unavailable in preview' if preview else 'Batch wall-clock time')+'</div>')
    if not preview and r['mode']=='clip' and any(not 8<=x['window_end_sec']-x['window_start_sec']<=12 for x in rows):st.caption('Clip duration is outside the nominal 10-second training domain; demonstration only.')
    overview,review,history,behavior,evidence=st.tabs(ui.tabs('Model & evidence'))
    with overview:
        a,b=st.columns([1.85,1],gap='small')
        with a:render(panel('Model score timeline','Uncalibrated score by window start time',risk_chart(rows)))
        with b:render(panel('Observation quality','Coverage and usable windows',quality_chart(rows)))
        a,b=st.columns([1.85,1],gap='small')
        with a:render(panel('Priority review','Highest scores within the 20% review limit',rank_panel(rows,q)))
        with b:
            available=sum(v['status']=='available' for v in r['baseline'].values())
            render(panel('Behaviour monitoring','Changes from the approved personal reference',quality_row('Reference descriptors ready',f'{available}/{len(r["baseline"])}')+quality_row('Isolated deviations',sum(x['deviation_status']=='isolated_deviation' for x in rows))+quality_row('Sustained deviations',sustained)+quality_row('Threshold alerts',alerts)))
        lane=''.join(f'<div class="eg-cell {"gray" if x["risk_score"] is None else "amber" if x["threshold_alert"] else ""}" title="{esc(x["clip_id"])} · {readable(x["status"])}">{i+1:02d}</div>' for i,x in enumerate(rows))
        render(panel('Observation sequence','Ordered windows · select Observations for individual details','<div class="eg-lane">'+lane+'</div><div class="eg-legend"><span><i style="background:#c5dece"></i>Scored</span><span><i style="background:#ecc3ab"></i>Threshold alert</span><span><i style="background:#dcded7"></i>Unavailable</span></div>'))
    with review:
        render(panel('Ranked instructor review',f'{q["selected_count"]} selected · {q["capacity"]} slots · {q["not_selected_count"]} other scored windows · {unavailable} unavailable',rank_panel(rows,q)))
        st.caption('Ranking is separate from threshold alerts. Not selected does not imply engaged or safe.')
        if q['selected']:
            lookup={x['clip_id']:x for x in rows}
            selected=st.selectbox('Inspect queued observation',[x['clip_id'] for x in q['selected']],key='eg_filter_review')
            v=lookup[selected]
            render(panel('Observation detail',selected,quality_row('Model score',f'{v["risk_score"]:.4f}')+quality_row('Window',f'{v["window_start_sec"]:g}–{v["window_end_sec"]:g}s')+quality_row('Valid samples',f'{v["valid_samples"]}/32')+quality_row('Threshold alert','Yes' if v['threshold_alert'] else 'No')+quality_row('Behaviour change',readable(v['deviation_status']))))
    with history:
        valid=sum(x['valid_samples'] for x in rows);total=32*n
        render(panel('Frame coverage',f'{valid:,} valid samples of {total:,}','<div class="eg-progress"><div style="width:'+f'{100*valid/total:.2f}'+'%"></div></div><div class="eg-value">'+f'{valid/total:.1%}'+'</div>'))
        filter_value=st.radio('Filter observations',['All','Scored','Unavailable','Threshold alerts','Queued'],horizontal=True,key='eg_filter_history')
        table=df[['clip_id','window_start_sec','window_end_sec','valid_samples','risk_score','threshold_alert','review_rank','status']].copy()
        for field in ('reason',*SIGNALS):
            if field in df: table[field] = df[field]
        if 'sampled_blink_events' in df:
            st.caption('Sampled blinks can miss brief closures. Head angles (yaw, pitch, roll) show the final valid camera-relative pose per window. These measurements do not establish intent.')
        if filter_value=='Scored':table=table[table.risk_score.notna()]
        elif filter_value=='Unavailable':table=table[table.risk_score.isna()]
        elif filter_value=='Threshold alerts':table=table[table.threshold_alert.eq(True)]
        elif filter_value=='Queued':table=table[table.review_rank.notna()]
        table['status']=table['status'].map(readable);table['threshold_alert']=table['threshold_alert'].map({True:'Alert',False:'No alert'}).fillna('Unavailable');table['risk_score']=pd.to_numeric(table['risk_score'],errors='raise').round(4)
        if table.empty: st.caption('No observations match this filter.')
        else: st.dataframe(table.rename(columns={'clip_id':'Observation','window_start_sec':'Start (s)','window_end_sec':'End (s)','valid_samples':'Valid / 32','risk_score':'Model score','threshold_alert':'Threshold','review_rank':'Queue rank','status':'Quality'}),hide_index=True,width='stretch')
        if not preview and len(batches)>1:
            st.subheader('Completed sessions')
            st.dataframe(pd.DataFrame([{'Student':x['records'][0]['student_id'],'Session':x['records'][0]['session_id'],'Windows':len(x['records']),'Scored':sum(y['risk_score'] is not None for y in x['records']),'Review items':x['queue']['selected_count']} for x in reversed(batches)]),hide_index=True,width='stretch')
    with behavior:
        available=sum(v['status']=='available' for v in r['baseline'].values())
        render(panel('Personal reference',f'{available}/{len(r["baseline"])} descriptors ready for this batch',''.join(quality_row(FEATURE_NAMES.get(k,k),f'{v["count"]} refs · {readable(v["status"])}') for k,v in r['baseline'].items())))
        lane=''.join(f'<div class="eg-cell {"amber" if x["deviation_status"]=="sustained_deviation" else "blue" if x["deviation_status"]=="isolated_deviation" else "gray" if x["deviation_status"]=="insufficient_data" else ""}" title="{esc(x["clip_id"])} · {readable(x["deviation_status"])}">{i+1:02d}</div>' for i,x in enumerate(rows))
        render(panel('Change sequence','Reference-relative indicators across windows','<div class="eg-lane">'+lane+'</div><div class="eg-legend"><span><i style="background:#c5dece"></i>No crossing</span><span><i style="background:#e4d9b9"></i>Isolated</span><span><i style="background:#ecc3ab"></i>Sustained</span><span><i style="background:#dcded7"></i>Insufficient data</span></div>'))
        st.dataframe(pd.DataFrame([{'Observation':x['clip_id'],'Change status':readable(x['deviation_status']),'Sustained descriptors':', '.join(FEATURE_NAMES.get(f,f) for f in x['deviation_features']) or '—'} for x in rows]),hide_index=True,width='stretch')
        with st.expander('Reference statistics and method'):
            st.dataframe(pd.DataFrame([{'Descriptor':FEATURE_NAMES.get(k,k),'Count':v['count'],'Status':readable(v['status']),'Median':v.get('center'),'Robust scale':v.get('scale')} for k,v in r['baseline'].items()]),hide_index=True,width='stretch')
            st.caption('Fixed approved historical reference: minimum 10 observations per descriptor and nonzero robust scale. Three consecutive same-direction crossings at |z| ≥ 3.5 trigger a sustained-change alert; missing data resets persistence. Coefficients are not blink rates or mental-state measures.')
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
        csv_cols=['student_id','session_id','clip_id','window_start_sec','window_end_sec','valid_samples','risk_score','threshold_alert','review_rank','deviation_status']+[c for c in ('reason',*SIGNALS) if c in df]
        b.download_button('Download CSV summary',df[csv_cols].to_csv(index=False),'engageguard_observations.csv','text/csv',width='stretch')

render('<div class="eg-footer">Uncalibrated scores support instructor review only. Never use for grading, discipline or automated decisions.<br>EngageGuard &nbsp;·&nbsp; Instructor Studio &nbsp;·&nbsp; Local research prototype &nbsp;·&nbsp; Consent-based observation</div>')
