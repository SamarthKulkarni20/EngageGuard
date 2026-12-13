"""EngageGuard V2: matched, validation-only architecture experiments."""
import argparse
import json
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, f1_score,
                             precision_score, recall_score, average_precision_score,
                             confusion_matrix)

MODES = ('mlp8', 'gru8', 'bigru8', 'bigru12', 'bigru8_shuffled')


def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2), encoding='utf-8')


def load_split(args, name):
    d = torch.load(args.cache_dir / f'{name}_seq12_features.pt', map_location='cpu', weights_only=True)
    x, y = d['features'], d['labels'].long()
    ids = list(map(str, d['clip_ids']))
    if tuple(x.shape) != (len(ids), 12, 1280) or len(y) != len(ids) or len(set(ids)) != len(ids):
        raise ValueError(f'{name}: invalid cache shape or IDs')
    if d['class_names'] != ['At-Risk / Disengaged', 'Engaged'] or set(y.tolist()) != {0,1}:
        raise ValueError(f'{name}: unexpected classes')
    df = pd.read_csv(args.splits_dir / name / 'manifest.csv', dtype={'clip_id':str})
    if not df.clip_id.is_unique or set(df.clip_id) != set(ids):
        raise ValueError(f'{name}: manifest/cache ID mismatch')
    df = df.set_index('clip_id').loc[ids]
    raw = df.engagement.to_numpy()
    if not np.isin(raw, [0,1,2,3]).all() or not np.array_equal((raw >= 2).astype(int), y.numpy()):
        raise ValueError(f'{name}: manifest/cache label mismatch')
    counts = df.frame_count.to_numpy()
    if not np.isin(counts, np.arange(1,9)).all():
        raise ValueError(f'{name}: expected 1–8 extracted frames; inspect frame_count before truncating')
    lengths = torch.tensor(counts, dtype=torch.long)
    # Verify expected repeated-final-frame padding throughout the cached tensors.
    for i in range(0,len(x),256):
        z = x[i:i+256]
        n = lengths[i:i+256]
        if not torch.isfinite(z).all():
            raise ValueError(f'{name}: nonfinite features')
        padded = torch.arange(1,12)[None,:] >= n[:,None]
        if not torch.equal(z[:,1:][padded], z[:,:-1][padded]):
            raise ValueError(f'{name}: unexpected padding; stop and investigate')
    # DAiSEE's original subject folder is the parent of the clip folder.
    # Require the folder itself to corroborate the six-character prefix.
    subjects = []
    for clip, video in zip(ids, df.video_path.astype(str)):
        p = PureWindowsPath(video)
        stem = PureWindowsPath(clip).stem
        folder = p.parent.parent.name
        if (p.stem == stem and p.parent.name == stem and
                re.fullmatch(r'\d{6}',folder) and stem.startswith(folder)):
            subjects.append(folder)
        else:
            subjects.append(None)
    verified = all(s is not None for s in subjects)
    print(f'{name}: {len(y)} clips, labels={torch.bincount(y).tolist()}, '
          f'ordinal_counts={df.engagement.value_counts().sort_index().to_dict()}, '
          f'frame_counts={df.frame_count.value_counts().sort_index().to_dict()}', flush=True)
    if verified:
        groups = np.array(subjects)
        print(f'{name}: {len(set(subjects))} subject folders; '
              f'{len(set(groups[y.numpy()==0]))} with At-Risk clips', flush=True)
    else:
        print(f'{name}: subject-folder format not verified; example path suffix: '
              f'{PureWindowsPath(df.video_path.iloc[0]).parts[-4:]}', flush=True)
    return x,y,ids,lengths,subjects,verified


class Head(nn.Module):
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        if mode == 'mlp8':
            self.encoder = nn.Sequential(nn.Linear(1280,128), nn.ReLU())
        else:
            bi = mode.startswith('bigru')
            self.encoder = nn.GRU(1280,64 if bi else 128, batch_first=True, bidirectional=bi)
        self.classifier = nn.Sequential(nn.LayerNorm(128), nn.Dropout(.4),
                                        nn.Linear(128,64), nn.ReLU(),
                                        nn.Dropout(.3), nn.Linear(64,1))

    def forward(self,x):
        x = x.float()
        if self.mode == 'mlp8':
            rep = self.encoder(x.mean(1))
        else:
            _,h = self.encoder(x)
            rep = torch.cat((h[-2],h[-1]),dim=-1) if self.mode.startswith('bigru') else h[-1]
        return self.classifier(rep).squeeze(-1)


def input_for(x, lengths, mode, seed):
    if mode == 'bigru12':
        return x
    a = x[:,:8]
    if mode != 'bigru8_shuffled':
        return a
    # Permute real frame positions independently per clip, leaving padding at end.
    gen = torch.Generator().manual_seed(seed)
    indices = torch.arange(8).repeat(len(a),1)
    for i,n in enumerate(lengths.tolist()):
        order = torch.randperm(n,generator=gen)
        indices[i,:n] = order
        indices[i,n:] = order[-1]
    return a[torch.arange(len(a))[:,None],indices]


def metrics(y,p,t,ap=None):
    pred = (p>=t).astype(int)
    return {'engaged_threshold':float(t), 'accuracy':float(accuracy_score(y,pred)),
            'balanced_accuracy':float(balanced_accuracy_score(y,pred)),
            'macro_f1':float(f1_score(y,pred,average='macro',zero_division=0)),
            'at_risk_precision':float(precision_score(y,pred,pos_label=0,zero_division=0)),
            'at_risk_recall':float(recall_score(y,pred,pos_label=0,zero_division=0)),
            'at_risk_f1':float(f1_score(y,pred,pos_label=0,zero_division=0)),
            'at_risk_average_precision':float(average_precision_score(y==0,1-p) if ap is None else ap),
            'confusion_matrix':confusion_matrix(y,pred,labels=[0,1]).tolist()}


def select(y,p):
    ap = average_precision_score(y==0,1-p)
    # Same threshold grid and tie-break as the prior V2 temporal experiments.
    candidates = [metrics(y,p,t,ap) for t in np.linspace(.01,.99,99)]
    return max(candidates,key=lambda m:(m['macro_f1'],m['balanced_accuracy'],-abs(m['engaged_threshold']-.5)))


def run(args,train,val,mode,seed):
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    x,y,ids,n,_,_ = train
    vx,vy,vids,vn,_,_ = val
    tx = input_for(x,n,mode,seed+1000)
    vxx = input_for(vx,vn,mode,seed+2000)
    model = Head(mode)
    opt = torch.optim.AdamW(model.parameters(),lr=args.lr,weight_decay=1e-4)
    # Keep objective and all training hyperparameters constant across models.
    criterion = nn.BCEWithLogitsLoss()
    train_dl = DataLoader(TensorDataset(tx,y), batch_size=args.batch_size, shuffle=True,
                          generator=torch.Generator().manual_seed(seed),num_workers=0)
    val_dl = DataLoader(TensorDataset(vxx,vy),batch_size=args.batch_size,num_workers=0)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    out = args.output_dir / f'arch_{mode}_seed{seed}_{stamp}'
    out.mkdir(parents=True,exist_ok=False)
    config = dict(mode=mode,seed=seed,epochs=args.epochs,lr=args.lr,batch_size=args.batch_size,
                  cpu_threads=args.threads,loss='unweighted BCE',weight_decay=1e-4,
                  sequence_length=tx.shape[1],parameters=sum(p.numel() for p in model.parameters()),
                  train_shuffle_seed=seed,frame_permutation_train_seed=seed+1000 if mode.endswith('shuffled') else None,
                  frame_permutation_validation_seed=seed+2000 if mode.endswith('shuffled') else None,
                  subject_folder_verified=train[-1] and val[-1],test_used=False,
                  cache_dir=str(args.cache_dir),selection_metric='validation_macro_f1')
    dump(out/'config.json',config)
    best = -1.; history=[]; start=time.perf_counter(); vy_np=vy.numpy()
    print(f'\n{mode} seed={seed} params={config["parameters"]}',flush=True)
    for epoch in range(1,args.epochs+1):
        model.train(); total=0.
        for a,b in train_dl:
            opt.zero_grad(set_to_none=True)
            loss = criterion(model(a),b.float())
            loss.backward(); nn.utils.clip_grad_norm_(model.parameters(),1.)
            opt.step(); total += float(loss.item())*len(b)
        model.eval()
        with torch.inference_mode():
            p = torch.cat([torch.sigmoid(model(a)) for a,b in val_dl]).numpy()
        m = select(vy_np,p)
        history.append(dict(epoch=epoch,train_loss=total/len(y),default_threshold=metrics(vy_np,p,.5),selected_threshold=m))
        dump(out/'training_history.json',history)
        print(f'epoch {epoch}/{args.epochs} loss={total/len(y):.4f} '
              f'F1={m["macro_f1"]:.4f} BA={m["balanced_accuracy"]:.4f} '
              f'recall={m["at_risk_recall"]:.4f} AP={m["at_risk_average_precision"]:.4f} '
              f'threshold={m["engaged_threshold"]:.2f}',flush=True)
        if m['macro_f1']>best:
            best=m['macro_f1']
            result=dict(epoch=epoch,**m)
            dump(out/'best_validation.json',result)
            torch.save(dict(model_state_dict=model.state_dict(),config=config,epoch=epoch,
                            optimal_threshold=m['engaged_threshold']),out/'best_head.pt')
            np.savez_compressed(out/'validation_predictions.npz',clip_ids=np.asarray(vids),labels=vy_np,p_engaged=p)
    print('BEST',json.dumps(result),flush=True)
    print(f'Saved {out} ({time.perf_counter()-start:.1f}s)',flush=True)
    return dict(mode=mode,seed=seed,parameters=config['parameters'],**result)


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--mode',choices=('audit','all')+MODES,default='audit')
    p.add_argument('--cache-dir',type=Path,default=Path(r'D:\EngageGuardData\cache\engageguard_mobilenet_v2'))
    p.add_argument('--splits-dir',type=Path,default=Path(r'D:\EngageGuardData\processed\daisee'))
    p.add_argument('--output-dir',type=Path,default=Path('experiments/results'))
    p.add_argument('--seeds',nargs='+',type=int,default=[42]); p.add_argument('--epochs',type=int,default=4)
    p.add_argument('--threads',type=int,default=4); p.add_argument('--batch-size',type=int,default=64)
    p.add_argument('--lr',type=float,default=3e-4)
    args=p.parse_args(); torch.set_num_threads(args.threads)
    if args.epochs<1 or args.batch_size<1 or len(set(args.seeds))!=len(args.seeds):
        p.error('Invalid epochs, batch size or duplicate seeds')
    train=load_split(args,'train'); val=load_split(args,'validation')
    if set(train[2]) & set(val[2]): raise RuntimeError('Clip overlap')
    if not (train[-1] and val[-1]):
        raise RuntimeError('Subject folder mapping not confirmed; inspect manifest paths before running.')
    overlap=set(train[-2]) & set(val[-2])
    print('Train-validation subject-folder overlap:',len(overlap),flush=True)
    if overlap: raise RuntimeError('Subject-level overlap detected; stop training.')
    print('AUDIT PASSED: train/validation only; padding and folder-level separation verified.',flush=True)
    if args.mode=='audit': return
    results=[]
    for mode in (MODES if args.mode=='all' else (args.mode,)):
        for seed in args.seeds:
            results.append(run(args,train,val,mode,seed))
    df=pd.DataFrame(results)
    cols=['macro_f1','balanced_accuracy','at_risk_recall','at_risk_precision','at_risk_average_precision']
    agg=df.groupby('mode')[cols].agg(['mean','std'])
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    df.to_csv(args.output_dir/f'architecture_runs_{stamp}.csv',index=False)
    agg.to_csv(args.output_dir/f'architecture_summary_{stamp}.csv')
    print('\nINDIVIDUAL RUNS\n'+df[['mode','seed','parameters','epoch']+cols].round(4).to_string(index=False))
    print('\nMEAN AND SAMPLE SD (NaN for single seed)\n'+agg.round(4).to_string())
    print('Test not accessed. Architecture checkpoints contain heads only; not dashboard drop-in replacements.')

if __name__=='__main__': main()
