"""Validation-only score audit and subject-grouped feature pilots for EngageGuard."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
import numpy as np
import pandas as pd
import torch
import joblib
from sklearn.decomposition import PCA
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import average_precision_score, roc_auc_score
from threadpoolctl import threadpool_limits
from experiments.architecture_experiments import load_split


def score_curve(y, p):
    """All attainable decisions with risk = (p_engaged < threshold), ties intact."""
    y=np.asarray(y); p=np.asarray(p,dtype=np.float64)
    if y.shape!=p.shape or not np.isin(y,[0,1]).all() or len(np.unique(y))!=2 or not np.isfinite(p).all() or ((p<0)|(p>1)).any():
        raise ValueError('Invalid binary predictions')
    order=np.argsort(p,kind='stable'); s=p[order]; risk=(y[order]==0)
    ends=np.r_[0,np.flatnonzero(np.diff(s)>0)+1,len(s)]
    tp=np.r_[0,np.cumsum(risk)][ends]; fp=ends-tp
    r=int(risk.sum()); e=len(y)-r; fn=r-tp; tn=e-fp
    thresholds=np.r_[0.,np.nextafter(s[ends[1:]-1],np.inf)]
    div=lambda a,b: np.divide(a,b,out=np.zeros_like(a,dtype=float),where=b!=0)
    return pd.DataFrame(dict(engaged_threshold=thresholds,review_fraction=ends/len(y),accuracy=(tp+tn)/len(y),balanced_accuracy=.5*(tp/r+tn/e),macro_f1=.5*(div(2*tp,2*tp+fp+fn)+div(2*tn,2*tn+fp+fn)),at_risk_recall=tp/r,at_risk_precision=div(tp,ends),tp=tp,fp=fp,fn=fn,tn=tn))


def at_threshold(y,p,t):
    y=np.asarray(y); p=np.asarray(p,dtype=np.float64)
    flagged=p<t; risk=y==0
    tp=int((flagged&risk).sum()); fp=int((flagged&~risk).sum()); fn=int((~flagged&risk).sum()); tn=int((~flagged&~risk).sum())
    safe=lambda n,d:n/d if d else 0.
    return dict(engaged_threshold=float(t),review_fraction=float(flagged.mean()),accuracy=(tp+tn)/len(y),balanced_accuracy=.5*(safe(tp,tp+fn)+safe(tn,tn+fp)),macro_f1=.5*(safe(2*tp,2*tp+fp+fn)+safe(2*tn,2*tn+fp+fn)),at_risk_recall=safe(tp,tp+fn),at_risk_precision=safe(tp,tp+fp),tp=tp,fp=fp,fn=fn,tn=tn)


def best(curve):
    return curve.sort_values(['macro_f1','balanced_accuracy','review_fraction'],ascending=[False,False,True]).iloc[0].to_dict()


def budget(curve,fraction=.2):
    # Retain whole tied groups, never exceed the specified review budget.
    return curve[curve.review_fraction<=fraction+1e-12].iloc[-1].to_dict()


def rank_metrics(y,p):
    return dict(at_risk_average_precision=float(average_precision_score(y==0,1-p)),at_risk_roc_auc=float(roc_auc_score(y==0,1-p)))


def raw_id_map(args):
    """Recover aliases from the actual local manifest, corroborating paths and labels."""
    raw=json.loads(args.raw_manifest.read_text(encoding='utf-8-sig'))
    rows=[r for r in raw if r['split']=='validation']
    source=pd.read_csv(args.splits_dir/'validation'/'manifest.csv',dtype={'clip_id':str})
    if len(rows)!=len(source) or not source.clip_id.is_unique:
        raise ValueError('Raw manifest/source validation count or ID mismatch')
    mapping={}
    for i,(r,original) in enumerate(zip(rows,source.itertuples(index=False))):
        alias=f'validation_{i:05d}'
        original_paths=sorted(Path(original.frame_dir).glob('frame_*.jpg'))
        actual=[Path(x).resolve() for x in r['frames']]
        expected=[x.resolve() for x in original_paths]
        subject=PureWindowsPath(str(original.video_path)).parent.parent.name
        if (r['clip_id']!=alias or int(r['label'])!=int(original.engagement)
            or str(r['subject_id'])!=subject or not expected or actual!=expected
            or len(expected)!=int(original.frame_count)):
            raise ValueError(f'Raw alias provenance mismatch at validation row {i}; do not align by position alone')
        mapping[alias]=str(original.clip_id)
    if len(set(mapping.values()))!=len(mapping):
        raise ValueError('Raw alias map is not one-to-one')
    print(f'Verified {len(mapping)} raw validation aliases using frame paths, labels and subject folders.',flush=True)
    return mapping


def audit_saved(args,val,out):
    _,vy,ids,*_=val; labels=vy.numpy(); records=[]; aliases=None
    paths=sorted(args.results_dir.glob('*/validation_predictions.npz'))
    paths+=sorted(args.results_dir.glob('feature_review_*/*_validation_predictions.npz'))
    for path in paths:
        with np.load(path,allow_pickle=False) as d:
            if not {'clip_ids','labels','p_engaged'}<=set(d.files):
                print('SKIP unsupported prediction schema:',path,flush=True); continue
            pi=list(map(str,d['clip_ids'])); y=d['labels']; p=d['p_engaged']
        if y.shape!=(len(pi),) or p.shape!=(len(pi),):
            raise ValueError(f'Prediction array shape mismatch: {path}')
        if path.parent.name.startswith('raw_') and set(pi)!=set(ids):
            if aliases is None: aliases=raw_id_map(args)
            if set(pi)!=set(aliases) or len(pi)!=len(aliases):
                raise ValueError(f'Unrecognized raw aliases: {path}')
            pi=[aliases[k] for k in pi]
        if len(pi)!=len(ids) or len(set(pi))!=len(pi) or set(pi)!=set(ids):
            raise ValueError(f'Prediction ID mismatch: {path}')
        ix={k:i for i,k in enumerate(pi)}; order=[ix[k] for k in ids]; y=y[order]; p=p[order].astype(np.float64)
        if not np.array_equal(y,labels): raise ValueError(f'Label mismatch: {path}')
        c=score_curve(y,p); b=best(c); q=budget(c)
        run=path.parent.name
        if path.name=='validation_predictions.npz':
            meta=path.parent/'best_validation.json'
            old=json.loads(meta.read_text(encoding='utf-8-sig')) if meta.exists() else {}
        else:
            mode=path.name.removesuffix('_validation_predictions.npz'); run=run+'/'+mode
            meta=path.parent/(mode+'.json')
            old=json.loads(meta.read_text(encoding='utf-8-sig')).get('validation_locked_macro',{}) if meta.exists() else {}
        t=old.get('engaged_threshold'); old_metrics=at_threshold(y,p,float(t)) if t is not None else {}
        records.append(dict(run=run,**rank_metrics(y,p),original_threshold=t,original_macro_f1=old_metrics.get('macro_f1'),recorded_macro_f1=old.get('macro_f1'),exact_threshold=b['engaged_threshold'],exact_macro_f1=b['macro_f1'],exact_balanced_accuracy=b['balanced_accuracy'],exact_recall=b['at_risk_recall'],exact_precision=b['at_risk_precision'],exact_review_fraction=b['review_fraction'],budget20_recall=q['at_risk_recall'],budget20_precision=q['at_risk_precision'],budget20_review_fraction=q['review_fraction'],budget20_flagged=int(q['tp']+q['fp']),budget20_true_risk=int(q['tp']),score_min=float(p.min()),score_max=float(p.max())))
    if not records: raise RuntimeError('No compatible saved validation predictions found')
    df=pd.DataFrame(records).sort_values('at_risk_average_precision',ascending=False)
    df.to_csv(out/'saved_score_audit.csv',index=False)
    print('\nSAVED SCORE AUDIT (retrospective validation only)\n',df[['run','at_risk_average_precision','original_macro_f1','exact_macro_f1','exact_threshold','budget20_recall','budget20_precision','budget20_flagged']].round(4).to_string(index=False),flush=True)


def features(split):
    x,y,ids,lengths,subjects,verified=split
    blocks={k:[] for k in ['mean','motion','mean_motion']}
    for start in range(0,len(x),128):
        a=x[start:start+128,:8].float(); n=lengths[start:start+128]
        mask=torch.arange(8)[None,:]<n[:,None]
        mean=(a*mask[:,:,None]).sum(1)/n[:,None]
        sd=(((a-mean[:,None,:]).square()*mask[:,:,None]).sum(1)/n[:,None]).sqrt()
        delta=(a[:,1:]-a[:,:-1]).abs(); dm=mask[:,1:]
        motion=(delta*dm[:,:,None]).sum(1)/(n-1).clamp_min(1)[:,None]
        blocks['mean'].append(mean.numpy()); blocks['motion'].append(torch.cat((sd,motion),1).numpy()); blocks['mean_motion'].append(torch.cat((mean,sd,motion),1).numpy())
    return {k:np.concatenate(v) for k,v in blocks.items()}


def new_model():
    # Fixed settings; no hyperparameter search on the existing validation split.
    return make_pipeline(StandardScaler(),PCA(n_components=64,svd_solver='randomized',random_state=42),LogisticRegression(C=.01,solver='lbfgs',max_iter=1000,random_state=42))


def grouped_pilots(train,val,out):
    _,ty,_,_,tg,_=train; _,vy,vids,_,_,_=val; y=ty.numpy(); v=vy.numpy(); groups=np.array(tg)
    tf=features(train); vf=features(val); records=[]
    splits=list(StratifiedGroupKFold(n_splits=3,shuffle=True,random_state=42).split(np.zeros(len(y)),y,groups))
    for ti,hi in splits:
        if set(groups[ti])&set(groups[hi]) or len(np.unique(y[ti]))!=2 or len(np.unique(y[hi]))!=2: raise RuntimeError('Invalid grouped fold')
    for mode in ['mean','motion','mean_motion']:
        X=tf[mode]; V=vf[mode]; oof=np.full(len(y),np.nan)
        print('\nFEATURE MODE:',mode, X.shape,flush=True)
        for fold,(ti,hi) in enumerate(splits,1):
            model=new_model(); model.fit(X[ti],y[ti]); oof[hi]=model.predict_proba(X[hi])[:,1]
            print('Fold',fold,'held-out subjects',len(set(groups[hi])),'At-Risk AP',round(rank_metrics(y[hi],oof[hi])['at_risk_average_precision'],4),flush=True)
        c=score_curve(y,oof); b=best(c); q=budget(c); model=new_model(); model.fit(X,y); p=model.predict_proba(V)[:,1]
        cv=score_curve(v,p); lock=at_threshold(v,p,b['engaged_threshold']); lockq=at_threshold(v,p,q['engaged_threshold']); desc=best(cv); descq=budget(cv)
        row=dict(mode=mode,oof=rank_metrics(y,oof),oof_macro_threshold=b,oof_budget20_threshold=q,validation=rank_metrics(v,p),validation_locked_macro=lock,validation_locked_budget20=lockq,validation_retrospective_best=desc,validation_retrospective_budget20=descq)
        records.append(row); (out/f'{mode}.json').write_text(json.dumps(row,indent=2),encoding='utf-8')
        joblib.dump(model,out/f'{mode}.joblib'); np.savez_compressed(out/f'{mode}_validation_predictions.npz',clip_ids=np.array(vids),labels=v,p_engaged=p)
        print(json.dumps(row,indent=2),flush=True)
    df=pd.DataFrame([dict(mode=r['mode'],oof_AP=r['oof']['at_risk_average_precision'],val_AP=r['validation']['at_risk_average_precision'],val_locked_F1=r['validation_locked_macro']['macro_f1'],val_locked_BA=r['validation_locked_macro']['balanced_accuracy'],val_locked_recall=r['validation_locked_macro']['at_risk_recall'],val_locked_precision=r['validation_locked_macro']['at_risk_precision'],val_locked_budget_fraction=r['validation_locked_budget20']['review_fraction'],val_locked_budget_recall=r['validation_locked_budget20']['at_risk_recall'],val_retrospective_F1=r['validation_retrospective_best']['macro_f1'],val_retrospective_budget20_recall=r['validation_retrospective_budget20']['at_risk_recall']) for r in records])
    df.to_csv(out/'grouped_feature_summary.csv',index=False)
    print('\nGROUPED FEATURE SUMMARY\n'+df.round(4).to_string(index=False),flush=True)


def main():
    a=argparse.ArgumentParser(); a.add_argument('--cache-dir',type=Path,default=Path(r'D:\EngageGuardData\cache\engageguard_mobilenet_v2')); a.add_argument('--splits-dir',type=Path,default=Path(r'D:\EngageGuardData\processed\daisee')); a.add_argument('--results-dir',type=Path,default=Path('experiments/results')); a.add_argument('--raw-manifest',type=Path,default=Path(r'D:\EngageGuardData\raw_training\manifest.json')); a.add_argument('--mode',choices=['all','scores','features'],default='all'); a.add_argument('--threads',type=int,default=4); args=a.parse_args(); torch.set_num_threads(args.threads)
    train=load_split(args,'train'); val=load_split(args,'validation')
    if not train[-1] or not val[-1] or set(train[2])&set(val[2]) or set(train[-2])&set(val[-2]): raise RuntimeError('Subject or clip split integrity failure')
    out=args.results_dir/('feature_review_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True)
    with threadpool_limits(limits=args.threads):
        if args.mode in ['all','scores']: audit_saved(args,val,out)
        if args.mode in ['all','features']: grouped_pilots(train,val,out)
    print('Saved:',out,'; test not accessed. Thresholds based on OOF scores are exploratory, not calibrated probabilities.',flush=True)

if __name__=='__main__': main()
