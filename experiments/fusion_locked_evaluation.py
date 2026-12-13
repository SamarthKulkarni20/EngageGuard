"""EngageGuard: frozen historical-test evaluation, not independent validation.
Run lock before extract-dino/extract-geometry/evaluate. No classifier fitting.
References: Saito & Rehmsmeier (2015), doi:10.1371/journal.pone.0118432;
Rutter (2000), doi:10.1016/S1076-6332(00)80381-5.
"""
import argparse, csv, hashlib, json, math
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
import numpy as np

ROOT=Path(r'D:\EngageGuardData\processed\daisee')
CACHE=Path(r'D:\EngageGuardData\cache')
RESULTS=Path('experiments/results')
NESTED=RESULTS/'fusion_nested_20261209_042035_105670'
GEO=RESULTS/'geometry_compare_20261208_172608_107414'
REL=RESULTS/'fusion_reliability_20261209_042521_372652'
LOCK=RESULTS/'locked_fusion_evaluation_v1'
FILES=[NESTED/'selected_model.joblib',NESTED/'selection.json',GEO/'dino_mean.joblib',GEO/'dino_mean.json',REL/'calibration_candidate.joblib',REL/'protocol.json',REL/'calibration_partition.npz',Path(__file__),*[Path('experiments')/f'{n}.py' for n in ('dino_experiments','geometry_experiments','feature_review_experiments_fixed','fusion_reliability','fusion_nested_selection')]]

def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def write(p,obj):
    t=p.with_suffix(p.suffix+'.tmp'); t.write_text(json.dumps(obj,indent=2,allow_nan=False),encoding='utf-8'); t.replace(p)

def audit():
    groups={}; ids={}; rows={}; expected={'train':5358,'validation':1429,'test':1784}
    for s in expected:
        with (ROOT/s/'manifest.csv').open(encoding='utf-8-sig',newline='') as f: data=list(csv.DictReader(f))
        g=set(); i=set()
        for r in data:
            p=PureWindowsPath(r['video_path']); stem=PureWindowsPath(r['clip_id']).stem; subject=p.parent.parent.name
            if len(subject)!=6 or not subject.isdigit() or p.stem!=stem or p.parent.name!=stem or not stem.startswith(subject) or r['clip_id'] in i: raise ValueError('Invalid manifest ID/subject')
            g.add(subject); i.add(r['clip_id'])
        if len(i)!=expected[s]: raise ValueError('Unexpected split size')
        groups[s]=g; ids[s]=i; rows[s]={'clips':len(i),'subjects':len(g)}
    for a,b in [('train','validation'),('train','test'),('validation','test')]:
        if groups[a]&groups[b] or ids[a]&ids[b]: raise ValueError(f'Split overlap: {a}/{b}')
    return rows

def fingerprints():
    return {str(p.resolve()):sha(p) for p in FILES+[ROOT/s/'manifest.csv' for s in ('train','validation','test')]}

def lock():
    if LOCK.exists(): raise FileExistsError(f'{LOCK} already exists; do not overwrite')
    sel=json.loads((NESTED/'selection.json').read_text()); dino=json.loads((GEO/'dino_mean.json').read_text()); cal=json.loads((REL/'protocol.json').read_text())
    if sel['selected']!='lr_C0.01' or not cal['positive_slope']: raise ValueError('Unexpected candidate')
    split=audit(); thresholds={'fusion_raw':sel['selected_oof_threshold'],'dino_raw':dino['locked']['engaged_threshold']}
    if any(not 0<=t<=1 for t in thresholds.values()): raise ValueError('Invalid threshold')
    protocol=dict(scope='historically examined DAiSEE test; not blind or independent',primary='full fusion raw AP; paired difference vs DINOv2',secondary='ROC-AUC, locked classification metrics, Brier/log loss/ECE10, top 20% review ranking',thresholds_engaged=thresholds,review_fraction=.2,tie_break='ascending original clip ID; fixed top floor(0.2*N), no labels used',calibrated_threshold=None,bootstrap=2000,seed=2026,split_audit=split,files=fingerprints(),no_test_tuning=True)
    LOCK.mkdir(parents=True); write(LOCK/'protocol.json',protocol); print(json.dumps({k:v for k,v in protocol.items() if k!='files'},indent=2))

def verified():
    p=json.loads((LOCK/'protocol.json').read_text()); now=fingerprints()
    if now!=p['files']: raise ValueError('Locked source/model/manifest hash changed; abort')
    if audit()!=p['split_audit']: raise ValueError('Split audit changed')
    return p

def test_rows():
    from experiments import geometry_experiments as g
    # Explicitly extend only this reader invocation; original training scripts untouched.
    old=g.SPLITS
    try:
        g.SPLITS=('test',); rows=g.rows_for(ROOT,'test')
    finally: g.SPLITS=old
    if len(rows)!=1784 or any(len(r['paths'])!=8 for r in rows): raise ValueError('Unexpected test frame counts')
    return rows

def topk(y,p,ids):
    k=math.floor(.2*len(y)); order=np.lexsort((np.asarray(ids),-np.asarray(p))); n=int(y[order[:k]].sum()); total=int(y.sum())
    return dict(flagged=k, true_risk=n, other=k-n, missed=total-n,recall=n/total,precision=n/k,random_expected=k*total/len(y),lift=(n/k)/(total/len(y)))

def extract_dino(threads):
    import torch
    from experiments import dino_experiments as d
    torch.set_num_threads(threads); d.extract_shards(test_rows(),CACHE/'dinov2_small_v1'/'test','test',d.encoder(),4)

def extract_geometry():
    from experiments import geometry_experiments as g
    rows=test_rows(); old=g.SPLITS
    try:
        g.SPLITS=('test',); g.run_extract(SimpleNamespace(mode='extract',geometry_cache=CACHE/'geometry_v1'),{'test':rows})
    finally: g.SPLITS=old

def evaluate(protocol,threads):
    import torch, joblib, sklearn
    from threadpoolctl import threadpool_limits
    from scipy.special import expit
    from experiments import dino_experiments as d, geometry_experiments as g
    from experiments.feature_review_experiments_fixed import features, at_threshold
    from experiments.fusion_reliability import metrics,cluster_bootstrap
    if (LOCK/'evaluation.json').exists(): raise FileExistsError('Evaluation already exists; do not rerun for model selection')
    if sklearn.__version__!='1.5.2': raise ValueError('Unexpected sklearn version')
    torch.set_num_threads(threads); rows=test_rows(); ids=np.array([r['id'] for r in rows]); groups=np.array([r['subject'] for r in rows]); y=np.array([r['label'] for r in rows]); risk=(y==0).astype(int)
    D=features(d.load_dino(rows,CACHE/'dinov2_small_v1'/'test','test'))['mean']; G,cov=g.load_geometry(rows,CACHE/'geometry_v1'/'test','test'); X=np.concatenate([D,G],axis=1)
    if X.shape!=(1784,408) or not np.isfinite(D).all() or np.isinf(G).any() or set(y)!={0,1}: raise ValueError('Invalid features or labels')
    full=joblib.load(NESTED/'selected_model.joblib'); control=joblib.load(GEO/'dino_mean.joblib'); bundle=joblib.load(REL/'calibration_candidate.joblib'); base=bundle['base']; cal=bundle['calibrator']
    if any(m.classes_.tolist()!=[0,1] for m in (full,control,base,cal)): raise ValueError('Class order mismatch')
    with threadpool_limits(limits=threads):
        z=-base.decision_function(X); scores={'fusion_raw':full.predict_proba(X)[:,0],'dino_raw':control.predict_proba(D)[:,0],'holdout_raw':expit(z),'holdout_calibrated':cal.predict_proba(z[:,None])[:,1],'calibration_prior':np.full(len(y),bundle['protocol']['calibration_risk']/bundle['protocol']['calibration_clips'])}
        results={k:dict(metrics=metrics(risk,p),review20=topk(risk,p,ids) if k!='calibration_prior' else None) for k,p in scores.items()}
        for k,t in protocol['thresholds_engaged'].items(): results[k]['locked_classification']=at_threshold(y,1-scores[k],t)
        paired=cluster_bootstrap(risk,groups,scores['fusion_raw'],scores['dino_raw'],protocol['bootstrap'])
    summary=dict(scope=protocol['scope'],clips=len(y),subjects=len(set(groups)),risk_clips=int(risk.sum()),risk_prevalence=float(risk.mean()),geometry_mean_coverage=float(cov.mean()),geometry_zero_coverage=int((cov==0).sum()),results=results,paired_subject_bootstrap=paired)
    np.savez_compressed(LOCK/'test_predictions.npz',clip_ids=ids,subjects=groups,labels=y,coverage=cov,**scores); write(LOCK/'evaluation.json',summary)
    for k,r in results.items(): print(k,json.dumps({**{a:b for a,b in r['metrics'].items() if a!='bins'},'review20':r['review20'],'locked':r.get('locked_classification')}))
    print('PAIRED BOOTSTRAP',json.dumps(paired)); print('Saved:',LOCK/'evaluation.json')

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['lock','extract-dino','extract-geometry','evaluate'],required=True); p.add_argument('--threads',type=int,default=4); a=p.parse_args()
    if a.mode=='lock': lock(); return
    protocol=verified()
    if a.mode=='extract-dino': extract_dino(a.threads)
    elif a.mode=='extract-geometry': extract_geometry()
    else: evaluate(protocol,a.threads)
if __name__=='__main__': main()
