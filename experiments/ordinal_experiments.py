"""Validation-only binary vs categorical vs ordinal learning on cached features."""
import argparse
import json
import random
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.nn import functional as F
from torch.utils.data import DataLoader, TensorDataset
from sklearn.metrics import (accuracy_score, f1_score, mean_absolute_error,
                             cohen_kappa_score, confusion_matrix, recall_score)
from .architecture_experiments import load_split, select, metrics, dump

MODES = ('binary', 'categorical', 'ordinal')

class Model(nn.Module):
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self.encoder = nn.Sequential(nn.Linear(1280,128), nn.ReLU(),
            nn.LayerNorm(128), nn.Dropout(.4), nn.Linear(128,64), nn.ReLU(), nn.Dropout(.3))
        self.output = nn.Linear(64, 4 if mode == 'categorical' else 1)
        if mode == 'ordinal':
            # Ordered cutpoints; positive gaps enforce monotonic cumulative probabilities.
            self.gaps = nn.Parameter(torch.zeros(2))
    def forward(self, x):
        z = self.output(self.encoder(x.float().mean(1)))
        if self.mode == 'ordinal':
            gaps = F.softplus(self.gaps)
            cuts = torch.cat((z.new_zeros(1), gaps.cumsum(0)))
            return z - (cuts - cuts.mean())
        return z.squeeze(-1) if self.mode == 'binary' else z

def objective(z,y,mode):
    if mode == 'binary':
        return F.binary_cross_entropy_with_logits(z,(y>=2).float())
    if mode == 'categorical':
        return F.cross_entropy(z,y)
    targets = (y[:,None] > torch.arange(3,device=y.device)[None,:]).float()
    return F.binary_cross_entropy_with_logits(z,targets)

def probabilities(z,mode):
    if mode == 'binary':
        return torch.sigmoid(z), None
    if mode == 'categorical':
        q = z.softmax(-1)
        return q[:,2:].sum(-1),q
    s = z.sigmoid()
    q = torch.stack((1-s[:,0], s[:,0]-s[:,1], s[:,1]-s[:,2],s[:,2]),dim=1)
    return s[:,1],q

def ordinal_labels(args,name,ids):
    df = pd.read_csv(args.splits_dir/name/'manifest.csv',dtype={'clip_id':str}).set_index('clip_id')
    return torch.tensor(df.loc[ids,'engagement'].to_numpy(),dtype=torch.long)

def four_metrics(y,q):
    if q is None: return {}
    pred=q.argmax(1)
    return dict(four_accuracy=float(accuracy_score(y,pred)),
        four_macro_f1=float(f1_score(y,pred,labels=[0,1,2,3],average='macro',zero_division=0)),
        ordinal_mae=float(mean_absolute_error(y,pred)),
        quadratic_weighted_kappa=float(cohen_kappa_score(y,pred,labels=[0,1,2,3],weights='quadratic')),
        four_class_recall=recall_score(y,pred,labels=[0,1,2,3],average=None,zero_division=0).tolist(),
        four_confusion_matrix=confusion_matrix(y,pred,labels=[0,1,2,3]).tolist())

def run(args,train,val,mode,seed):
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    x,y,ids=train; vx,vy,vids=val
    model=Model(mode)
    opt=torch.optim.AdamW(model.parameters(),lr=args.lr,weight_decay=1e-4)
    dl=DataLoader(TensorDataset(x,y),batch_size=args.batch_size,shuffle=True,
                  generator=torch.Generator().manual_seed(seed),num_workers=0)
    vl=DataLoader(TensorDataset(vx,vy),batch_size=args.batch_size,num_workers=0)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    out=args.output_dir/f'ordinal_{mode}_seed{seed}_{stamp}'; out.mkdir(parents=True,exist_ok=False)
    cfg=dict(mode=mode,seed=seed,epochs=args.epochs,lr=args.lr,batch_size=args.batch_size,
        threads=args.threads,sequence_length=8,weight_decay=1e-4,parameters=sum(p.numel() for p in model.parameters()),
        selection_metric='validation_binary_macro_f1',test_used=False,
        cache_dir=str(args.cache_dir),splits_dir=str(args.splits_dir))
    dump(out/'config.json',cfg)
    best=-1.; history=[]; raw=vy.numpy(); binary=(raw>=2).astype(int)
    for epoch in range(1,args.epochs+1):
        model.train(); total=0.
        for a,b in dl:
            opt.zero_grad(set_to_none=True); loss=objective(model(a),b,mode)
            loss.backward(); nn.utils.clip_grad_norm_(model.parameters(),1.); opt.step()
            total+=loss.item()*len(b)
        model.eval(); ps=[]; qs=[]
        with torch.inference_mode():
            for a,b in vl:
                p,q=probabilities(model(a),mode); ps.append(p)
                if q is not None: qs.append(q)
        p=torch.cat(ps).numpy(); q=torch.cat(qs).numpy() if qs else None
        if q is not None and (not np.isfinite(q).all() or (q < -1e-7).any() or not np.allclose(q.sum(1),1,atol=1e-6)):
            raise RuntimeError('Invalid four-class probabilities')
        m=select(binary,p); fm=four_metrics(raw,q)
        history.append(dict(epoch=epoch,train_loss=total/len(y),default_threshold=metrics(binary,p,.5),selected_threshold=m,**fm))
        dump(out/'training_history.json',history)
        print(f'{mode} seed={seed} epoch={epoch} F1={m["macro_f1"]:.4f} BA={m["balanced_accuracy"]:.4f} recall={m["at_risk_recall"]:.4f} AP={m["at_risk_average_precision"]:.4f}',flush=True)
        if m['macro_f1']>best:
            best=m['macro_f1']; result=dict(epoch=epoch,**m,**fm)
            dump(out/'best_validation.json',result)
            torch.save(dict(model_state_dict=model.state_dict(),config=cfg,epoch=epoch,optimal_threshold=m['engaged_threshold']),out/'best_head.pt')
            data=dict(clip_ids=np.asarray(vids,dtype=str),ordinal_labels=raw,labels=binary,p_engaged=p)
            if q is not None: data['four_class_probabilities']=q
            np.savez_compressed(out/'validation_predictions.npz',**data)
    return dict(mode=mode,seed=seed,parameters=cfg['parameters'],**result)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=('all',)+MODES,default='all')
    p.add_argument('--cache-dir',type=Path,default=Path(r'D:\EngageGuardData\cache\engageguard_mobilenet_v2'))
    p.add_argument('--splits-dir',type=Path,default=Path(r'D:\EngageGuardData\processed\daisee'))
    p.add_argument('--output-dir',type=Path,default=Path('experiments/results'))
    p.add_argument('--epochs',type=int,default=4); p.add_argument('--seeds',type=int,nargs='+',default=[42,123,2026])
    p.add_argument('--threads',type=int,default=4); p.add_argument('--batch-size',type=int,default=64); p.add_argument('--lr',type=float,default=3e-4)
    a=p.parse_args(); torch.set_num_threads(a.threads)
    if min(a.epochs,a.batch_size,a.threads)<1 or len(set(a.seeds))!=len(a.seeds): p.error('Invalid arguments')
    t=load_split(a,'train'); v=load_split(a,'validation')
    if not(t[-1] and v[-1]) or set(t[-2])&set(v[-2]) or set(t[2])&set(v[2]): raise RuntimeError('Split integrity failed')
    tr=(t[0][:,:8],ordinal_labels(a,'train',t[2]),t[2]); va=(v[0][:,:8],ordinal_labels(a,'validation',v[2]),v[2])
    for x,y,ids in (tr,va):
        if set(y.tolist())!={0,1,2,3}: raise RuntimeError('Missing ordinal class')
    rows=[run(a,tr,va,m,s) for m in (MODES if a.mode=='all' else (a.mode,)) for s in a.seeds]
    df=pd.DataFrame(rows); cols=['macro_f1','balanced_accuracy','at_risk_recall','at_risk_precision','at_risk_average_precision']
    cols += [c for c in ['four_macro_f1','ordinal_mae','quadratic_weighted_kappa'] if c in df]
    agg=df.groupby('mode')[cols].agg(['mean','std']); stamp=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    df.to_csv(a.output_dir/f'ordinal_runs_{stamp}.csv',index=False); agg.to_csv(a.output_dir/f'ordinal_summary_{stamp}.csv')
    print('\nINDIVIDUAL RUNS\n'+df[['mode','seed','epoch']+cols].round(4).to_string(index=False))
    print('\nMEAN AND SAMPLE SD\n'+agg.round(4).to_string()); print('Test not accessed. Head-only checkpoints.')

if __name__=='__main__': main()
