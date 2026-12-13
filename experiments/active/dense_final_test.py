"""Frozen dense behavioural evaluation on historically inspected DAiSEE test.
No fitting, threshold tuning, uploads, or app edits. Run lock -> extract -> evaluate.
"""
import argparse, csv, hashlib, json, math, time
from pathlib import Path
import numpy as np
from experiments.active import dense_behavioral_pilot as dense
from experiments.active import behavioral_temporal_pilot as sparse
from experiments.active import behavioral_full_training as full
from experiments.active import dense_behavioral_validation as val

ROOT = sparse.ROOT
RUN = val.RUN
OUT = Path('experiments/results/dense_final_test_v1')
OLD = Path('experiments/results/locked_fusion_evaluation_v1')
VAL = Path('experiments/results/dense_behavioral_validation_20261209_132436_682941')
CACHE = ROOT/'cache'/'blendshapes_dense32_test_v1'
CKPT = RUN/'candidate.joblib'
EXPECTED = '7800f7114569f1b838136eae2ca7a715b57902a6fe5593ea9ab9efc303cbed5a'
QUOTAS = val.QUOTAS

def sha(p):
    with Path(p).open('rb') as f: return hashlib.file_digest(f, 'sha256').hexdigest()

def read(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def write(p, obj):
    p=Path(p); tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(obj,indent=2,allow_nan=False),encoding='utf-8'); tmp.replace(p)

def population():
    splits={}; expected={'train':(5358,247,69),'validation':(1429,166,19),'test':(1784,88,21)}
    for name, counts in expected.items():
        with (ROOT/'processed'/'daisee'/name/'manifest.csv').open(encoding='utf-8-sig',newline='') as f:
            rows=list(csv.DictReader(f))
        ids=np.array([r['clip_id'] for r in rows]); g=np.array([Path(r['video_path']).parent.parent.name for r in rows]); y=np.array([int(int(r['engagement'])<2) for r in rows]); paths=[Path(r['video_path']) for r in rows]
        if (len(ids),int(y.sum()),len(set(g)))!=counts or len(set(ids))!=len(ids) or any(int(r['engagement']) not in range(4) for r in rows):
            raise ValueError('Unexpected population: '+name)
        if any(p.stem!=Path(i).stem for i,p in zip(ids,paths)): raise ValueError('Clip/path mismatch: '+name)
        splits[name]=(ids,y,g,paths)
    for a,b in [('train','validation'),('train','test'),('validation','test')]:
        if set(splits[a][0])&set(splits[b][0]) or set(splits[a][2])&set(splits[b][2]): raise ValueError('Split overlap')
    ids,y,g,paths=splits['test']
    order=np.argsort(ids,kind='stable'); paths=[paths[i] for i in order]
    if not all(p.is_file() for p in paths): raise FileNotFoundError('Test video missing')
    return ids[order],y[order],g[order],paths,splits

def fingerprints():
    paths=[CKPT,RUN/'evaluation.json',RUN/'training_oof_predictions.npz',VAL/'evaluation.json',OLD/'test_predictions.npz',OLD/'evaluation.json',sparse.MODEL,val.TRAIN_CACHE/'complete.json',sparse.CACHE/'complete.json',Path(__file__),Path(dense.__file__),Path(sparse.__file__),Path(full.__file__),Path(val.__file__),Path('experiments/feature_review_experiments_fixed.py')]
    paths += [ROOT/'processed'/'daisee'/s/'manifest.csv' for s in ('train','validation','test')]
    return {str(p.resolve()):sha(p) for p in paths}

def protocol():
    if sha(CKPT)!=EXPECTED: raise ValueError('Checkpoint hash mismatch')
    r,t=val.locked_report(); v=read(VAL/'evaluation.json')
    if v['candidate_sha256_at_validation']!=EXPECTED or not np.isclose(t,v['thresholds_engaged']['dense_behavior'],rtol=0,atol=1e-12): raise ValueError('Prior validation mismatch')
    train=read(val.TRAIN_CACHE/'complete.json')
    if train['signature']!=r['cache_signature']: raise ValueError('Training signature mismatch')
    ids,y,g,paths,splits=population()
    with np.load(RUN/'training_oof_predictions.npz',allow_pickle=False) as o:
        a,b,c,_=splits['train']; ix={str(x):i for i,x in enumerate(a)}; oi=o['clip_ids']
        if len(oi)!=5358 or len(set(oi))!=5358 or set(oi)!=set(a) or set(oi)!=set(train['clip_ids']): raise ValueError('Training ID mismatch')
        order=[ix[x] for x in oi]
        if not np.array_equal(o['labels_risk'],b[order]) or not np.array_equal(o['subjects'],c[order]): raise ValueError('Training labels/subjects mismatch')
    return {'scope':'historically inspected official DAiSEE test; not blind or independent confirmation', 'selection':'dense_behavior chosen from development ranking before this evaluation; validation advancement failed', 'candidate_sha256':EXPECTED,'engaged_threshold':t,'historical_fusion_engaged_threshold':float(v['thresholds_engaged']['baseline']), 'review_budget':'floor(0.20*N), ties ascending clip ID', 'bootstrap_replicates':1000,'bootstrap_seed':2026,'quota_targets':QUOTAS,'files':fingerprints()}

def verify():
    p=read(OUT/'protocol.json')
    if p!=protocol(): raise ValueError('Frozen protocol or source changed; abort')
    return p

def metric(y,p,t):
    d=full.metrics(y,p,t)
    c=d['confusion']; d['accuracy']=(c['tp']+c['tn'])/len(y)
    d['review_budget_count']=int(.2*len(y)); d['review_budget_true_risk']=int(round(d['budget20_recall']*y.sum()))
    return d

def bootstrap(y,g,p,b,t,bt,n=1000):
    # Paired cluster resampling, not retraining; skip single-class resamples.
    rng=np.random.default_rng(2026); groups=np.unique(g); ix=[np.flatnonzero(g==s) for s in groups]
    keys=['AP','ROC_AUC','BA','macro_F1','recall','precision','budget20_recall']; vals={k:[] for k in keys}
    for _ in range(n):
        j=np.sort(np.concatenate([ix[i] for i in rng.integers(0,len(ix),len(ix))]),kind='stable')
        if len(np.unique(y[j]))<2: continue
        a=metric(y[j],p[j],t); c=metric(y[j],b[j],bt)
        for k in keys: vals[k].append([a[k],c[k],a[k]-c[k]])
    if not vals['AP']: raise ValueError('No valid bootstrap samples')
    return {'method':'paired subject bootstrap; conditional on frozen predictions; percentile intervals', 'valid_replicates':len(vals['AP']), '95CI':{k:{name:np.quantile(np.array(v)[:,i],[.025,.975]).tolist() for i,name in enumerate(['dense','historical_fusion','dense_minus_fusion'])} for k,v in vals.items()}}

def evaluate(p):
    import joblib, sklearn
    from threadpoolctl import threadpool_limits
    if sklearn.__version__!='1.5.2': raise ValueError('Expected sklearn 1.5.2')
    if (OUT/'evaluation.json').exists(): raise FileExistsError('Final evaluation already completed; do not rerun for selection')
    ids,y,g,paths,_=population(); dense.CACHE=CACHE
    seq,marker=dense.dense_sequences(ids,paths)
    train=read(val.TRAIN_CACHE/'complete.json')
    if marker['signature']!=train['signature'] or marker['names']!=train['names']: raise ValueError('Test feature schema mismatch')
    X=sparse.summarize(seq)
    if X.shape!=(1784,156) or np.isinf(X).any(): raise ValueError('Invalid test summaries')
    with np.load(OLD/'test_predictions.npz',allow_pickle=False) as z:
        ix={str(i):k for k,i in enumerate(z['clip_ids'])}
        if len(ix)!=1784 or set(ix)!=set(ids): raise ValueError('Historical test ID mismatch')
        j=[ix[i] for i in ids]
        if not np.array_equal(1-z['labels'][j],y) or not np.array_equal(z['subjects'][j],g): raise ValueError('Historical prediction alignment failed')
        b=z['fusion_raw'][j]
    t=p['engaged_threshold']; bt=p['historical_fusion_engaged_threshold']
    with threadpool_limits(limits=4):
        model=joblib.load(CKPT) # trusted local checkpoint only
        if model.n_features_in_!=156: raise ValueError('Wrong model dimensions')
        scores=full.risk_scores(model,X); a=metric(y,scores,t); old=metric(y,b,bt)
        if not np.isclose(old['AP'],.141285,atol=1e-6) or old['confusion']!={'tp':18,'fp':83,'fn':70,'tn':1613}: raise ValueError('Historical baseline reproduction failed')
        ci=bootstrap(y,g,scores,b,t,bt,p['bootstrap_replicates'])
    verify()
    passed={k:bool(a[k]>=v) for k,v in QUOTAS.items()}
    report={'scope':p['scope'],'selection':p['selection'],'candidate_sha256':sha(CKPT),'n':len(y),'subjects':len(set(g)),'risk':int(y.sum()),'majority_accuracy':float(1-y.mean()),'feature_coverage':marker['coverage'],'clips_below_24_valid_frames':int((np.isfinite(seq).all(2).sum(1)<24).sum()),'decode_audit':marker.get('decode_audit'),'metrics':{'dense_behavior':a,'historical_fusion':old},'bootstrap':ci,'quota_targets':QUOTAS,'quota_pass':passed,'quota_count':sum(passed.values()),'fit_or_threshold_tuning':False,'no_uploads':True}
    np.savez_compressed(OUT/'test_predictions.npz',clip_ids=ids,labels_risk=y,subjects=g,dense_behavior=scores,historical_fusion=b)
    write(OUT/'evaluation.json',report); print(json.dumps(report,indent=2)); print('Saved:',OUT,'No fitting, threshold changes, uploads or app changes.')

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['lock','extract','evaluate'],required=True); p.add_argument('--max-minutes',type=float,default=25); a=p.parse_args()
    if not math.isfinite(a.max_minutes) or a.max_minutes<=0: p.error('Positive finite cap required')
    if a.mode=='lock':
        pr=protocol(); OUT.mkdir(parents=True,exist_ok=True)
        if (OUT/'protocol.json').exists(): verify(); print('Existing frozen protocol verified'); return
        write(OUT/'protocol.json',pr); print('Frozen protocol:',OUT/'protocol.json'); return
    pr=verify()
    if (OUT/'evaluation.json').exists(): raise FileExistsError('Final evaluation already completed')
    if a.mode=='extract':
        ids,y,g,paths,_=population(); dense.CACHE=CACHE
        if not dense.extract(ids,paths,a.max_minutes): raise SystemExit(2)
    else: evaluate(pr)

if __name__=='__main__': main()
