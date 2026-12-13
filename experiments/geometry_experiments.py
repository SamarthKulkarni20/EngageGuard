"""Local DAiSEE geometry pilot: aggregate cues only, no raw landmarks retained.
Kartynnik et al. (2019), arXiv:1907.06724; Soukupova and Cech (2016), EAR.
No test access. No inference of gaze, emotions, comprehension or misconduct.
"""
import argparse
import csv
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
import numpy as np

SPLITS = ('train', 'validation')
SHARD = 32
CUES = ('eye_aperture','mouth_aperture','nose_horizontal_offset','nose_vertical_offset',
        'face_center_x','face_center_y','eye_span','eye_line_angle')
DIM = 3 * len(CUES)
VERSION = 'geometry_v1_mp_0.10.21'


def rows_for(root, split):
    if split not in SPLITS: raise ValueError('Forbidden split')
    with (root / split / 'manifest.csv').open(encoding='utf-8-sig', newline='') as f:
        data = list(csv.DictReader(f))
    rows = []
    for r in data:
        clip = r['clip_id']; p = PureWindowsPath(r['video_path']); stem = PureWindowsPath(clip).stem
        subject = p.parent.parent.name
        paths = sorted(Path(r['frame_dir']).glob('frame_*.jpg'))
        label = int(r['engagement'])
        if p.stem != stem or p.parent.name != stem or not subject.isdigit() or len(subject)!=6 or not stem.startswith(subject) or len(paths)!=int(r['frame_count']) or not 1<=len(paths)<=8 or label not in range(4):
            raise ValueError(f'Bad manifest record: {clip}')
        rows.append(dict(id=clip, subject=subject, label=int(label>=2), paths=paths))
    if len({r['id'] for r in rows})!=len(rows): raise ValueError('Duplicate clips')
    return rows


def geom(points, width, height):
    # MediaPipe normalized coordinates -> pixel coordinates for aspect ratios.
    p = np.asarray(points, dtype=float)[:, :2] * [width, height]
    if p.shape[0]<468 or not np.isfinite(p).all(): return None
    dist = lambda a,b: np.linalg.norm(p[a]-p[b])
    span = dist(33,263)
    if span < 5 or min(dist(33,133),dist(362,263),dist(61,291))<2: return None
    def ear(a,b,c,d,e,f): return (dist(b,f)+dist(c,e))/(2*dist(a,d))
    eye = (ear(33,160,158,133,153,144)+ear(362,385,387,263,373,380))/2
    center = (p[33]+p[263])/2
    axis = (p[263]-p[33])/span
    perpendicular = np.array([-axis[1],axis[0]])
    nose = (p[1]-center)/span
    result = np.array([eye,dist(13,14)/dist(61,291),nose@axis,nose@perpendicular,
                       center[0]/width,center[1]/height,span/width,np.arctan2(axis[1],axis[0])])
    return result if np.isfinite(result).all() else None


def summarize(samples):
    a = np.full((len(samples),len(CUES)),np.nan)
    for i,s in enumerate(samples):
        if s is not None: a[i] = s
    valid = np.isfinite(a).all(axis=1)
    n = int(valid.sum())
    x = np.full(DIM,np.nan,dtype=np.float32)
    if n>=2:
        x[:len(CUES)] = a[valid].mean(axis=0)
        x[len(CUES):2*len(CUES)] = a[valid].std(axis=0)
    pairs = valid[:-1]&valid[1:]
    if pairs.any(): x[2*len(CUES):] = np.abs(np.diff(a,axis=0)[pairs]).mean(axis=0)
    return x, n/len(samples)


def metadata(rows, split):
    h = hashlib.sha256()
    for r in rows:
        h.update(json.dumps([r['id'],r['subject'],r['label'],[(str(p.resolve()),p.stat().st_size,p.stat().st_mtime_ns) for p in r['paths']]]).encode())
    return dict(version=VERSION,split=split,count=len(rows),signature=h.hexdigest(),shard_size=SHARD,cues=list(CUES),stats=['mean','std','adjacent_abs_difference'],min_detection_confidence=.5,static_image_mode=True,max_num_faces=2,refine_landmarks=False)


def save_npz(path, **data):
    tmp=path.with_suffix('.tmp')
    with tmp.open('wb') as f: np.savez_compressed(f,**data)
    tmp.replace(path)


def verify(path, rows):
    with np.load(path,allow_pickle=False) as d:
        ids=d['clip_ids']; y=d['labels']; g=d['subjects']; x=d['features']; coverage=d['coverage']
    if ids.tolist()!=[r['id'] for r in rows] or y.tolist()!=[r['label'] for r in rows] or g.tolist()!=[r['subject'] for r in rows] or x.shape!=(len(rows),DIM) or np.isinf(x).any() or coverage.shape!=(len(rows),) or not np.isfinite(coverage).all() or ((coverage<0)|(coverage>1)).any():
        raise ValueError(f'Geometry shard mismatch: {path}')
    return x,coverage


def extract(rows, folder, split, encode):
    folder.mkdir(parents=True,exist_ok=True)
    meta=metadata(rows,split); mp=folder/'metadata.json'
    if mp.exists():
        if json.loads(mp.read_text())!=meta: raise ValueError('Geometry cache provenance mismatch')
    else:
        if list(folder.glob('*.npz')): raise ValueError('Shards without metadata')
        tmp=mp.with_suffix('.tmp'); tmp.write_text(json.dumps(meta,indent=2)); tmp.replace(mp)
    start=time.perf_counter(); quality=[]
    for i in range(0,len(rows),SHARD):
        group=rows[i:i+SHARD]; dest=folder/f'{i:06d}.npz'
        if not dest.exists():
            pairs=[summarize([encode(p) for p in r['paths']]) for r in group]
            save_npz(dest,clip_ids=np.array([r['id'] for r in group]),labels=np.array([r['label'] for r in group]),subjects=np.array([r['subject'] for r in group]),features=np.stack([a for a,b in pairs]),coverage=np.array([b for a,b in pairs]))
        _,c=verify(dest,group); quality.extend(c.tolist())
        if i%(4*SHARD)==0 or i+SHARD>=len(rows): print(f'{split}: {min(i+SHARD,len(rows))}/{len(rows)} clips; elapsed={time.perf_counter()-start:.1f}s',flush=True)
    print(f'{split}: complete; mean valid-frame coverage={np.mean(quality):.4f}; no valid frames={sum(q==0 for q in quality)}',flush=True)


def load_geometry(rows,folder,split):
    if json.loads((folder/'metadata.json').read_text())!=metadata(rows,split): raise ValueError('Geometry cache provenance mismatch')
    chunks=[verify(folder/f'{i:06d}.npz',rows[i:i+SHARD]) for i in range(0,len(rows),SHARD)]
    return np.concatenate([x for x,c in chunks]),np.concatenate([c for x,c in chunks])


def run_extract(args,rows):
    import cv2
    import mediapipe as mp
    if mp.__version__!='0.10.21': raise ValueError('Use pinned MediaPipe 0.10.21')
    cv2.setNumThreads(1)
    with mp.solutions.face_mesh.FaceMesh(static_image_mode=True,max_num_faces=2,refine_landmarks=False,min_detection_confidence=.5) as mesh:
        def encode(path):
            im=cv2.imdecode(np.fromfile(str(path),dtype=np.uint8),cv2.IMREAD_COLOR)
            if im is None: raise ValueError(f'Unreadable frame: {path}')
            h,w=im.shape[:2]; res=mesh.process(cv2.cvtColor(im,cv2.COLOR_BGR2RGB))
            if not res.multi_face_landmarks or len(res.multi_face_landmarks)!=1: return None
            p=np.array([(l.x,l.y) for l in res.multi_face_landmarks[0].landmark]); return geom(p,w,h)
        if args.mode=='pilot':
            rng=np.random.default_rng(42); group=[rows['train'][i] for i in rng.choice(len(rows['train']),32,replace=False)]
            start=time.perf_counter(); n=sum(len(r['paths']) for r in group)
            result=[summarize([encode(p) for p in r['paths']]) for r in group]; elapsed=time.perf_counter()-start
            print(json.dumps(dict(clips=len(group),frames=n,elapsed_seconds=elapsed,seconds_per_frame=elapsed/n,mean_clip_coverage=float(np.mean([c for x,c in result])),no_valid_frames=sum(c==0 for x,c in result),estimated_full_minutes=elapsed/n*sum(len(r['paths']) for s in SPLITS for r in rows[s])/60),indent=2),flush=True)
        else:
            for s in SPLITS: extract(rows[s],args.geometry_cache/s,s,encode)


def pipeline(mode,dino_dim=384):
    from sklearn.compose import ColumnTransformer
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.impute import SimpleImputer
    from sklearn.decomposition import PCA
    from sklearn.linear_model import LogisticRegression
    dino=make_pipeline(StandardScaler(),PCA(n_components=64,svd_solver='randomized',random_state=42))
    geo=make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler())
    lr=LogisticRegression(C=.01,solver='lbfgs',max_iter=1000,random_state=42)
    if mode=='dino_mean': return make_pipeline(dino,lr)
    if mode in ('geometry','quality_only'): return make_pipeline(geo,lr)
    if mode=='fusion': return make_pipeline(ColumnTransformer([('dino',dino,slice(0,dino_dim)),('geo',geo,slice(dino_dim,None))]),lr)
    raise ValueError(mode)


def compare(args,rows):
    import pandas as pd
    import joblib
    from threadpoolctl import threadpool_limits
    from experiments.dino_experiments import load_dino
    from experiments.feature_review_experiments_fixed import features,rank_metrics,score_curve,best,budget,at_threshold
    order={}; blocks={}; labels={}; groups={}
    for s in SPLITS:
        rs=rows[s]; ids=[r['id'] for r in rs]; order[s]=np.array(ids); labels[s]=np.array([r['label'] for r in rs]); groups[s]=np.array([r['subject'] for r in rs]); ds=load_dino(rs,args.dino_cache/s,s)
        d=features(ds)['mean']; del ds
        g,c=load_geometry(rs,args.geometry_cache/s,s)
        blocks[s]={'dino_mean':d,'geometry':g,'fusion':np.concatenate([d,g],axis=1),'quality_only':c[:,None]}
        print(s,'coverage by binary label:',{str(k):float(c[labels[s]==k].mean()) for k in (0,1)},'clips with zero coverage:',int((c==0).sum()),flush=True)
    with np.load(args.comparison_run/'fold_assignments.npz',allow_pickle=False) as f:
        ids=f['clip_ids']; fold=f['fold']; y=f['labels']; subjects=f['subjects']
    if len(set(ids))!=len(ids) or set(ids)!=set(order['train']): raise ValueError('Fold IDs mismatch')
    index={k:i for i,k in enumerate(ids)}; ix=[index[k] for k in order['train']]; fold=fold[ix]
    if not np.array_equal(y[ix],labels['train']) or not np.array_equal(subjects[ix],groups['train']) or set(fold)!={0,1,2}: raise ValueError('Fold provenance mismatch')
    # Preserve original classifier fit order (randomized PCA is order-sensitive).
    with np.load(args.comparison_run/'dinov2_mean_validation_predictions.npz',allow_pickle=False) as old:
        val_order=old['clip_ids'].copy()
    for s,target in [('train',ids),('validation',val_order)]:
        lookup={k:i for i,k in enumerate(order[s])}
        if len(set(target))!=len(target) or set(target)!=set(order[s]): raise ValueError('Reference ordering mismatch')
        j=[lookup[k] for k in target]
        blocks[s]={k:x[j] for k,x in blocks[s].items()}; labels[s]=labels[s][j]; groups[s]=groups[s][j]; order[s]=order[s][j]
        if s=='train': fold=fold[j]
    y=labels['train']; v=labels['validation']; g=groups['train']; folds=[]
    for k in range(3):
        t=np.flatnonzero(fold!=k); h=np.flatnonzero(fold==k)
        if set(g[t])&set(g[h]) or len(np.unique(y[t]))!=2 or len(np.unique(y[h]))!=2: raise ValueError('Bad grouped fold')
        folds.append((t,h))
    out=args.results_dir/('geometry_compare_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True)
    records=[]
    with threadpool_limits(limits=args.threads):
        for mode in ('dino_mean','geometry','fusion','quality_only'):
            X=blocks['train'][mode]; V=blocks['validation'][mode]; oof=np.full(len(y),np.nan)
            for t,h in folds:
                m=pipeline(mode); m.fit(X[t],y[t]); oof[h]=m.predict_proba(X[h])[:,1]
            th=best(score_curve(y,oof))['engaged_threshold']; m=pipeline(mode); m.fit(X,y); p=m.predict_proba(V)[:,1]
            if mode=='dino_mean':
                with np.load(args.comparison_run/'dinov2_mean_validation_predictions.npz',allow_pickle=False) as old:
                    old_ids=old['clip_ids']; oldp=old['p_engaged']; oldy=old['labels']
                oi={k:i for i,k in enumerate(old_ids)}
                if len(oi)!=len(old_ids) or set(oi)!=set(order['validation']): raise ValueError('Old DINO prediction IDs mismatch')
                i=[oi[k] for k in order['validation']]
                if not np.array_equal(oldy[i],v) or not np.allclose(oldp[i],p,atol=1e-4,rtol=1e-4): raise ValueError('DINO control not reproduced: check row order and settings')
            lock=at_threshold(v,p,th); b=budget(score_curve(v,p)); r=dict(mode=mode,oof_AP=rank_metrics(y,oof)['at_risk_average_precision'],val_AP=rank_metrics(v,p)['at_risk_average_precision'],val_locked_F1=lock['macro_f1'],val_locked_BA=lock['balanced_accuracy'],val_locked_recall=lock['at_risk_recall'],val_budget20_recall=b['at_risk_recall'],val_budget20_precision=b['at_risk_precision'],val_budget20_flagged=int(b['tp']+b['fp']))
            records.append(r); print(json.dumps(r),flush=True)
            joblib.dump(m,out/f'{mode}.joblib')
            for suffix,s,pred in [('oof','train',oof),('validation','validation',p)]: save_npz(out/f'{mode}_{suffix}_predictions.npz',clip_ids=order[s],labels=labels[s],subjects=groups[s],p_engaged=pred)
            (out/f'{mode}.json').write_text(json.dumps(dict(summary=r,locked=lock,budget20=b),indent=2))
    pd.DataFrame(records).to_csv(out/'geometry_summary.csv',index=False)
    (out/'protocol.json').write_text(json.dumps(dict(version=VERSION,cues=CUES,fold_source=str(args.comparison_run),C=.01,pca_dino=64,scope='exploratory train/validation only',scores_calibrated=False),indent=2))
    print(pd.DataFrame(records).round(4).to_string(index=False),flush=True); print('Saved:',out,flush=True)


def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['pilot','extract','compare'],required=True); p.add_argument('--splits-dir',type=Path,default=Path(r'D:\EngageGuardData\processed\daisee')); p.add_argument('--geometry-cache',type=Path,default=Path(r'D:\EngageGuardData\cache\geometry_v1')); p.add_argument('--dino-cache',type=Path,default=Path(r'D:\EngageGuardData\cache\dinov2_small_v1')); p.add_argument('--comparison-run',type=Path,default=Path('experiments/results/dino_compare_20261208_170848_661321')); p.add_argument('--results-dir',type=Path,default=Path('experiments/results')); p.add_argument('--threads',type=int,default=4); args=p.parse_args()
    rows={s:rows_for(args.splits_dir,s) for s in SPLITS}
    for key in ('subject','id'):
        if set(r[key] for r in rows['train'])&set(r[key] for r in rows['validation']): raise ValueError('Split overlap')
    if args.mode=='compare':
        import torch
        torch.set_num_threads(args.threads); compare(args,rows)
    else: run_extract(args,rows)
    print('Done. Test not accessed.',flush=True)

if __name__=='__main__': main()
