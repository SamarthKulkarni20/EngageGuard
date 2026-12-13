"""Local full-distribution development gate for the successful blendshape pilot.
Run as experiments.active.behavioral_full_training in EngageGuard.
No official validation/test access or application changes.
"""
import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from experiments.active import behavioral_temporal_pilot as pilot

ROOT = pilot.ROOT
PILOT_CACHE = pilot.CACHE
FULL_CACHE = ROOT/'cache'/'blendshapes_full_train_v1'
NAMES = ('control', 'blendshapes', 'control_plus_blendshapes')


def population():
    from experiments.video_encoder_pilot import dataset
    from experiments.geometry_experiments import rows_for
    _, ids, y, groups, folds, selected = dataset()
    source = rows_for(ROOT/'processed'/'daisee', 'train')
    by = {r['id']: r for r in source}
    if len(by)!=5358 or set(by)!=set(ids):
        raise ValueError('Training ID mismatch')
    rows = [by[i] for i in ids]
    if not all(r['subject']==g and r['label']==1-v for r,g,v in zip(rows,groups,y)):
        raise ValueError('Training labels or subjects mismatch')
    assert len(ids)==5358 and y.sum()==247 and len(set(groups))==69
    return rows, ids, y, groups, folds, selected


def seed_cache(rows, selected):
    # Keep the pilot cache and its completion marker untouched.
    old = json.loads((PILOT_CACHE/'complete.json').read_text(encoding='utf-8'))
    assert old['clip_ids']==[rows[i]['id'] for i in selected]
    assert old['signature'].startswith(hashlib.sha256(pilot.MODEL.read_bytes()).hexdigest()+':')
    FULL_CACHE.mkdir(parents=True,exist_ok=True)
    reused=0
    for i in selected:
        r=rows[i]; p,m=pilot.cache_key(r,old['signature'])
        x,n=pilot.read(p,m,len(r['paths']))
        assert n.tolist()==old['names']
        dest=FULL_CACHE/p.name
        if not dest.exists():
            tmp=dest.with_suffix('.seed.tmp'); shutil.copy2(p,tmp); tmp.replace(dest)
        reused+=1
    print('Verified pilot cache records reused:',reused,flush=True)


def build(name):
    from sklearn.compose import ColumnTransformer
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.impute import SimpleImputer
    from sklearn.decomposition import PCA
    from sklearn.linear_model import LogisticRegression
    from experiments.fusion_nested_selection import build as old_build
    if name=='control': return old_build('lr_C0.01',4)
    def prep(): return make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler())
    clf=LogisticRegression(C=.01,max_iter=1000,random_state=42)
    if name=='blendshapes': return make_pipeline(prep(),clf)
    if name=='control_plus_blendshapes':
        return make_pipeline(ColumnTransformer([
            ('dino',make_pipeline(StandardScaler(),PCA(n_components=64,random_state=42,svd_solver='randomized')),slice(0,384)),
            ('geo',prep(),slice(384,408)),('behavior',prep(),slice(408,None))]),clf)
    raise ValueError(name)


def risk_scores(model, X):
    assert np.array_equal(model.classes_,[0,1])  # fit on higher-engagement label; 0 = risk
    p=model.predict_proba(X)[:,0]
    assert np.isfinite(p).all() and np.all((p>=0)&(p<=1))
    return p


def threshold(y,p):
    from experiments.feature_review_experiments_fixed import score_curve,best
    # Existing protocol uses engaged probability with strict < threshold.
    return float(best(score_curve(1-y,1-p))['engaged_threshold'])


def metrics(y,p,t):
    from experiments.feature_review_experiments_fixed import at_threshold
    from sklearn.metrics import average_precision_score,roc_auc_score
    d=at_threshold(1-y,1-p,t)
    n=int(.2*len(y)); top=np.argsort(-p,kind='stable')[:n]
    return dict(AP=float(average_precision_score(y,p)),ROC_AUC=float(roc_auc_score(y,p)),
                BA=float(d['balanced_accuracy']),macro_F1=float(d['macro_f1']),
                recall=float(d['at_risk_recall']),precision=float(d['at_risk_precision']),
                review_fraction=float(d['review_fraction']),budget20_recall=float(y[top].sum()/y.sum()),
                budget20_precision=float(y[top].mean()),n=int(len(y)),minority=int(y.sum()),
                engaged_threshold=float(t),confusion={k:int(d[k]) for k in ('tp','fp','fn','tn')})


def evaluate(data,y,g,f):
    from sklearn.model_selection import StratifiedGroupKFold
    from threadpoolctl import threadpool_limits
    results={n:[] for n in NAMES}; preds={n:np.full(len(y),np.nan) for n in NAMES}
    with threadpool_limits(limits=4):
        for k in range(3):
            t=np.flatnonzero(f!=k); h=np.flatnonzero(f==k)
            assert not set(g[t])&set(g[h]) and len(set(y[h]))==2
            inner=list(StratifiedGroupKFold(n_splits=3,shuffle=True,random_state=100+k).split(data['control'][t],y[t],g[t]))
            for name in NAMES:
                a=data[name]; p_inner=np.full(len(t),np.nan)
                for it,ih in inner:
                    assert not set(g[t[it]])&set(g[t[ih]]) and len(set(y[t[it]]))==2
                    m=build(name); m.fit(a[t[it]],1-y[t[it]]); p_inner[ih]=risk_scores(m,a[t[ih]])
                assert np.isfinite(p_inner).all()
                th=threshold(y[t],p_inner)
                m=build(name); m.fit(a[t],1-y[t]); p=risk_scores(m,a[h]); preds[name][h]=p
                r=metrics(y[h],p,th); r['fold']=k; results[name].append(r)
                print(name,json.dumps(r),flush=True)
    for p in preds.values(): assert np.isfinite(p).all()
    return results,preds


def summarize(results):
    keys=('AP','ROC_AUC','BA','macro_F1','recall','precision','budget20_recall','budget20_precision')
    summary={n:{'mean_'+k:float(np.mean([r[k] for r in rs])) for k in keys} for n,rs in results.items()}
    b=summary['control']; ref=np.array([r['AP'] for r in results['control']])
    for n,s in summary.items():
        d=np.array([r['AP'] for r in results[n]])-ref
        s.update(AP_gain=float(d.mean()),fold_wins=int((d>0).sum()),worst_fold_AP_delta=float(d.min()),
                 budget20_recall_gain=s['mean_budget20_recall']-b['mean_budget20_recall'],BA_gain=s['mean_BA']-b['mean_BA'])
        s['advance']=bool(n!='control' and s['AP_gain']>=.03 and s['budget20_recall_gain']>=.05 and s['BA_gain']>=-.02 and s['fold_wins']>=2 and s['worst_fold_AP_delta']>=-.02)
    return summary


def compare(rows,ids,y,g,f,selected):
    import torch
    from experiments.video_encoder_pilot import control_features
    from sklearn.metrics import average_precision_score
    torch.set_num_threads(4)
    x,lengths=pilot.sequences(rows); z=pilot.summarize(x); del x
    a=control_features(ids)
    assert a.shape==(5358,408) and z.shape==(5358,156) and not np.isinf(z).any()
    data={'control':a,'blendshapes':z,'control_plus_blendshapes':np.c_[a,z]}
    # Verify the previous enriched pilot using the same representations before full CV.
    expected={'control': [.4161125680977518,.3553874177337488,.373445416767068],
              'blendshapes':[.5110359574932364,.43072258236427385,.49468360026218583],
              'control_plus_blendshapes':[.486190322967999,.4134838290048949,.4255115757008001]}
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=4):
        for n,A in data.items():
            got=[]
            for k in range(3):
                t=selected[f[selected]!=k]; h=selected[f[selected]==k]
                m=build(n); m.fit(A[t],1-y[t]); got.append(average_precision_score(y[h],risk_scores(m,A[h])))
            if not np.allclose(got,expected[n],atol=1e-6,rtol=0):
                raise ValueError(f'Enriched pilot reproduction failed for {n}: {got}')
    print('All three enriched linear controls reproduced.',flush=True)
    results,preds=evaluate(data,y,g,f); summary=summarize(results)
    eligible=[n for n in NAMES if summary[n]['advance']]
    selected_name=max(eligible,key=lambda n:summary[n]['mean_AP']) if eligible else None
    out=Path('experiments/results')/('behavioral_full_train_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True)
    report={'scope':'full original training distribution; reused development folds, not independent confirmation',
            'n':len(y),'minority':int(y.sum()),'prevalence':float(y.mean()),'subjects':len(set(g)),
            'validation_accessed':False,'test_accessed':False,'threshold_protocol':'inner 3-fold subject-grouped OOF maximum macro-F1, locked before outer fold',
            'selection_protocol':'mean AP gain >=3pp, mean budget20 recall gain >=5pp, mean BA decline <=2pp, >=2 fold wins, worst fold AP decline <=2pp',
            'results':results,'summary':summary,'selected':selected_name,
            'cache_signature':json.loads((FULL_CACHE/'complete.json').read_text())['signature']}
    np.savez_compressed(out/'training_oof_predictions.npz',clip_ids=ids,labels_risk=y,subjects=g,fold=f,**preds)
    if selected_name:
        # Fit candidate only; do not replace dashboard or historical checkpoints.
        import joblib
        from threadpoolctl import threadpool_limits
        with threadpool_limits(limits=4):
            model=build(selected_name); model.fit(data[selected_name],1-y)
        joblib.dump(model,out/'candidate.joblib')
        report['candidate_engaged_threshold']=threshold(y,preds[selected_name])
        report['candidate_threshold_note']='Selected development OOF threshold; exploratory; not calibrated or independent.'
    (out/'evaluation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2)); print('Selected:',selected_name,'\nSaved:',out,'\nNo validation/test accessed. No data uploaded. No app changes.',flush=True)


def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['extract','compare'],required=True); p.add_argument('--max-minutes',type=float,default=15); args=p.parse_args()
    if args.max_minutes<=0: p.error('Positive extraction cap required')
    rows,ids,y,g,f,selected=population()
    if args.mode=='extract':
        seed_cache(rows,selected)
        pilot.CACHE=FULL_CACHE
        if not pilot.extract(rows,args.max_minutes): raise SystemExit(2)
    else:
        pilot.CACHE=FULL_CACHE
        compare(rows,ids,y,g,f,selected)

if __name__=='__main__': main()
