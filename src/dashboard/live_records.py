"""Read-only live-room view; fixed, explicitly approved in-room references only."""
from src.dashboard.review_queue import build_review_queue
from src.anomaly.robust_baseline import analyze_deviations

# Match the descriptors shown in Live Meeting (standalone eyeBlink* display is disabled).
RELATIVE_FEATURES = ('jawOpen', 'browInnerUp')


def summarize_room(doc, approved):
    rows=[dict(r) for r in doc['records']]
    q=build_review_queue(rows,fraction=.20)
    ranks={r['clip_id']:r['rank'] for r in q['selected']}
    for r in rows:r.update(review_rank=ranks.get(r['clip_id']),deviation_status='insufficient_data',deviation_features=[])
    summaries={}
    for instance in sorted({r['participant_instance'] for r in rows}):
        group=sorted((r for r in rows if r['participant_instance']==instance),key=lambda r:r['window_start_sec'])
        ref=approved.get((doc['room'],instance),{})
        ids=set(ref.get('ids',[]));cut=ref.get('cutoff',float('inf'))
        historical=[r['behavior'] for r in group if r['clip_id'] in ids and r['status']=='scored' and r['window_start_sec']<=cut][-30:]
        sequence=[];mapping=[];last=None
        for r in group:
            if r['clip_id'] in ids:r['deviation_status']='approved_reference'
            if r['window_start_sec']<=cut:continue
            # Cancellation, missing observations, gaps, and consent changes reset streaks.
            gap_cur = r.get('scheduled_start_sec', r['window_start_sec'])
            gap_prev = last.get('scheduled_start_sec', last['window_start_sec']) if last is not None else None
            if last is not None and (r['capture_epoch']!=last['capture_epoch'] or gap_cur-gap_prev>doc['interval_seconds']+2):
                sequence.append({});mapping.append(None)
            sequence.append(r['behavior'] if r['status']=='scored' else {});mapping.append(r);last=r
        out=analyze_deviations(historical,sequence,features=RELATIVE_FEATURES,window=30,min_observations=10,threshold=3.5,consecutive=3)
        for r,d in zip(mapping,out['steps']):
            if r is not None:r.update(deviation_status=d['status'],deviation_features=d['sustained_features'])
        summaries[instance]=dict(reference_count=len(historical),baseline=out['baseline'])
    return rows,q,summaries
