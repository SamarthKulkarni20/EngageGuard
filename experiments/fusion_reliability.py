"""Subject-held-out sigmoid calibration and exploratory validation analysis.
Refs: Niculescu-Mizil & Caruana (2005), doi:10.1145/1102351.1102430;
Guo et al. (2017), PMLR 70:1321-1330. No test split access.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from scipy.special import expit
from threadpoolctl import threadpool_limits


def checked(y,p):
    y=np.asarray(y); p=np.asarray(p,dtype=float)
    if y.ndim!=1 or p.shape!=y.shape or set(y)!={0,1} or not np.isfinite(p).all() or np.any((p<0)|(p>1)):
        raise ValueError('Invalid binary labels or scores')
    return y,p


def metrics(y,p):
    y,p=checked(y,p); bins=[]
    for k in range(10):
        mask=(np.minimum((p*10).astype(int),9)==k)
        if mask.any():
            bins.append(dict(bin=k,count=int(mask.sum()),mean_score=float(p[mask].mean()),observed_risk=float(y[mask].mean())))
    return dict(AP=float(average_precision_score(y,p)),ROC_AUC=float(roc_auc_score(y,p)),Brier=float(brier_score_loss(y,p)),log_loss=float(log_loss(y,p,labels=[0,1])),ECE10=float(sum(b['count']*abs(b['mean_score']-b['observed_risk']) for b in bins)/len(y)),mean_score=float(p.mean()),prevalence=float(y.mean()),bins=bins)


def aligned(path,ids,y,g,key='p_engaged'):
    with np.load(path,allow_pickle=False) as f:
        source=f['clip_ids']; labels=f['labels']; subjects=f['subjects']; p=f[key]
    lookup={k:i for i,k in enumerate(source)}
    if len(lookup)!=len(source) or len(set(ids))!=len(ids) or set(lookup)!=set(ids): raise ValueError(f'ID mismatch: {path}')
    i=[lookup[k] for k in ids]
    if not np.array_equal(labels[i],y) or not np.array_equal(subjects[i],g): raise ValueError(f'Label/subject mismatch: {path}')
    return checked((y==0).astype(int),1-p[i])[1]


def cluster_bootstrap(y,g,p,q,replicates=2000):
    y,p=checked(y,p); _,q=checked(y,q); g=np.asarray(g)
    if g.shape!=y.shape or len(set(g))<2 or replicates<100: raise ValueError('Invalid bootstrap inputs')
    groups=np.unique(g); indices=[np.flatnonzero(g==s) for s in groups]; rng=np.random.default_rng(2026); out=[]; skipped=0
    for _ in range(replicates):
        i=np.concatenate([indices[k] for k in rng.integers(len(groups),size=len(groups))])
        if len(set(y[i]))<2: skipped+=1; continue
        a=average_precision_score(y[i],p[i]); b=average_precision_score(y[i],q[i]); out.append([a,b,a-b])
    if not out: raise ValueError('No valid bootstrap replicates')
    points=[average_precision_score(y,p),average_precision_score(y,q)]; points.append(points[0]-points[1]); limits=np.percentile(out,[2.5,97.5],axis=0)
    return dict(subjects=len(groups),requested=replicates,valid=len(out),skipped=skipped,intervals={k:dict(estimate=float(points[j]),low=float(limits[0,j]),high=float(limits[1,j])) for j,k in enumerate(['fusion_AP','dino_AP','paired_AP_difference'])})


def fit_calibrated(X,y,g,fold,threads):
    from experiments.fusion_nested_selection import build
    t=fold!=0; c=fold==0
    if set(fold)!={0,1,2} or set(g[t])&set(g[c]) or set(y[t])!={0,1} or set(y[c])!={0,1}: raise ValueError('Invalid calibration partition')
    base=build('lr_C0.01',threads); base.fit(X[t],y[t])
    if base.classes_.tolist()!=[0,1]: raise ValueError('Unexpected class order')
    z=-base.decision_function(X[c]); risk=(y[c]==0).astype(int)
    cal=LogisticRegression(penalty=None,solver='lbfgs',max_iter=1000); cal.fit(z[:,None],risk)
    return base,cal,t,c


def main():
    import joblib, torch, sklearn, pandas as pd
    from experiments.geometry_experiments import rows_for,load_geometry
    from experiments.dino_experiments import load_dino
    from experiments.feature_review_experiments_fixed import features
    a=argparse.ArgumentParser(); a.add_argument('--threads',type=int,default=4); a.add_argument('--bootstrap',type=int,default=2000)
    a.add_argument('--splits-dir',type=Path,default=Path(r'D:\EngageGuardData\processed\daisee')); a.add_argument('--dino-cache',type=Path,default=Path(r'D:\EngageGuardData\cache\dinov2_small_v1')); a.add_argument('--geometry-cache',type=Path,default=Path(r'D:\EngageGuardData\cache\geometry_v1'))
    a.add_argument('--nested-run',type=Path,default=Path('experiments/results/fusion_nested_20261209_042035_105670')); a.add_argument('--geometry-run',type=Path,default=Path('experiments/results/geometry_compare_20261208_172608_107414')); a.add_argument('--results-dir',type=Path,default=Path('experiments/results')); args=a.parse_args()
    torch.set_num_threads(args.threads)
    selection=json.loads((args.nested_run/'selection.json').read_text())
    if selection['selected']!='lr_C0.01': raise ValueError('Unexpected selected model')
    def load(s):
        rows=rows_for(args.splits_dir,s); d=features(load_dino(rows,args.dino_cache/s,s))['mean']; geo,cov=load_geometry(rows,args.geometry_cache/s,s)
        X=np.concatenate([d,geo],axis=1); ids=np.array([r['id'] for r in rows]); y=np.array([r['label'] for r in rows]); g=np.array([r['subject'] for r in rows])
        if X.shape!=((5358 if s=='train' else 1429),408) or np.isinf(X).any() or not np.isfinite(d).all(): raise ValueError('Invalid features')
        return X,y,g,ids,cov
    X,y,g,ids,_=load('train')
    with np.load(args.nested_run/'training_predictions.npz',allow_pickle=False) as f:
        target=f['clip_ids']; fold=f['outer_fold']; ly=f['labels']; lg=f['subjects']
    lookup={k:i for i,k in enumerate(ids)}
    if len(set(target))!=len(ids) or set(target)!=set(ids) or len(target)!=len(ids): raise ValueError('Fold ID mismatch')
    i=[lookup[k] for k in target]; X,y,g,ids=X[i],y[i],g[i],ids[i]
    if not np.array_equal(y,ly) or not np.array_equal(g,lg): raise ValueError('Fold provenance mismatch')
    with threadpool_limits(limits=args.threads):
        base,cal,t,c=fit_calibrated(X,y,g,fold,args.threads)
        out=args.results_dir/('fusion_reliability_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True)
        slope=float(cal.coef_[0,0]); intercept=float(cal.intercept_[0]); protocol=dict(base_fit_clips=int(t.sum()),base_fit_subjects=len(set(g[t])),calibration_clips=int(c.sum()),calibration_subjects=len(set(g[c])),calibration_risk=int((y[c]==0).sum()),calibration_fold=0,sigmoid_slope=slope,sigmoid_intercept=intercept,positive_slope=slope>0,selection_run=str(args.nested_run),validation_scope='previously inspected; exploratory only',test_accessed=False,sklearn_version=sklearn.__version__,bootstrap_seed=2026,bootstrap_replicates=args.bootstrap)
        (out/'protocol.json').write_text(json.dumps(protocol,indent=2)); joblib.dump(dict(base=base,calibrator=cal,protocol=protocol),out/'calibration_candidate.joblib'); np.savez_compressed(out/'calibration_partition.npz',clip_ids=ids,subjects=g,labels=y,is_calibration=c)
        print('LOCKED CALIBRATION CANDIDATE',json.dumps(protocol),flush=True)
        V,v,vg,vi,vc=load('validation')
        if set(g)&set(vg) or set(ids)&set(vi): raise ValueError('Train/validation overlap')
        yr=(v==0).astype(int); z=-base.decision_function(V); raw=expit(z); calibrated=cal.predict_proba(z[:,None])[:,1]
        full=aligned(args.geometry_run/'fusion_validation_predictions.npz',vi,v,vg); dino=aligned(args.geometry_run/'dino_mean_validation_predictions.npz',vi,v,vg)
        model=joblib.load(args.nested_run/'selected_model.joblib')
        if not np.allclose(model.predict_proba(V)[:,0],full,rtol=1e-4,atol=1e-4): raise ValueError('Full fusion prediction reproduction failed')
        prior=np.full(len(v),float((y[c]==0).mean()))
        results={k:metrics(yr,p) for k,p in [('calibration_prior',prior),('full_fusion_raw',full),('dino_raw',dino),('holdout_raw',raw),('holdout_calibrated',calibrated)]}
        intervals=cluster_bootstrap(yr,vg,full,dino,args.bootstrap)
    (out/'reliability.json').write_text(json.dumps(dict(metrics=results,paired_subject_bootstrap=intervals,warning='Exploratory validation; intervals conditional on fitted models; no classroom validity claim.'),indent=2)); table=pd.DataFrame([dict(model=k,**{j:x for j,x in r.items() if j!='bins'}) for k,r in results.items()]); table.to_csv(out/'reliability_summary.csv',index=False)
    pd.DataFrame([dict(model=k,**b) for k,r in results.items() for b in r['bins']]).to_csv(out/'reliability_bins.csv',index=False)
    np.savez_compressed(out/'validation_predictions.npz',clip_ids=vi,subjects=vg,labels=v,full_fusion_risk=full,dino_risk=dino,holdout_raw_risk=raw,holdout_calibrated_risk=calibrated,coverage=vc)
    print(table.round(5).to_string(index=False),flush=True); print('PAIRED SUBJECT BOOTSTRAP',json.dumps(intervals,indent=2),flush=True); print('Saved:',out,'Test not accessed.',flush=True)

if __name__=='__main__': main()
