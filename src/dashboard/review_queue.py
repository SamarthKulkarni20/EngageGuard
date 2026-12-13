"""Capacity-limited ranking of clips, using uncalibrated model scores only."""
from math import floor, isfinite


def build_review_queue(records, *, fraction=0.20):
    """Records: unique clip_id strings and risk_score in [0,1] or None.

    One comparable model/version per batch. Cap uses all batch records, not
    just valid scores. Missing scores are reported separately, never low risk.
    Stable clip ID tie-break; no claims of calibrated probabilities.
    """
    if not isinstance(fraction, (int,float)) or not isfinite(fraction) or not 0 <= fraction <= 1:
        raise ValueError('fraction must be in [0, 1]')
    records = list(records)
    seen, valid, unavailable = set(), [], []
    for row in records:
        clip = row['clip_id']
        if not isinstance(clip,str) or not clip.strip() or clip in seen:
            raise ValueError('clip_id must be a unique nonempty string')
        seen.add(clip)
        score = row.get('risk_score')
        if score is None:
            unavailable.append(clip)
            continue
        if isinstance(score,bool) or not isinstance(score,(int,float)) or not isfinite(score) or not 0 <= score <= 1:
            raise ValueError(f'Invalid risk score for {clip}')
        valid.append({'clip_id':clip, 'risk_score':float(score)})
    valid.sort(key=lambda x: (-x['risk_score'], x['clip_id']))
    cap = floor(len(records)*fraction)
    selected = valid[:cap]
    return {'total':len(records), 'capacity':cap, 'selected_count':len(selected),
            'selected':[dict(row, rank=i+1) for i,row in enumerate(selected)],
            'not_selected_count':len(valid)-len(selected), 'unavailable_clip_ids':sorted(unavailable),
            'score_is_calibrated':False,
            'interpretation':'Review priority only; not selected does not imply engaged or safe.'}
