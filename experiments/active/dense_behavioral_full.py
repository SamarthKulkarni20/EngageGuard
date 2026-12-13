"""Extend the successful 32-frame pilot to the original training distribution.
Reuse existing extractors and fixed fold evaluation. No validation/test or uploads.
Run from EngageGuard with the existing environments.
"""
import argparse
import json
import math
import shutil
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from experiments.active import dense_behavioral_pilot as dense
from experiments.active import behavioral_full_training as full
from experiments.active import behavioral_temporal_pilot as sparse

PILOT_CACHE = dense.CACHE
CACHE = sparse.ROOT / 'cache' / 'blendshapes_dense32_full_train_v1'
PREVIOUS = Path('experiments/results/behavioral_full_train_20261209_101752_938741/evaluation.json')
DENSE_EXPECTED = {
    'dense_behavior': [.5767660406812262, .4516917547762581, .6482690435237244],
    'dense_fusion': [.5680956369402518, .4451105265303182, .5020717173698687],
}


def population():
    from experiments.video_encoder_pilot import dataset
    raw, ids, y, g, f, sel = dataset()
    rows, ids2, y2, g2, f2, sel2 = full.population()
    if not all(np.array_equal(a,b) for a,b in zip((ids,y,g,f,sel),(ids2,y2,g2,f2,sel2))):
        raise ValueError('Population mismatch')
    paths = [Path(r['video_path']) for r in raw]
    if not all(p.is_file() for p in paths):
        raise FileNotFoundError('Missing training source video')
    return rows, ids, y, g, f, sel, paths


def seed(ids, sel, paths):
    digest,names,_ = dense.schema()
    marker = json.loads((PILOT_CACHE/'complete.json').read_text(encoding='utf-8'))
    sig=marker['signature']
    if marker['clip_ids']!=ids[sel].tolist() or marker['names']!=names.tolist() or not sig.startswith(digest+':') or not sig.endswith(':'+dense.PROTOCOL):
        raise ValueError('Pilot cache provenance mismatch')
    CACHE.mkdir(parents=True,exist_ok=True)
    for i in sel:
        p,meta=dense.source_key(ids[i],paths[i],sig)
        dense.read_record(p,meta,names)
        target=CACHE/p.name
        if target.exists():
            dense.read_record(target,meta,names)
        else:
            tmp=target.with_suffix('.seed.tmp')
            shutil.copy2(p,tmp); tmp.replace(target)
    print(f'Verified and reused {len(sel)} pilot cache records',flush=True)


def compare(rows,ids,y,g,f,sel,paths):
    import torch, joblib
    from sklearn.metrics import average_precision_score
    from threadpoolctl import threadpool_limits
    from experiments.video_encoder_pilot import control_features
    torch.set_num_threads(4)
    dense.CACHE=CACHE
    z,marker=dense.dense_sequences(ids,paths)
    d=sparse.summarize(z); del z
    original=sparse.CACHE
    try:
        sparse.CACHE=full.FULL_CACHE
        old,_=sparse.sequences(rows)
        b=sparse.summarize(old); del old
    finally:
        sparse.CACHE=original
    a=control_features(ids)
    assert a.shape==(5358,408) and b.shape==d.shape==(5358,156)
    data={'control':a,'sparse_behavior':b,'sparse_fusion':np.c_[a,b], 'dense_behavior':d,'dense_fusion':np.c_[a,d]}
    # Verify the exact successful enriched pilot before extending it.
    kinds={'dense_behavior':'blendshapes','dense_fusion':'control_plus_blendshapes'}
    with threadpool_limits(limits=4):
        for name,kind in kinds.items():
            got=[]
            for k in range(3):
                t=sel[f[sel]!=k]; h=sel[f[sel]==k]
                m=full.build(kind); m.fit(data[name][t],1-y[t])
                got.append(average_precision_score(y[h],full.risk_scores(m,data[name][h])))
            if not np.allclose(got,DENSE_EXPECTED[name],rtol=0,atol=1e-6):
                raise ValueError(f'Dense pilot reproduction failed: {name} {got}')
    print('Both dense enriched pilots reproduced.',flush=True)
    previous=json.loads(PREVIOUS.read_text(encoding='utf-8'))
    # Reuse evaluator; replace its enriched AP assertions with full-distribution assertions.
    dense.EXPECTED={n:[r['AP'] for r in previous['results'][old_name]] for n,old_name in [('control','control'),('sparse_behavior','blendshapes'),('sparse_fusion','control_plus_blendshapes')]}
    results,preds=dense.evaluate(data,y,g,f)
    summary=dense.summarize(results)
    eligible=[n for n in kinds if summary[n]['advance']]
    chosen=max(eligible,key=lambda n:summary[n]['mean_AP']) if eligible else None
    out=Path('experiments/results')/('dense_behavioral_full_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f'))
    out.mkdir(parents=True,exist_ok=False)
    report={'scope':'full original training distribution; reused development folds, exploratory', 'n':len(y), 'minority':int(y.sum()), 'subjects':len(set(g)), 'sampling':dense.PROTOCOL,'frames_per_clip':dense.N,'cache_signature':marker['signature'],'coverage':marker['coverage'],'validation_accessed':False,'test_accessed':False,'threshold_protocol':'inner subject-grouped OOF macro-F1', 'gate':'same as dense pilot: matched sparse AP gain >=3pp, budget20 recall gain >=5pp, BA gain >=-2pp, wins >=2/3, worst AP delta >=-2pp, beats best sparse mean AP','summary':summary,'results':results,'selected':chosen}
    np.savez_compressed(out/'training_oof_predictions.npz',clip_ids=ids,labels_risk=y,subjects=g,fold=f,**preds)
    if chosen:
        with threadpool_limits(limits=4):
            model=full.build(kinds[chosen]); model.fit(data[chosen],1-y)
        joblib.dump(model,out/'candidate.joblib')
        report['candidate_engaged_threshold']=full.threshold(y,preds[chosen])
        report['candidate_input']=kinds[chosen]
    (out/'evaluation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2)); print('Selected:',chosen,'\nSaved:',out,'\nNo validation/test access. No uploads or app changes.',flush=True)


def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',required=True,choices=['extract','compare']); p.add_argument('--max-minutes',type=float,default=55); a=p.parse_args()
    if not math.isfinite(a.max_minutes) or a.max_minutes<=0: p.error('Positive finite cap required')
    rows,ids,y,g,f,sel,paths=population()
    if a.mode=='extract':
        seed(ids,sel,paths); dense.CACHE=CACHE
        if not dense.extract(ids,paths,a.max_minutes): raise SystemExit(2)
    else:
        compare(rows,ids,y,g,f,sel,paths)

if __name__=='__main__': main()
