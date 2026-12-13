"""Train-only nested subject-grouped fusion selection. No validation/test access.
Varma & Simon (2006), doi:10.1186/1471-2105-7-91;
Breiman (2001), doi:10.1023/A:1010933404324.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.metrics import average_precision_score
from sklearn.ensemble import RandomForestClassifier
from threadpoolctl import threadpool_limits

CANDIDATES = ('lr_C0.01', 'lr_C0.1', 'lr_C1', 'random_forest')


def build(name, threads):
    from sklearn.compose import ColumnTransformer
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.impute import SimpleImputer
    from sklearn.decomposition import PCA
    from sklearn.linear_model import LogisticRegression
    dino = make_pipeline(StandardScaler(), PCA(n_components=64, svd_solver='randomized', random_state=42))
    geo = make_pipeline(SimpleImputer(strategy='median', keep_empty_features=True), StandardScaler())
    prep = ColumnTransformer([('dino',dino,slice(0,384)),('geo',geo,slice(384,None))])
    if name == 'random_forest':
        clf = RandomForestClassifier(n_estimators=200,max_depth=8,min_samples_leaf=10,random_state=42,n_jobs=threads)
    elif name in CANDIDATES:
        clf = LogisticRegression(C=float(name[4:]),solver='lbfgs',max_iter=1000,random_state=42)
    else:
        raise ValueError(name)
    return make_pipeline(prep,clf)


def check_folds(folds,y,g):
    seen = np.zeros(len(y),dtype=int)
    for t,h in folds:
        if set(t)&set(h) or len(t)+len(h)!=len(y) or len(set(t))!=len(t) or len(set(h))!=len(h):
            raise ValueError('Invalid partition')
        if set(g[t])&set(g[h]) or len(np.unique(y[t]))!=2 or len(np.unique(y[h]))!=2:
            raise ValueError('Subject overlap or class absent')
        seen[h]+=1
    if not np.all(seen==1): raise ValueError('Invalid holdout coverage')
    return folds


def risk_ap(y,p): return float(average_precision_score(y==0,1-p))


def fit_predict(name,X,y,t,h,threads):
    m=build(name,threads); m.fit(X[t],y[t]); p=m.predict_proba(X[h])[:,1]
    if not np.isfinite(p).all(): raise ValueError('Invalid prediction')
    return p


def select(X,y,g,folds,threads):
    check_folds(folds,y,g)
    scores=[]; predictions={}
    for name in CANDIDATES:
        p=np.full(len(y),np.nan); aps=[]
        for t,h in folds:
            p[h]=fit_predict(name,X,y,t,h,threads); aps.append(risk_ap(y[h],p[h]))
        predictions[name]=p
        scores.append(dict(candidate=name,fold_AP=aps,mean_fold_AP=float(np.mean(aps)),pooled_AP=risk_ap(y,p)))
    # First candidate wins exact ties: fixed order declared above.
    winner=max(scores,key=lambda r:r['mean_fold_AP'])['candidate']
    return winner,scores,predictions


def nested(X,y,g,folds,threads):
    check_folds(folds,y,g); p=np.full(len(y),np.nan); records=[]; inner_assignments=[]
    for k,(t,h) in enumerate(folds):
        inner=list(StratifiedGroupKFold(n_splits=3,shuffle=True,random_state=100+k).split(X[t],y[t],g[t]))
        assignment=np.full(len(y),-1,dtype=np.int8)
        for j,(_,ih) in enumerate(inner): assignment[t[ih]]=j
        inner_assignments.append(assignment)
        name,table,_=select(X[t],y[t],g[t],inner,threads)
        p[h]=fit_predict(name,X,y,t,h,threads)
        r=dict(outer_fold=k,selected=name,AP=risk_ap(y[h],p[h]),prevalence=float(np.mean(y[h]==0)),clips=len(h),subjects=len(set(g[h])),inner_candidates=table)
        records.append(r); print(json.dumps(r),flush=True)
    return p,records,np.stack(inner_assignments)


def main():
    import torch,joblib,sklearn
    from experiments.geometry_experiments import rows_for,load_geometry
    from experiments.dino_experiments import load_dino
    from experiments.feature_review_experiments_fixed import features,score_curve,best
    a=argparse.ArgumentParser(); a.add_argument('--threads',type=int,default=4)
    a.add_argument('--splits-dir',type=Path,default=Path(r'D:\EngageGuardData\processed\daisee'))
    a.add_argument('--dino-cache',type=Path,default=Path(r'D:\EngageGuardData\cache\dinov2_small_v1'))
    a.add_argument('--geometry-cache',type=Path,default=Path(r'D:\EngageGuardData\cache\geometry_v1'))
    a.add_argument('--fold-source',type=Path,default=Path('experiments/results/dino_compare_20261208_170848_661321/fold_assignments.npz'))
    a.add_argument('--results-dir',type=Path,default=Path('experiments/results')); args=a.parse_args()
    torch.set_num_threads(args.threads)
    rows=rows_for(args.splits_dir,'train'); ds=load_dino(rows,args.dino_cache/'train','train'); d=features(ds)['mean']; del ds
    geo,_=load_geometry(rows,args.geometry_cache/'train','train')
    ids=np.array([r['id'] for r in rows]); y=np.array([r['label'] for r in rows]); g=np.array([r['subject'] for r in rows])
    X=np.concatenate([d,geo],axis=1)
    if X.shape!=(5358,408) or np.isinf(X).any() or not np.isfinite(X[:,:384]).all(): raise ValueError('Unexpected training matrix')
    with np.load(args.fold_source,allow_pickle=False) as old:
        target=old['clip_ids']; fold=old['fold']; ly=old['labels']; lg=old['subjects']
    lookup={k:i for i,k in enumerate(ids)}
    if len(set(target))!=len(ids) or set(target)!=set(ids) or len(target)!=len(ids): raise ValueError('Fold IDs mismatch')
    ix=[lookup[k] for k in target]; X,y,g,ids=X[ix],y[ix],g[ix],ids[ix]
    if not np.array_equal(y,ly) or not np.array_equal(g,lg) or set(fold)!={0,1,2}: raise ValueError('Fold provenance mismatch')
    folds=check_folds([(np.flatnonzero(fold!=k),np.flatnonzero(fold==k)) for k in range(3)],y,g)
    print('Training only:',len(y),'clips;',len(set(g)),'subjects; risk prevalence',np.mean(y==0),flush=True)
    with threadpool_limits(limits=args.threads):
        p,outer,inner_assignments=nested(X,y,g,folds,args.threads)
        name,table,preds=select(X,y,g,folds,args.threads)
        selected_oof=preds[name]; threshold=float(best(score_curve(y,selected_oof))['engaged_threshold'])
        model=build(name,args.threads); model.fit(X,y)
    out=args.results_dir/('fusion_nested_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True)
    joblib.dump(model,out/'selected_model.joblib')
    np.savez_compressed(out/'training_predictions.npz',clip_ids=ids,subjects=g,labels=y,outer_fold=fold,inner_fold=inner_assignments,nested_p_engaged=p,selected_oof_p_engaged=selected_oof)
    np.savez_compressed(out/'candidate_oof_predictions.npz',clip_ids=ids,labels=y,subjects=g,**preds)
    summary=dict(selected=name,selection_metric='unweighted mean of fold At-Risk AP',candidates=table,outer=outer,nested_mean_fold_AP=float(np.mean([r['AP'] for r in outer])),nested_pooled_AP=risk_ap(y,p),selected_oof_threshold=threshold,threshold_note='Exploratory threshold chosen on selection OOF; not independent or calibrated',fold_source=str(args.fold_source),sklearn_version=sklearn.__version__,validation_accessed=False,test_accessed=False)
    (out/'selection.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print('\nFINAL TRAINING-ONLY SELECTION',flush=True)
    for r in table: print(r['candidate'],'mean fold AP',round(r['mean_fold_AP'],5),'pooled AP',round(r['pooled_AP'],5),flush=True)
    print('Selected:',name,'Nested mean fold AP:',summary['nested_mean_fold_AP'],'Nested pooled AP:',summary['nested_pooled_AP'],flush=True)
    print('Saved:',out,'Validation and test not accessed.',flush=True)

if __name__=='__main__': main()
