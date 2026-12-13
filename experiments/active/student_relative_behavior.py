"""Phase 31: train-only enrollment/query simulation, not chronological prediction.
No video decoding, inference, validation/test, uploads, or deployment.
"""
import hashlib
import json
import warnings
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

ENROLL=10
SEED=42
NAMES=('absolute_control','student_relative')

def partition(x, ids, groups):
    # No labels passed. Hash-based fixed sampling does NOT imply chronology.
    support=[]; query=[]; excluded=[]; relative=np.full_like(x,np.nan)
    for s in sorted(set(groups)):
        ix=np.flatnonzero(groups==s)
        if len(ix)<=ENROLL:
            excluded.extend(ix.tolist()); continue
        ordered=sorted(ix,key=lambda i:hashlib.sha256(f'{SEED}:{ids[i]}'.encode()).hexdigest())
        e=np.array(ordered[:ENROLL]); q=np.array(ordered[ENROLL:])
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',category=RuntimeWarning)
            center=np.nanmedian(x[e],axis=0)
        relative[q]=x[q]-center
        support.extend(e.tolist()); query.extend(q.tolist())
    e,q,z=map(lambda a:np.array(sorted(a),dtype=int),(support,query,excluded))
    assert len(set(e)&set(q))==0 and len(set(e)|set(q)|set(z))==len(x)
    return e,q,z,relative

def build():
    return make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler(),LogisticRegression(C=.01,max_iter=1000,random_state=42))

def scores(a,y,t,h):
    if len(set(y[t]))!=2: raise ValueError('Single-class fit fold')
    m=build(); m.fit(a[t],1-y[t]); return m.predict_proba(a[h])[:,0]

def within(y,p,g):
    vals=[]; weights=[]
    for s in sorted(set(g)):
        ix=g==s; a=int(y[ix].sum()); b=int(ix.sum())-a
        if a and b:
            vals.append(roc_auc_score(y[ix],p[ix])); weights.append(a*b)
    if not weights: raise ValueError('No mixed-label subjects in fold')
    return {'within_subject_AUC':float(np.average(vals,weights=weights)), 'within_subject_macro_AUC':float(np.mean(vals)), 'mixed_subjects':len(vals)}

def compare(data,y,g,f,metric_fn,threshold_fn):
    results={n:[] for n in NAMES}; predictions={n:np.full(len(y),np.nan) for n in NAMES}
    with threadpool_limits(limits=4):
        for k in range(3):
            t=np.flatnonzero(f!=k); h=np.flatnonzero(f==k)
            assert not set(g[t])&set(g[h]) and len(set(y[h]))==2
            inner=list(StratifiedGroupKFold(n_splits=3,shuffle=True,random_state=100+k).split(data[NAMES[0]][t],y[t],g[t]))
            for n,a in data.items():
                p_inner=np.full(len(t),np.nan)
                for it,ih in inner:
                    assert not set(g[t[it]])&set(g[t[ih]])
                    p_inner[ih]=scores(a,y,t[it],t[ih])
                assert np.isfinite(p_inner).all()
                th=threshold_fn(y[t],p_inner)
                p=scores(a,y,t,h); predictions[n][h]=p
                r=metric_fn(y[h],p,th); r.update(within(y[h],p,g[h])); r['fold']=k
                results[n].append(r); print(n,json.dumps(r),flush=True)
    assert all(np.isfinite(p).all() for p in predictions.values())
    return results,predictions

def summarize(results):
    keys=('AP','ROC_AUC','BA','macro_F1','recall','precision','budget20_recall','within_subject_AUC','within_subject_macro_AUC')
    means={n:{'mean_'+k:float(np.mean([r[k] for r in rr])) for k in keys} for n,rr in results.items()}
    a,b=(means[n] for n in NAMES)
    delta=np.array([r['AP'] for r in results[NAMES[1]]])-np.array([r['AP'] for r in results[NAMES[0]]])
    gains={k:b['mean_'+k]-a['mean_'+k] for k in keys}
    gates={'AP_gain_ge_3pp':gains['AP']>=.03,'budget_recall_gain_ge_5pp':gains['budget20_recall']>=.05,'within_subject_AUC_gain_ge_3pp':gains['within_subject_AUC']>=.03,'BA_gain_ge_minus_2pp':gains['BA']>=-.02,'at_least_2_AP_fold_wins':int((delta>0).sum())>=2,'worst_AP_delta_ge_minus_2pp':float(delta.min())>=-.02}
    return {'means':means,'gains':gains,'AP_fold_deltas':delta.tolist(),'gates':gates,'advance':all(gates.values())}

def main():
    from experiments.active import dense_behavioral_full as df
    from experiments.active import dense_behavioral_pilot as dense
    from experiments.active import behavioral_temporal_pilot as sparse
    from experiments.active import behavioral_full_training as full
    _,ids,y,g,f,_,paths=df.population()
    dense.CACHE=df.CACHE
    seq,marker=dense.dense_sequences(ids,paths)
    x=sparse.summarize(seq); del seq
    assert x.shape==(5358,156) and not np.isinf(x).any()
    e,q,z,relative=partition(x,ids,g)
    audit={'total':len(y),'enrollment_clips':len(e),'query_clips':len(q),'query_minority':int(y[q].sum()),'query_prevalence':float(y[q].mean()),'query_subjects':len(set(g[q])),'excluded_short_subject_clips':len(z),'excluded_short_subjects':len(set(g[z])),'enrollment_minority_descriptive_only':int(y[e].sum()),'enrollment_per_subject':ENROLL}
    print('Population:',json.dumps(audit),flush=True)
    for k in range(3):
        print('Query fold',k,'n',int((f[q]==k).sum()),'minority',int(y[q][f[q]==k].sum()),flush=True)
    a=x[q]; d=relative[q]
    data={NAMES[0]:a,NAMES[1]:np.c_[a,d,np.abs(d)]}
    results,preds=compare(data,y[q],g[q],f[q],full.metrics,full.threshold)
    summary=summarize(results)
    report={'scope':'DAiSEE original train only; exploratory subject-disjoint enrollment/query simulation; no verified chronology','protocol':'fixed label-blind hash selection; 10 disjoint unlabeled enrollment clips per eligible subject; queries never used for enrollment; training-fold-only global preprocessing and inner grouped threshold selection','cache_signature':marker['signature'],'population':audit,'results':results,**summary,'validation_accessed':False,'test_accessed':False,'deployment':False}
    out=Path('experiments/results')/('student_relative_behavior_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True,exist_ok=False)
    (out/'evaluation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    np.savez_compressed(out/'query_oof_predictions.npz',clip_ids=ids[q],labels_risk=y[q],subjects=g[q],fold=f[q],enrollment_ids=ids[e],**preds)
    print(json.dumps(summary,indent=2)); print('Saved:',out,'\nNo new video inference, validation/test, uploads, or app changes.',flush=True)

if __name__=='__main__': main()
