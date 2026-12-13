"""Train-only MC3-18 pilot; risk-enriched development data, NOT final evaluation."""
import argparse
import csv
import hashlib
import json
import math
import os
import time
from pathlib import Path
from datetime import datetime, timezone

import numpy as np

ROOT = Path(r'D:\EngageGuardData')
SPLITS = ROOT / 'processed' / 'daisee'
CACHE = ROOT / 'cache' / 'mc3_18_two_windows_v1'
FOLDS = Path('experiments/results/dino_compare_20261208_170848_661321/fold_assignments.npz')
SEED = 42


def dataset():
    with (SPLITS/'train'/'manifest.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    ids = np.array([r['clip_id'] for r in rows])
    y = np.array([int(int(r['engagement']) < 2) for r in rows])
    g = np.array([Path(r['video_path']).parent.parent.name for r in rows])
    assert len(rows) == 5358 and y.sum() == 247 and len(set(ids)) == len(ids)
    with np.load(FOLDS, allow_pickle=False) as f:
        lookup = {str(k): i for i,k in enumerate(f['clip_ids'])}
        assert len(lookup) == len(rows) and set(lookup) == set(ids)
        ix = [lookup[k] for k in ids]
        folds = f['fold'][ix]
        assert np.array_equal(1-y, f['labels'][ix])
        assert np.array_equal(g, f['subjects'][ix])
    assert set(folds) == {0,1,2}
    rng = np.random.default_rng(SEED)
    selected = []
    for k in range(3):
        h = folds == k
        assert not (set(g[h]) & set(g[~h]))
        risk = np.flatnonzero(h & (y==1))
        normal = np.flatnonzero(h & (y==0))
        selected.extend(risk.tolist())
        selected.extend(rng.choice(normal, 3*len(risk), replace=False).tolist())
    selected = np.array(sorted(selected))
    return rows, ids, y, g, folds, selected


def targets(fps, count):
    if not math.isfinite(fps) or fps < 15 or count < 16:
        raise ValueError('Unsupported video rate/length')
    # Two short 16-frame windows at approximately 15 fps, at 25% and 75%.
    offsets = (np.arange(16)-7.5)*fps/15
    out = []
    for center in (0.25, 0.75):
        ix = np.rint(center*(count-1)+offsets).astype(int)
        if ix[0]<0 or ix[-1]>=count or len(set(ix))!=16:
            raise ValueError('Video too short for fixed sampling')
        out.append(ix)
    return np.stack(out)


def decode(path):
    import cv2
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise ValueError('Video open failed')
        ix = targets(cap.get(cv2.CAP_PROP_FPS), int(cap.get(cv2.CAP_PROP_FRAME_COUNT)))
        wanted = set(ix.ravel().tolist())
        frames = {}
        for i in range(int(ix.max())+1):
            if not cap.grab():
                raise ValueError('Incomplete source video')
            if i in wanted:
                ok, frame = cap.retrieve()
                if not ok or frame is None:
                    raise ValueError('Decode failed')
                # Preserve aspect ratio while reducing memory; TorchVision transform
                # performs its own resize and center crop afterwards.
                frames[i] = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        return [np.stack([frames[int(i)] for i in a]) for a in ix]
    finally:
        cap.release()


def encoder():
    import torch, torchvision
    from torchvision.models.video import mc3_18, MC3_18_Weights
    if torch.__version__.split('+')[0] != '2.5.1' or torchvision.__version__.split('+')[0] != '0.20.1':
        raise RuntimeError('Expected torch 2.5.1 and torchvision 0.20.1')
    weights = MC3_18_Weights.KINETICS400_V1
    model = mc3_18(weights=weights).eval()
    model.fc = torch.nn.Identity()
    transform = weights.transforms()
    def encode(path):
        seq = decode(path)
        with torch.inference_mode():
            a = [transform(torch.from_numpy(x).permute(0,3,1,2)) for x in seq]
            # Batch one to limit peak RAM.
            out = np.stack([model(x.unsqueeze(0)).cpu().numpy()[0] for x in a]).mean(0)
        if out.shape != (512,) or not np.isfinite(out).all():
            raise ValueError('Unexpected MC3 output')
        return out.astype(np.float32)
    return encode, weights.url


def cached(row, encode, url):
    path = Path(row['video_path'])
    st = path.stat()
    meta = json.dumps({'clip': row['clip_id'], 'source': str(path), 'size':st.st_size,
                       'mtime_ns':st.st_mtime_ns, 'weights':url,
                       'protocol':'MC3-18 torchvision0.20.1 2x16 15fps centers .25 .75 mean fp32 v1'}, sort_keys=True)
    key = hashlib.sha256(meta.encode()).hexdigest()
    p = CACHE/(key+'.npz')
    if p.exists():
        with np.load(p, allow_pickle=False) as f:
            x = f['feature']
            if str(f['meta'].item()) != meta or x.shape != (512,) or not np.isfinite(x).all():
                raise ValueError('Invalid cache record')
            return x, True
    x = encode(path)
    tmp = p.with_suffix('.tmp')
    with tmp.open('wb') as f:
        np.savez_compressed(f, feature=x, meta=np.array(meta))
    os.replace(tmp, p)
    return x, False


def control_features(ids):
    from experiments.geometry_experiments import rows_for, load_geometry
    from experiments.dino_experiments import load_dino
    from experiments.feature_review_experiments_fixed import features
    rows = rows_for(SPLITS, 'train')
    ds = load_dino(rows, ROOT/'cache'/'dinov2_small_v1'/'train', 'train')
    d = features(ds)['mean']; del ds
    geo, _ = load_geometry(rows, ROOT/'cache'/'geometry_v1'/'train', 'train')
    lookup = {r['id']: i for i,r in enumerate(rows)}
    assert len(lookup)==len(rows) and set(ids)==set(lookup)
    ix = [lookup[k] for k in ids]
    return np.concatenate([d,geo], axis=1)[ix]


def compare(base, video, y, groups, folds):
    from sklearn.compose import ColumnTransformer
    from sklearn.pipeline import make_pipeline
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import StandardScaler
    from sklearn.decomposition import PCA
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, roc_auc_score
    from experiments.fusion_nested_selection import build
    from threadpoolctl import threadpool_limits
    data = {'V01_control':base, 'V02_mc3':video, 'V03_combined':np.c_[base,video]}
    def project(n):
        return make_pipeline(StandardScaler(), PCA(n_components=n,random_state=42,svd_solver='randomized'))
    results={name:[] for name in data}
    with threadpool_limits(limits=4):
        for k in range(3):
            t=folds!=k; h=~t
            assert not (set(groups[t])&set(groups[h])) and set(y[t])==set(y[h])=={0,1}
            for name,x in data.items():
                if name=='V01_control':
                    model=build('lr_C0.01',4)
                else:
                    if name=='V02_mc3': prep=project(64)
                    else:
                        prep=ColumnTransformer([
                            ('dino',project(64),slice(0,384)),
                            ('geo',make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler()),slice(384,408)),
                            ('mc3',project(64),slice(408,920))])
                    model=make_pipeline(prep, LogisticRegression(C=.01,max_iter=1000,random_state=42))
                # Existing control uses engaged as positive class; align all models.
                model.fit(x[t],1-y[t]); p=model.predict_proba(x[h])[:,0]
                m={'fold':k,'AP':float(average_precision_score(y[h],p)), 'ROC_AUC':float(roc_auc_score(y[h],p)), 'n':int(h.sum()),'minority':int(y[h].sum())}
                results[name].append(m); print(name,m,flush=True)
    baseline=results['V01_control']
    summary={}
    for name,rs in results.items():
        mean=float(np.mean([m['AP'] for m in rs])); b=float(np.mean([m['AP'] for m in baseline]))
        wins=sum(a['AP']>z['AP'] for a,z in zip(rs,baseline))
        summary[name]={'folds':rs,'mean_fold_AP':mean,'mean_fold_ROC_AUC':float(np.mean([m['ROC_AUC'] for m in rs])), 'wins_vs_control':wins,'AP_gain':mean-b,'advance':name!='V01_control' and wins>=2 and mean-b>=.03}
    return summary


def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['benchmark','pilot'],default='benchmark'); p.add_argument('--threads',type=int,default=4); a=p.parse_args()
    if not 1<=a.threads<=8: p.error('threads must be 1..8')
    os.environ.setdefault('TORCH_HOME',str(ROOT/'pretrained'/'torch'))
    import torch, cv2
    torch.set_num_threads(a.threads); cv2.setNumThreads(1)
    rows,ids,y,g,folds,selected=dataset()
    CACHE.mkdir(parents=True,exist_ok=True)
    print('Planned pilot:',len(selected),'minority:',int(y[selected].sum()),flush=True)
    encode,url=encoder()
    chosen=selected if a.mode=='pilot' else np.random.default_rng(SEED+1).choice(selected,12,replace=False)
    feats=[]; good=[]; errors=[]; times=[]; hits=0
    for j,i in enumerate(chosen,1):
        start=time.perf_counter()
        try:
            x,hit=cached(rows[i],encode,url)
            feats.append(x); good.append(i); hits+=int(hit)
            if not hit: times.append(time.perf_counter()-start)
        except (ValueError,OSError) as exc:
            errors.append({'fold':int(folds[i]),'label':int(y[i]),'reason':str(exc)})
            print('Skipped:',str(exc),flush=True)
        if j<=12 or j%25==0 or j==len(chosen):
            print(f'{j}/{len(chosen)} complete={len(good)} cached={hits} median_new_s={np.median(times) if times else 0:.3f}',flush=True)
    report={'mode':a.mode,'scope':'risk-enriched train-only pilot; no quota or independent validation claims','requested':len(chosen),'complete':len(good),'cached':hits,'errors':errors,'median_uncached_seconds':float(np.median(times)) if times else None,'p95_uncached_seconds':float(np.percentile(times,95)) if times else None,'planned_pilot_clips':len(selected),'test_accessed':False,'validation_accessed':False,'weights':url}
    if a.mode=='pilot':
        good=np.array(good,dtype=int)
        if len(good) < .95*len(chosen) or any(np.sum((folds[good]==k)&(y[good]==c)) < .95*np.sum((folds[chosen]==k)&(y[chosen]==c)) for k in range(3) for c in range(2)):
            report['blocked']='Excess extraction failures overall or within class/fold; inspect source before comparison.'
        else:
            base=control_features(ids)[good]; video=np.stack(feats)
            report['results']=compare(base,video,y[good],g[good],folds[good])
    out=Path('experiments/results')/('mc3_'+a.mode+'_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.json')
    out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2)); print('Saved:',out)

if __name__=='__main__': main()
