"""Local-only MC3-18 tail adaptation. Same 988 train-only clips/folds as prior pilot.
No network, validation/test access, app changes, or checkpoint deployment.
"""
import copy
import hashlib
import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
from torch import nn
from sklearn.metrics import (average_precision_score, roc_auc_score,
    balanced_accuracy_score, f1_score, recall_score, precision_score)

from experiments.video_encoder_pilot import dataset, decode, ROOT

SEED = 42
SHAPE = (2, 512, 16, 7, 7)
EPOCHS = 4
BATCH = 2
ACCUM = 4
CONTROL = np.array([.4161125680977518,.3553874177337488,.373445416767068])
COMBINED = np.array([.46220963825882855,.3258076898761195,.3863896131147767])
CACHE = ROOT / 'cache' / 'mc3_18_prefix_layer4_0_fp16_v1'


def seed():
    torch.manual_seed(SEED)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def cache_path(row, checkpoint_hash):
    source = Path(row['video_path'])
    st = source.stat()
    key = json.dumps({'id':row['clip_id'], 'source':str(source), 'bytes':st.st_size,
        'mtime_ns':st.st_mtime_ns, 'sha256':checkpoint_hash,
        'protocol':'torch2.5.1 torchvision0.20.1 MC3 prefix through layer4[0], 2x16 at 15fps, centers .25/.75, fp16 v1'}, sort_keys=True)
    return CACHE / (hashlib.sha256(key.encode()).hexdigest()+'.npy')


def read_cache(path):
    x = np.load(path, allow_pickle=False)
    if x.shape != SHAPE or x.dtype != np.float16 or not np.isfinite(x).all():
        raise ValueError(f'Invalid activation cache: {path}')
    return x


def extract_one(row, path, prefix, transform):
    if path.exists():
        read_cache(path)
        return True
    out = []
    with torch.no_grad():
        for frames in decode(Path(row['video_path'])):
            x = transform(torch.from_numpy(frames).permute(0,3,1,2)).unsqueeze(0)
            out.append(prefix(x).squeeze(0).half().numpy())
    arr = np.stack(out)
    if arr.shape != SHAPE or arr.dtype != np.float16 or not np.isfinite(arr).all():
        raise ValueError('Unexpected prefix output')
    tmp = path.with_suffix('.tmp')
    with tmp.open('wb') as f:
        np.save(f, arr, allow_pickle=False)
    os.replace(tmp, path)
    return False


def batches(ix, size=BATCH):
    for start in range(0,len(ix),size):
        yield ix[start:start+size]


def batch_data(paths, ix, view):
    # Only two clips are in memory; no entire-cache allocation.
    return torch.from_numpy(np.stack([read_cache(paths[int(j)])[view] for j in ix])).float()


def predict(tail, head, paths, ix):
    tail.eval(); head.eval()
    all_views=[]
    with torch.no_grad():
        for view in (0,1):
            probs=[]
            for j in batches(ix):
                z = tail(batch_data(paths,j,view)).mean(dim=(2,3,4))
                probs.extend(torch.softmax(head(z),dim=1)[:,1].numpy().tolist())
            all_views.append(probs)
    p=np.mean(all_views,axis=0)
    assert np.isfinite(p).all()
    return p


def metrics(y,p):
    pred=(p>=.5).astype(int)
    count=max(1,int(np.floor(.20*len(y))))
    top=np.argsort(-p,kind='stable')[:count]
    return {'AP':float(average_precision_score(y,p)), 'ROC_AUC':float(roc_auc_score(y,p)),
        'balanced_accuracy_at_0.5':float(balanced_accuracy_score(y,pred)),
        'macro_F1_at_0.5':float(f1_score(y,pred,average='macro',zero_division=0)),
        'minority_recall_at_0.5':float(recall_score(y,pred,zero_division=0)),
        'minority_precision_at_0.5':float(precision_score(y,pred,zero_division=0)),
        'budget20_recall':float(y[top].sum()/y.sum()),
        'budget20_precision':float(y[top].sum()/count), 'budget20_count':count,
        'n':len(y), 'minority':int(y.sum())}


def fit(initial_tail, paths, y, t, h, adapt, k):
    seed()
    tail=copy.deepcopy(initial_tail).eval() # BatchNorm statistics remain frozen.
    for q in tail.parameters(): q.requires_grad=adapt
    head=nn.Linear(512,2)
    groups=[{'params':head.parameters(),'lr':3e-4}]
    if adapt: groups.append({'params':tail.parameters(),'lr':1e-5})
    opt=torch.optim.AdamW(groups,weight_decay=.01)
    params=[q for group in opt.param_groups for q in group['params']]
    # Match initial state for frozen and adapted runs.
    tracked=next(tail.parameters()); before=tracked.detach().clone()
    w=torch.tensor([1.,np.sqrt((y[t]==0).sum()/(y[t]==1).sum())],dtype=torch.float32)
    name='adapt_last_block' if adapt else 'frozen_head'
    started=time.perf_counter(); history=[]; updates=0
    for epoch in range(EPOCHS):
        order=np.random.default_rng(SEED+epoch).permutation(t)
        # Accumulate four microbatches; exact normalization for short final group.
        losses=[]
        for group_no,group in enumerate(batches(order,BATCH*ACCUM),1):
            opt.zero_grad(set_to_none=True)
            denom=float(w[torch.from_numpy(y[group])].sum())
            for ix in batches(group):
                x=batch_data(paths,ix,epoch%2); labels=torch.from_numpy(y[ix]).long()
                with torch.set_grad_enabled(adapt):
                    z=tail(x).mean(dim=(2,3,4))
                loss=nn.functional.cross_entropy(head(z),labels,weight=w,reduction='sum')
                if not torch.isfinite(loss): raise RuntimeError('Nonfinite loss')
                (loss/denom).backward()
                losses.append(float(loss.detach())/len(ix))
            nn.utils.clip_grad_norm_(params,1.,error_if_nonfinite=True)
            opt.step(); updates+=1
            if group_no%50==0:
                print(f'fold {k} {name} epoch {epoch+1}/{EPOCHS} update {group_no}/{(len(t)+BATCH*ACCUM-1)//(BATCH*ACCUM)}',flush=True)
        history.append(float(np.mean(losses)))
        print(f'fold {k} {name} epoch {epoch+1}/{EPOCHS} weighted_loss={history[-1]:.5f}',flush=True)
    delta=float((tracked.detach()-before).abs().max())
    if not np.isfinite(delta) or (adapt and delta<=0) or (not adapt and delta!=0):
        raise RuntimeError('Encoder update verification failed')
    p=predict(tail,head,paths,h)
    return {'fold':k,**metrics(y[h],p),'optimizer_updates':updates,
        'tracked_encoder_max_abs_delta':delta,'weighted_loss_history':history,
        'seconds':time.perf_counter()-started}


def summary(results):
    out={}
    for name,rs in results.items():
        ap=np.array([r['AP'] for r in rs]); diff=ap-CONTROL
        out[name]={'mean_AP':float(ap.mean()),'gain_vs_control':float(diff.mean()),
          'wins_vs_control':int((diff>0).sum()),'worst_fold_delta':float(diff.min()),
          'gain_vs_combined_linear':float((ap-COMBINED).mean()),
          **{'mean_'+key:float(np.mean([r[key] for r in rs])) for key in
             ('ROC_AUC','balanced_accuracy_at_0.5','macro_F1_at_0.5','minority_recall_at_0.5','minority_precision_at_0.5','budget20_recall','budget20_precision')}}
    a=out['adapt_last_block']; a['gain_vs_frozen_head']=a['mean_AP']-out['frozen_head']['mean_AP']
    a['advance']=bool(a['mean_AP']>=CONTROL.mean()+.03 and a['wins_vs_control']>=2 and a['worst_fold_delta']>=-.02 and a['gain_vs_combined_linear']>0 and a['gain_vs_frozen_head']>0)
    return out


def save(report,out):
    tmp=out.with_suffix('.tmp')
    tmp.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    os.replace(tmp,out)


def main():
    import cv2, torchvision
    from torchvision.models.video import mc3_18, MC3_18_Weights
    if torch.__version__.split('+')[0]!='2.5.1' or torchvision.__version__.split('+')[0]!='0.20.1':
        raise RuntimeError('Use original .venv: torch 2.5.1 / torchvision 0.20.1')
    torch.set_num_threads(4); cv2.setNumThreads(1); seed()
    rows,ids,y,g,folds,selected=dataset()
    assert len(selected)==988 and int(y[selected].sum())==247 and len(set(g[selected]))==67
    y=y[selected].astype(np.int64); g=g[selected]; folds=folds[selected]
    rows=[rows[i] for i in selected]
    for k,n,r in [(0,260,65),(1,480,120),(2,248,62)]:
        h=folds==k
        assert int(h.sum())==n and int(y[h].sum())==r and not (set(g[h])&set(g[~h]))
    # Only load the already cached checkpoint; no internet fallback.
    ckpt=ROOT/'pretrained'/'torch'/'hub'/'checkpoints'/'mc3_18-a90a0ba3.pth'
    if not ckpt.is_file(): raise FileNotFoundError(ckpt)
    ckhash=digest(ckpt)
    if not ckhash.startswith('a90a0ba3'): raise RuntimeError('Checkpoint hash mismatch')
    weights=MC3_18_Weights.KINETICS400_V1
    model=mc3_18(weights=None).eval()
    model.load_state_dict(torch.load(ckpt,map_location='cpu',weights_only=True))
    for q in model.parameters(): q.requires_grad=False
    prefix=nn.Sequential(model.stem,model.layer1,model.layer2,model.layer3,model.layer4[0]).eval()
    initial_tail=copy.deepcopy(model.layer4[1]).eval()
    transform=weights.transforms()
    CACHE.mkdir(parents=True,exist_ok=True)
    paths=[cache_path(row,ckhash) for row in rows]
    if len(set(paths))!=988: raise RuntimeError('Repeated cache key')
    missing=sum(not p.exists() for p in paths)
    needed=missing*(int(np.prod(SHAPE))*2+1024)
    if shutil.disk_usage(CACHE).free<needed+512*1024**2: raise RuntimeError('Insufficient free disk space')
    print(f'Cache audit: 988 clips, 247 minority, 67 subjects, 3 disjoint folds. Existing {988-missing}, missing {missing}.',flush=True)
    started=time.perf_counter(); hits=0
    for i,(row,path) in enumerate(zip(rows,paths),1):
        hits+=int(extract_one(row,path,prefix,transform))
        if i<=4 or i%50==0 or i==988:
            print(f'Activation cache {i}/988 | hits={hits} | elapsed={(time.perf_counter()-started)/60:.2f} min',flush=True)
    elapsed=time.perf_counter()-started
    del model,prefix,transform
    result_dir=Path('experiments/results'); result_dir.mkdir(parents=True,exist_ok=True)
    out=result_dir/('mc3_local_adaptation_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.json')
    results={'frozen_head':[],'adapt_last_block':[]}
    report={'scope':'988 enriched train-only development pilot, not final quota', 'checkpoint_sha256':ckhash,
      'checkpoint_url':weights.url,'cache_seconds':elapsed,'cache_hits':hits,'epochs':EPOCHS,'batch':BATCH,'accumulation':ACCUM,
      'seed':SEED,'historical_control_AP':CONTROL.tolist(),'historical_combined_AP':COMBINED.tolist(),
      'test_accessed':False,'validation_accessed':False,'results':results,'complete':False}
    save(report,out)
    print('Activation cache complete. Starting six fixed training runs. Results:',out,flush=True)
    for k in range(3):
        t=np.flatnonzero(folds!=k); h=np.flatnonzero(folds==k)
        for name in results:
            r=fit(initial_tail,paths,y,t,h,name=='adapt_last_block',k)
            results[name].append(r); save(report,out)
            print(name,json.dumps(r),flush=True)
    report['summary']=summary(results); report['complete']=True; save(report,out)
    print(json.dumps(report['summary'],indent=2),flush=True)
    print('Saved:',out,'\nNo data uploaded. No app changes.',flush=True)


if __name__=='__main__': main()
