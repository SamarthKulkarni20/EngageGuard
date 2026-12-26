"""Shared Studio layout, safe text and compact summaries."""
from datetime import datetime
from pathlib import Path
from html import escape
import streamlit as st

LOGO = '<svg width="36" height="36" viewBox="0 0 36 36" aria-hidden="true"><rect width="36" height="36" rx="10" fill="#5146d9"/><path fill="#fff" d="M6 10 17 14V28L6 23Z"/><path fill="#79ede0" d="M30 10 19 14V28L30 23Z"/><path fill="#fff" d="M18 5l8 3-8 3-8-3z"/></svg>'


def apply():
    st.html('<style>' + Path(__file__).with_name('ready.css').read_text(encoding='utf-8') + '</style>')


def navigation():
    st.markdown(f'<div class="eg-brand">{LOGO}<div>EngageGuard<small>Instructor Studio</small></div></div>', unsafe_allow_html=True)
    for page, label, icon in [
        ('pages/Meetings.py', 'Meetings', 'video_call'),
        ('pages/Live_Meeting.py', 'Live analytics', 'monitoring'),
        ('pages/Observed_Sessions.py', 'Session history', 'history'),
        ('app_final.py', 'Local analysis', 'video_library'),
    ]:
        st.page_link(page, label=label, icon=f':material/{icon}:')
    st.divider()
    with st.expander('Privacy & review', icon=':material/shield:'):
        st.caption('Invite consenting adults only. Students choose what to share and can withdraw at any time. Earlier records remain on this computer until deleted.')
        st.caption('Scores are uncalibrated. No indicator establishes attention or intent. Never use these records for grading or discipline.')


def _ribbon():
    # Non-data illustration, kept separate from the measurement charts.
    strands = ''.join(
        f'<path d="M0 {121+i*2} C145 {120-i*5} 178 {-75+i*13} 336 {64+i*4} S516 {118-i*8} 640 {14-i*3}"/>'
        for i in range(17))
    return ('<svg class="eg-ribbon" viewBox="0 0 620 140" preserveAspectRatio="none" aria-hidden="true">'
            f'<g fill="none" stroke="currentColor" stroke-width="1">{strands}</g>'
            '<path class="eg-strand" fill="none" stroke="#b4fff5" stroke-width="2" '
            'd="M0 121 C145 120 178 -75 336 64 S516 118 640 14"/></svg>')


WELCOME_ART = '<svg class="eg-hello" viewBox="0 0 210 100" aria-hidden="true"><path fill="#ffdc80" d="m24 20 4 10 10 4-10 4-4 10-4-10-10-4 10-4z"/><path fill="#a5fff3" d="m185 49 4 12 12 4-12 4-4 12-4-12-12-4 12-4z"/><circle cx="151" cy="89" r="3" fill="#fff2c4"/><g transform="rotate(-10 84 56)"><path fill="#ffae85" d="m105 49 23-12q5-2 5 4v34q0 5-5 3l-23-14z"/><rect x="45" y="32" width="66" height="52" rx="15" fill="#302479" opacity=".3"/><rect x="45" y="28" width="66" height="52" rx="15" fill="#ffdd8f"/><path d="M66 48v5m24-5v5m-19 7q7 8 14 0" fill="none" stroke="#48306c" stroke-width="3.5" stroke-linecap="round"/><path d="M55 55h6m34 0h6" fill="none" stroke="#ff986c" stroke-width="4" stroke-linecap="round"/></g><g transform="rotate(9 139 26)"><path fill="#88f8db" d="M126 6h29a15 15 0 0 1 15 15v7a15 15 0 0 1-15 15h-20l-13 9v-9a15 15 0 0 1-11-15v-7a15 15 0 0 1 15-15z"/><g fill="#244279"><circle cx="128" cy="25" r="3"/><circle cx="140" cy="25" r="3"/><circle cx="152" cy="25" r="3"/></g></g><path d="m49 19-5-6m17 3-1-9m-32 62-8 5" stroke="#fff" stroke-width="3" stroke-linecap="round" fill="none"/></svg>'


def title(name, description='', status='', tone=''):
    tag = badge(status, tone) if status else ''
    sub = f'<p class="eg-sub">{escape(description)}</p>' if description else ''
    art = WELCOME_ART if name == "Meetings" and status not in ("In progress", "Ending", "Starting") else ""
    st.markdown(f'<div class="eg-heading">{_ribbon()}{art}<div><h1>{escape(name)}</h1>{sub}</div>{tag}</div>',
                unsafe_allow_html=True)


def badge(label, tone=''):
    return f'<span class="eg-label {tone}">{escape(str(label))}</span>'


def notice(label, detail):
    st.html(f'<div class="eg-notice"><strong>{escape(label)}</strong> {escape(detail)}</div>')


_SYMBOLS = {
    'clock': 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 6v6l4 2',
    'people': 'M13 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0M2 20a7 6 0 0 1 14 0M17 5a4 4 0 0 1 0 7m1 3q4 1 4 5',
    'check': 'M12 2l9 4v5q0 7-9 11-9-4-9-11V6zM8 12l3 3 5-6',
    'pulse': 'M2 12h5l3-8 4 16 3-8h5',
    'review': 'M5 22V3m0 1q4-3 8 0t8 0v11q-4 3-8 0t-8 0',
    'bell': 'M4 17h16l-2-4V9a6 6 0 0 0-12 0v4zM10 20q2 3 4 0',
}


def metrics(items):
    symbols = {
        'Time left':'clock', 'Duration':'clock', 'Last window end':'clock',
        'Present':'people', 'Last present':'people', 'Participants seen':'people',
        'Permission granted':'check', 'Scored':'check', 'Latest review cues':'review',
        'Review queue':'review', 'Open Guard reports':'bell', 'Unavailable':'bell',
    }
    cells = []
    for label, value in items:
        icon = _SYMBOLS[symbols.get(label, 'pulse')]
        cells.append(f'<div><svg aria-hidden="true" width="32" height="32" viewBox="0 0 24 24">'
                     f'<path d="{icon}"/></svg><span>{escape(label)}</span>'
                     f'<strong>{escape(str(value))}</strong></div>')
    st.markdown(f'<div class="eg-metrics">{"".join(cells)}</div>', unsafe_allow_html=True)


def stamp(value):
    try:
        return datetime.fromisoformat(value).astimezone().strftime('%d %b %Y · %H:%M:%S')
    except (TypeError, ValueError):
        return 'Time unavailable'


def session_label(doc):
    return stamp(doc.get('started_at'))


def tabs(last):
    return ['Overview', 'Review queue', 'Observations', 'Behaviour changes', last]
