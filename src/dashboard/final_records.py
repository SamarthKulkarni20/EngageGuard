"""Separate risk ranking and reference-relative changes; no automatic baselines."""
from src.dashboard.review_queue import build_review_queue
from src.anomaly.robust_baseline import analyze_deviations
FEATURES = ('eyeBlinkLeft','eyeBlinkRight','jawOpen','browInnerUp')


def attach_review(records, *, student, session, history=None):
    if not student.strip() or not session.strip(): raise ValueError('Student and session IDs required')
    history=list(history or [])
    if any(r['student_id']!=student or r['session_id']==session for r in history):
        raise ValueError('Use approved earlier sessions from the same student only')
    rows=[dict(r,clip_id=f'{session}:{i:04}',student_id=student,session_id=session) for i,r in enumerate(records)]
    h=[r['behavior'] for r in history][-30:]
    result=analyze_deviations(h,[r['behavior'] for r in rows],features=FEATURES,window=30,min_observations=10,threshold=3.5,consecutive=3)
    queue=build_review_queue(rows,fraction=.20)
    ranks={r['clip_id']:r['rank'] for r in queue['selected']}
    for r,d in zip(rows,result['steps']):
        r.update(review_rank=ranks.get(r['clip_id']),deviation_status=d['status'],deviation_features=d['sustained_features'],deviation_scores=d['scores'])
    return rows,queue,result['baseline']
