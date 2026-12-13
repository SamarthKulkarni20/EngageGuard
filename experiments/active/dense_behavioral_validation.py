"""Locked exploratory validation of the selected 32-frame behavioural model."""
import argparse
import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from experiments.active import dense_behavioral_pilot as dense
from experiments.active import behavioral_temporal_pilot as sparse
from experiments.active import behavioral_full_training as full
from experiments.active import behavioral_validation as prior

RUN = Path('experiments/results/dense_behavioral_full_20261209_130603_175567')
PREVIOUS = Path('experiments/results/behavioral_validation_20261209_103108_717619')
TRAIN_CACHE = sparse.ROOT/'cache'/'blendshapes_dense32_full_train_v1'
CACHE = sparse.ROOT/'cache'/'blendshapes_dense32_validation_v1'
QUOTAS = {'BA':.70,'macro_F1':.70,'recall':.65,'precision':.40,'ROC_AUC':.80,'budget20_recall':.60}

def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))

def population():
    _,ids,y,g = prior.population()
    with (sparse.ROOT/'processed'/'daisee'/'validation'/'manifest.csv').open(encoding='utf-8-sig',newline='') as f:
        rows = list(csv.DictReader(f))
    by = {r['clip_id']:r for r in rows}
    if len(rows)!=1429 or len(by)!=1429 or set(by)!=set(ids):
        raise ValueError('Validation manifest ID mismatch')
    paths=[]
    for i,label,subject in zip(ids,y,g):
        r=by[i]; p=Path(r['video_path'])
        if int(int(r['engagement'])<2)!=label or p.parent.parent.name!=subject or not p.is_file():
            raise ValueError(f'Validation source mismatch: {i}')
        paths.append(p)
    return ids,y,g,paths

def locked_report():
    r=read_json(RUN/'evaluation.json')
    if r['selected']!='dense_behavior' or not r['summary']['dense_behavior']['advance'] or r['candidate_input']!='blendshapes' or r['validation_accessed'] or r['test_accessed'] or r['frames_per_clip']!=32:
        raise ValueError('Unexpected candidate selection')
    t=float(r['candidate_engaged_threshold'])
    if not math.isfinite(t) or not 0<=t<=np.nextafter(1.,np.inf):
        raise ValueError('Invalid locked threshold')
    return r,t

def compare(ids,y,g,paths):
    import joblib
    from threadpoolctl import threadpool_limits
    r,t=locked_report()
    train=read_json(TRAIN_CACHE/'complete.json')
    val=read_json(CACHE/'complete.json')
    if train['signature']!=r['cache_signature'] or train['signature']!=val['signature'] or train['names']!=val['names'] or val['clip_ids']!=ids.tolist():
        raise ValueError('Training/validation cache provenance mismatch')
    with np.load(RUN/'training_oof_predictions.npz',allow_pickle=False) as oof:
        if len(oof['clip_ids'])!=5358 or len(set(oof['clip_ids']))!=5358 or set(oof['clip_ids'])!=set(train['clip_ids']) or set(oof['clip_ids'])&set(ids) or set(oof['subjects'])&set(g) or int(oof['labels_risk'].sum())!=247:
            raise ValueError('Training/validation separation failure')
        if not np.isclose(full.threshold(oof['labels_risk'],oof['dense_behavior']),t,rtol=0,atol=1e-12):
            raise ValueError('Saved threshold does not match training OOF predictions')
    prev=read_json(PREVIOUS/'evaluation.json')
    if prev['fit_or_threshold_tuning'] or prev['test_accessed']:
        raise ValueError('Unexpected earlier validation protocol')
    with np.load(PREVIOUS/'validation_predictions.npz',allow_pickle=False) as p:
        idx={str(v):i for i,v in enumerate(p['clip_ids'])}
        if len(idx)!=1429 or set(idx)!=set(ids): raise ValueError('Previous prediction ID mismatch')
        order=[idx[i] for i in ids]
        if not np.array_equal(p['labels_risk'][order],y) or not np.array_equal(p['subjects'][order],g):
            raise ValueError('Previous prediction label/subject mismatch')
        scores={'baseline':p['baseline'][order], 'sparse_fusion':p['candidate'][order]}
    thresholds={'baseline':prev['thresholds_engaged']['baseline'],'sparse_fusion':prev['thresholds_engaged']['candidate'],'dense_behavior':t}
    checkpoint=RUN/'candidate.joblib'; digest=prior.sha(checkpoint)
    seq,_=dense.dense_sequences(ids,paths)
    X=sparse.summarize(seq)
    if X.shape!=(1429,156) or np.isinf(X).any(): raise ValueError('Feature schema mismatch')
    with threadpool_limits(limits=4):
        model=joblib.load(checkpoint) # trusted locally trained checkpoint
        if model.n_features_in_!=156: raise ValueError('Wrong candidate input dimension')
        scores['dense_behavior']=full.risk_scores(model,X)
        if not all(np.isfinite(p).all() and np.all((p>=0)&(p<=1)) for p in scores.values()): raise ValueError('Invalid prediction values')
        metrics={k:full.metrics(y,p,thresholds[k]) for k,p in scores.items()}
    if prior.sha(checkpoint)!=digest: raise ValueError('Candidate changed during validation')
    for name,old in [('baseline','baseline'),('sparse_fusion','candidate')]:
        for key in ('AP','ROC_AUC','BA','macro_F1','recall','precision','budget20_recall'):
            if not np.isclose(metrics[name][key],prev['metrics'][old][key],rtol=0,atol=1e-10): raise ValueError('Earlier validation comparison not reproduced')
    candidate=metrics['dense_behavior']; passed={k:bool(candidate[k]>=v) for k,v in QUOTAS.items()}
    out=Path('experiments/results')/('dense_behavioral_validation_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f'))
    out.mkdir(parents=True,exist_ok=False)
    report={'scope':'previously inspected official validation; exploratory, not independent confirmation', 'candidate_run':str(RUN),'previous_validation':str(PREVIOUS),'candidate_sha256_at_validation':digest,'thresholds_engaged':thresholds,'fit_or_threshold_tuning':False,'test_accessed':False,'coverage':val['coverage'],'decode_audit':val.get('decode_audit'),'metrics':metrics,'changes_vs_baseline':prior.gate(candidate,metrics['baseline']),'changes_vs_sparse_fusion':prior.gate(candidate,metrics['sparse_fusion']),'quota_targets':QUOTAS,'quota_pass':passed,'quota_count':sum(passed.values())}
    (out/'evaluation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    np.savez_compressed(out/'validation_predictions.npz',clip_ids=ids,labels_risk=y,subjects=g,**scores)
    print(json.dumps(report,indent=2)); print('Saved:',out,'\nNo test access, fitting, threshold changes, uploads or app changes.')

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',required=True,choices=['extract','compare']); p.add_argument('--max-minutes',type=float,default=20); a=p.parse_args()
    if not math.isfinite(a.max_minutes) or a.max_minutes<=0: p.error('Positive finite cap required')
    locked_report(); ids,y,g,paths=population(); dense.CACHE=CACHE
    if a.mode=='extract':
        if not dense.extract(ids,paths,a.max_minutes): raise SystemExit(2)
    else: compare(ids,y,g,paths)

if __name__=='__main__': main()
