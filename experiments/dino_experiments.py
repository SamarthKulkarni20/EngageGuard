"""EngageGuard V3: local frozen DINOv2 extraction and matched grouped feature pilots.
Reference: Oquab et al., TMLR 2024, https://arxiv.org/abs/2304.07193.
No test data access. No external image transfer. Only trusted local model files.
"""
import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
import numpy as np
import pandas as pd
import torch

MODEL = 'facebook/dinov2-small'
REVISION = 'ed25f3a31f01632728cabb09d1542f84ab7b0056'
SHARD = 32
SPLITS = ('train', 'validation')


def dump(path, data):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, indent=2), encoding='utf-8')
    tmp.replace(path)


def save_npz(path, **data):
    tmp = path.with_suffix('.tmp')
    with tmp.open('wb') as f:
        np.savez_compressed(f, **data)
    tmp.replace(path)


def source_rows(root, split):
    if split not in SPLITS:
        raise ValueError('Only train/validation allowed')
    df = pd.read_csv(root / split / 'manifest.csv', dtype={'clip_id': str})
    if not df.clip_id.is_unique:
        raise ValueError('Duplicate IDs')
    rows = []
    for r in df.itertuples(index=False):
        p = PureWindowsPath(r.video_path)
        stem = PureWindowsPath(r.clip_id).stem
        subject = p.parent.parent.name
        if p.stem != stem or p.parent.name != stem or len(subject) != 6 or not subject.isdigit() or not stem.startswith(subject):
            raise ValueError(f'Invalid subject folder: {r.clip_id}')
        paths = sorted(Path(r.frame_dir).glob('frame_*.jpg'))
        if len(paths) != r.frame_count or not 1 <= len(paths) <= 8 or r.engagement not in (0,1,2,3):
            raise ValueError(f'Invalid frame count or label: {r.clip_id}')
        rows.append(dict(id=r.clip_id, subject=subject, label=int(r.engagement >= 2), paths=paths))
    return rows


def signature(rows):
    h = hashlib.sha256()
    for r in rows:
        h.update(json.dumps([r['id'], r['subject'], r['label'], [(str(p.resolve()), p.stat().st_size, p.stat().st_mtime_ns) for p in r['paths']]], ensure_ascii=False).encode())
    return h.hexdigest()


def metadata(rows, split):
    return dict(model=MODEL, revision=REVISION, split=split, signature=signature(rows), count=len(rows), shard_size=SHARD, resolution=[224,224], center_crop=False, representation='last_hidden_state CLS', storage='float16', padding='repeat final frame')


def read_shard(path, rows):
    with np.load(path, allow_pickle=False) as d:
        ids = d['clip_ids']; y = d['labels']; n = d['lengths']; x = d['features']
    if (ids.tolist() != [r['id'] for r in rows] or y.tolist() != [r['label'] for r in rows] or n.tolist() != [len(r['paths']) for r in rows] or x.shape != (len(rows),8,384) or x.dtype != np.float16 or not np.isfinite(x).all()):
        raise ValueError(f'Shard mismatch: {path}')
    for a,k in zip(x,n):
        if not np.all(a[k:] == a[k-1]):
            raise ValueError(f'Padding mismatch: {path}')
    return x


def extract_shards(rows, folder, split, encode, batch_size):
    folder.mkdir(parents=True, exist_ok=True)
    meta = metadata(rows, split)
    mp = folder / 'metadata.json'
    if mp.exists():
        if json.loads(mp.read_text(encoding='utf-8')) != meta:
            raise ValueError(f'Cache provenance mismatch: {folder}; use a new cache directory')
    else:
        if list(folder.glob('*.npz')):
            raise ValueError('Existing shards without metadata')
        dump(mp, meta)
    start = time.perf_counter()
    for i in range(0,len(rows),SHARD):
        group = rows[i:i+SHARD]
        dest = folder / f'{i:06d}.npz'
        if dest.exists():
            read_shard(dest, group)
        else:
            paths = [p for r in group for p in r['paths']]
            encoded = np.concatenate([encode(paths[j:j+batch_size]) for j in range(0,len(paths),batch_size)])
            if encoded.shape != (len(paths),384) or not np.isfinite(encoded).all():
                raise ValueError('Invalid encoder output')
            encoded = encoded.astype(np.float16)
            if not np.isfinite(encoded).all():
                raise ValueError('Float16 conversion overflow')
            x = np.empty((len(group),8,384),dtype=np.float16)
            offset=0
            for k,r in enumerate(group):
                n=len(r['paths']); x[k,:n]=encoded[offset:offset+n]; x[k,n:]=x[k,n-1]; offset+=n
            save_npz(dest, features=x, clip_ids=np.array([r['id'] for r in group]), labels=np.array([r['label'] for r in group]), lengths=np.array([len(r['paths']) for r in group]))
            read_shard(dest, group)
        if i % (SHARD*4) == 0 or i+SHARD>=len(rows):
            print(f'{split}: {min(i+SHARD,len(rows))}/{len(rows)} clips verified; session elapsed {time.perf_counter()-start:.1f}s',flush=True)
    print(f'{split}: complete',flush=True)


def load_dino(rows, folder, split):
    if json.loads((folder/'metadata.json').read_text(encoding='utf-8')) != metadata(rows,split):
        raise ValueError('Cache metadata mismatch')
    x = np.concatenate([read_shard(folder/f'{i:06d}.npz',rows[i:i+SHARD]) for i in range(0,len(rows),SHARD)])
    return torch.from_numpy(x),torch.tensor([r['label'] for r in rows]),[r['id'] for r in rows],torch.tensor([len(r['paths']) for r in rows]),[r['subject'] for r in rows],True


def encoder():
    from PIL import Image
    from transformers import AutoImageProcessor, AutoModel
    processor=AutoImageProcessor.from_pretrained(MODEL,revision=REVISION,local_files_only=True,use_fast=False)
    model=AutoModel.from_pretrained(MODEL,revision=REVISION,local_files_only=True,use_safetensors=True).eval()
    if model.config.hidden_size != 384:
        raise ValueError('Unexpected embedding dimension')
    def encode(paths):
        images=[]
        for path in paths:
            with Image.open(path) as im:
                images.append(im.convert('RGB'))
        inputs=processor(images=images,do_resize=True,size={'height':224,'width':224},do_center_crop=False,return_tensors='pt')
        with torch.inference_mode():
            return model(**inputs).last_hidden_state[:,0,:].cpu().numpy()
    return encode


def align(data, ids):
    x,y,old,n,g,verified=data
    if not verified or len(set(old))!=len(old) or set(ids)!=set(old):
        raise ValueError('Cross-encoder ID mismatch')
    index={k:i for i,k in enumerate(old)}; order=[index[k] for k in ids]
    return x[order],y[order],ids,n[order],[g[i] for i in order],verified


def compare(args, rows):
    import joblib
    from sklearn.model_selection import StratifiedGroupKFold
    from threadpoolctl import threadpool_limits
    from experiments.architecture_experiments import load_split
    from experiments.feature_review_experiments_fixed import features,new_model,rank_metrics,score_curve,best,budget,at_threshold
    # Reference ordering matches previous MobileNetV2 grouped runs exactly.
    out=args.results_dir/('dino_compare_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True)
    records=[]; reference=None; folds=None
    with threadpool_limits(limits=args.threads):
        for name in ('mobilenet','dinov2'):
            data=[]
            for split in SPLITS:
                if name=='mobilenet':
                    ds=load_split(SimpleNamespace(cache_dir=args.mobile_cache,splits_dir=args.splits_dir),split)
                else:
                    ds=load_dino(rows[split],args.dino_cache/split,split)
                if reference is not None:
                    ds=align(ds,reference[split][0])
                    if not np.array_equal(ds[1].numpy(),reference[split][1]) or ds[4]!=reference[split][2] or not np.array_equal(ds[3].numpy(),reference[split][3]):
                        raise ValueError('Cross-encoder label, subject, or frame-count mismatch')
                data.append((features(ds),ds[2],ds[1].numpy().copy(),ds[4],ds[3].numpy().copy()))
                del ds
            tf,ids,y,g,n=data[0]; vf,vids,v,vg,vn=data[1]; g=np.array(g); vg=np.array(vg)
            if set(ids)&set(vids) or set(g)&set(vg):
                raise ValueError('Split overlap')
            if reference is None:
                reference={s:(d[1],d[2],list(d[3]),d[4]) for s,d in zip(SPLITS,data)}
                folds=list(StratifiedGroupKFold(n_splits=3,shuffle=True,random_state=42).split(np.zeros(len(y)),y,g))
                for ti,hi in folds:
                    if set(g[ti])&set(g[hi]) or len(np.unique(y[ti]))!=2 or len(np.unique(y[hi]))!=2:
                        raise ValueError('Invalid fold')
                fold_ids=np.full(len(y),-1,dtype=int)
                for k,(_,hi) in enumerate(folds): fold_ids[hi]=k
                if (fold_ids<0).any(): raise ValueError('Incomplete folds')
                save_npz(out/'fold_assignments.npz',clip_ids=np.array(ids),subjects=g,labels=y,fold=fold_ids)
            for mode in ('mean','motion','mean_motion'):
                X,V=tf[mode],vf[mode]; oof=np.full(len(y),np.nan); fold_metrics=[]
                for k,(ti,hi) in enumerate(folds,1):
                    m=new_model(); m.fit(X[ti],y[ti]); oof[hi]=m.predict_proba(X[hi])[:,1]
                    fold_metrics.append(dict(fold=k,**rank_metrics(y[hi],oof[hi])))
                t=best(score_curve(y,oof))['engaged_threshold']; m=new_model(); m.fit(X,y); p=m.predict_proba(V)[:,1]
                lock=at_threshold(v,p,t); q=budget(score_curve(v,p)); key=f'{name}_{mode}'
                r=dict(model=name,representation=mode,oof_AP=rank_metrics(y,oof)['at_risk_average_precision'],val_AP=rank_metrics(v,p)['at_risk_average_precision'],val_ROC_AUC=rank_metrics(v,p)['at_risk_roc_auc'],val_locked_F1=lock['macro_f1'],val_locked_BA=lock['balanced_accuracy'],val_locked_recall=lock['at_risk_recall'],val_budget20_recall=q['at_risk_recall'],val_budget20_precision=q['at_risk_precision'],val_budget20_flagged=int(q['tp']+q['fp']))
                records.append(r); print(json.dumps(r),flush=True)
                dump(out/f'{key}.json',dict(summary=r,fold_metrics=fold_metrics,locked=lock,budget20=q))
                joblib.dump(m,out/f'{key}.joblib')
                save_npz(out/f'{key}_oof_predictions.npz',clip_ids=np.array(ids),subjects=g,labels=y,p_engaged=oof)
                save_npz(out/f'{key}_validation_predictions.npz',clip_ids=np.array(vids),subjects=vg,labels=v,p_engaged=p)
            del data,tf,vf,X,V
    pd.DataFrame(records).to_csv(out/'comparison_summary.csv',index=False)
    dump(out/'protocol.json',dict(model=MODEL,revision=REVISION,folds=3,seed=42,pca=64,logistic_C=.01,review_budget=.2,scope='exploratory train/validation only',scores_calibrated=False))
    print(pd.DataFrame(records).round(4).to_string(index=False),flush=True); print('Saved:',out,flush=True)


def main():
    a=argparse.ArgumentParser(); a.add_argument('--mode',choices=['extract','compare'],required=True); a.add_argument('--splits-dir',type=Path,default=Path(r'D:\EngageGuardData\processed\daisee')); a.add_argument('--dino-cache',type=Path,default=Path(r'D:\EngageGuardData\cache\dinov2_small_v1')); a.add_argument('--mobile-cache',type=Path,default=Path(r'D:\EngageGuardData\cache\engageguard_mobilenet_v2')); a.add_argument('--results-dir',type=Path,default=Path('experiments/results')); a.add_argument('--batch-size',type=int,default=4); a.add_argument('--threads',type=int,default=4); args=a.parse_args()
    if args.batch_size<1 or args.threads<1: raise ValueError('Positive batch size and thread count required')
    torch.set_num_threads(args.threads)
    rows={s:source_rows(args.splits_dir,s) for s in SPLITS}
    if set(r['subject'] for r in rows['train'])&set(r['subject'] for r in rows['validation']) or set(r['id'] for r in rows['train'])&set(r['id'] for r in rows['validation']): raise ValueError('Split overlap')
    if args.mode=='extract':
        enc=encoder()
        for s in SPLITS: extract_shards(rows[s],args.dino_cache/s,s,enc,args.batch_size)
    else: compare(args,rows)
    print('Done. Test not accessed.',flush=True)

if __name__=='__main__': main()
