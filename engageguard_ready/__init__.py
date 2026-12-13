"""UI-only theme and concise setup hints."""
from pathlib import Path
from html import escape
import streamlit as st

def apply():
    st.html('<style>'+Path(__file__).with_name('ready.css').read_text(encoding='utf-8')+'</style>')


def markup(value):
    st.markdown(value.replace('\n', ''), unsafe_allow_html=True)


def navigation():
    markup('''<div class="eg-brand"><svg width="32" height="36" viewBox="0 0 40 44" aria-hidden="true">
    <path fill="#305947" d="M20 1 38 8v12Q37 35 20 43 3 35 2 20V8Z"/>
    <path fill="none" stroke="white" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" d="M8 21h6l4-9 5 17 3-8h6"/></svg>
    <div>EngageGuard<small>Instructor Studio</small></div></div>''')
    st.page_link('pages/Meetings.py', label='Meetings', icon=':material/groups:')
    st.page_link('app_final.py', label='Session analytics', icon=':material/space_dashboard:')
    st.page_link('pages/Observed_Sessions.py', label='Observed sessions', icon=':material/history:')
    st.page_link('pages/Live_Meeting.py', label='Live analytics', icon=':material/videocam:')


def title(name, description):
    st.html(f'<div class="eg-heading"><div class="eg-local">Local processing</div>'
            f'<h1>{escape(name)}</h1><p>{escape(description)}</p></div>')


def notice(label, detail):
    markup(f'''<div class="eg-notice"><svg width="18" height="18" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7v2"/></svg>
    <div><strong>{escape(label)}</strong> {escape(detail)}</div></div>''')


def tabs(last):
    return ['Overview', 'Review queue', 'Observations', 'Behaviour changes', last]


def readiness(student,session,used,is_video,path,consent,mode,interval,windows,camera):
    missing=[]
    if not student or not session or (student,session) in used: missing.append('unique participant / session IDs')
    if is_video:
        try: exists=bool(path and Path(path.strip().strip('"')).is_file())
        except (OSError,ValueError): exists=False
        if not exists: missing.append('local video file')
    if not consent: missing.append('observation permission')
    if missing: st.caption('Setup needed: '+', '.join(missing)+'.')
    else: st.caption('Setup ready · media and runtime checked during capture.')
