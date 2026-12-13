"""Train-only runtime parity and latency smoke test; no fitting or test access."""
import csv
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
from src.models import dense_runtime as rt


def main():
    cfg=rt.configuration(); model=rt.load_predictor()
    cache=rt.DATA/'cache/blendshapes_dense32_full_train_v1'
    marker=json.loads((cache/'complete.json').read_text(encoding='utf-8-sig'))
    with (rt.DATA/'processed/daisee/train/manifest.csv').open(encoding='utf-8-sig',newline='') as f:
        rows=sorted(csv.DictReader(f),key=lambda r:r['clip_id'])
    if len(rows)!=5358 or set(r['clip_id'] for r in rows)!=set(marker['clip_ids']): raise ValueError('Training manifest mismatch')
    # Deterministic, spread across sorted clip IDs; not a performance sample.
    selected=[rows[i] for i in np.linspace(0,len(rows)-1,8,dtype=int)]
    records=[]; comparisons=[]
    for row in selected:
        path=Path(row['video_path']); stat=path.stat()
        meta=json.dumps([row['clip_id'],str(path),stat.st_size,stat.st_mtime_ns,marker['signature']],sort_keys=True)
        with np.load(cache/(hashlib.sha256(meta.encode()).hexdigest()+'.npz'),allow_pickle=False) as z:
            if str(z['meta'].item())!=meta or z['names'].tolist()!=cfg['names']: raise ValueError('Cache provenance mismatch')
            expected=rt.score_sequence(model,z['x'],cfg['names'])
        r=rt.observe(source='video',path=path,mode='clip',windows=1)
        actual=r['records'][0]; a,b=actual['risk_score'],expected['risk_score']
        delta=abs(a-b) if a is not None and b is not None else None
        match=(actual['valid_samples']==expected['valid_samples'] and actual['threshold_alert']==expected['threshold_alert'] and ((a is None and b is None) or (delta is not None and delta<=1e-6)))
        item=dict(clip_id=row['clip_id'],valid_samples=actual['valid_samples'],expected_valid=expected['valid_samples'],score_delta=delta,parity=match,wall_seconds=r['wall_seconds'],processing_seconds=actual['processing_seconds'],worker_peak_rss_mib=r['worker_peak_rss_mib'])
        comparisons.append(item); records.append(actual); print(json.dumps(item),flush=True)
    # Queue check over independent clips only; not a simulated longitudinal student history.
    from src.dashboard.review_queue import build_review_queue
    q=build_review_queue([{'clip_id':r['clip_id'],'risk_score':a['risk_score']} for r,a in zip(selected,records)])
    times=[r['wall_seconds'] for r in comparisons]
    report={'scope':'8 deterministic training clips; runtime parity and latency only, not accuracy or independent confirmation','checkpoint_sha256':rt.CHECKPOINT_SHA,'clips':comparisons,'parity_pass':all(r['parity'] for r in comparisons),'scored':sum(r['risk_score'] is not None for r in records),'wall_median_seconds':float(np.median(times)),'wall_max_seconds':max(times),'processing_median_seconds':float(np.median([r['processing_seconds'] for r in comparisons])),'worker_peak_rss_max_mib':max((r['worker_peak_rss_mib'] for r in comparisons if r['worker_peak_rss_mib'] is not None), default=None),'queue_capacity':q['capacity'],'queue_selected':q['selected_count'],'test_accessed':False,'trained':False}
    out=rt.PROJECT/'outputs'/('dense_runtime_smoke_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.json')
    out.parent.mkdir(exist_ok=True); out.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps(report,indent=2)); print('Saved:',out)
    if not report['parity_pass']: raise SystemExit(2)

if __name__=='__main__': main()
