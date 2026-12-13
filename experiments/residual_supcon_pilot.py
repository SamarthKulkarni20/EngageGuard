"""Local, train-only matched pilot. No decoding, network, validation or test access.
Run from EngageGuard root: python -m experiments.residual_supcon_pilot
"""
import csv
import json
import math
import time
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from sklearn.compose import ColumnTransformer
from sklearn.decomposition import PCA
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import (average_precision_score, roc_auc_score, balanced_accuracy_score,
                             f1_score, precision_score, recall_score)
from threadpoolctl import threadpool_limits

SEED = 42
EPOCHS = 15
BATCH = 64
URL = 'https://download.pytorch.org/models/mc3_18-a90a0ba3.pth'
HISTORICAL = np.array([.4161125680977518,.3553874177337488,.373445416767068])
VARIANTS = {'adapter': (0.,0.), 'adapter_mtl': (.5,0.), 'adapter_mtl_supcon': (.5,.1)}


def auxiliary(rows, ids, root):
    path = root/'daisee'/'DAiSEE'/'Labels'/'TrainLabels.csv'
    lookup = {}
    with path.open(encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            r = {k.strip().lower():v.strip() for k,v in row.items()}
            key = Path(r['clipid']).stem.lower()
            values = tuple(int(r[k]) for k in ('engagement','boredom','confusion','frustration'))
            if key in lookup or any(v not in range(4) for v in values):
                raise ValueError('Duplicate clip ID or invalid original label')
            lookup[key] = values
    a = np.array([lookup[Path(str(i)).stem.lower()] for i in ids],dtype=np.int64)
    assert np.array_equal(a[:,0], np.array([int(r['engagement']) for r in rows]))
    return a[:,1:]


def no_extract(*args):
    raise RuntimeError('Missing matching MC3 cache; no raw extraction allowed in this experiment')


def inputs():
    from experiments import video_encoder_pilot as v
    rows, ids, y, groups, folds, sel = v.dataset()
    assert len(sel)==988 and y[sel].sum()==247 and len(set(groups[sel]))==67
    a = auxiliary(rows,ids,v.ROOT)
    video = []
    for i in sel:
        x, hit = v.cached(rows[i], no_extract, URL)
        assert hit
        video.append(x)
    base = v.control_features(ids)[sel]
    video = np.stack(video)
    assert base.shape==(988,408) and video.shape==(988,512)
    assert np.isfinite(base[:,:384]).all() and np.isfinite(video).all()
    assert not np.isinf(base).any()
    print('Cache audit passed: 988 MC3, DINO and geometry rows; all auxiliary labels aligned.',flush=True)
    return base,video,y[sel],groups[sel],folds[sel],a[sel]


def preprocessing():
    def pca():
        return make_pipeline(StandardScaler(),PCA(n_components=64,random_state=SEED,svd_solver='randomized'))
    return ColumnTransformer([
        ('dino',pca(),slice(0,384)),
        ('geo',make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler()),slice(384,408)),
        ('mc3',pca(),slice(408,920))])


class Adapter(nn.Module):
    def __init__(self,d):
        super().__init__()
        self.residual=nn.Sequential(nn.Linear(d,128),nn.GELU(),nn.Dropout(.3),nn.Linear(128,d))
        self.norm=nn.LayerNorm(d)
        self.risk=nn.Linear(d,1)
        self.aux=nn.ModuleList([nn.Linear(d,4) for _ in range(3)])
        self.project=nn.Sequential(nn.Linear(d,64),nn.GELU(),nn.Linear(64,32))
    def forward(self,x):
        z=self.norm(x+self.residual(x))
        return self.risk(z).squeeze(-1),[h(z) for h in self.aux],self.project(z)


def supcon(z,y,temp=.1):
    # Single-view supervised contrastive adaptation of Khosla et al.; no synthetic images.
    z=F.normalize(z,dim=-1)
    sim=z@z.T/temp
    diag=torch.eye(len(y),dtype=torch.bool,device=y.device)
    positive=(y[:,None]==y[None,:])&~diag
    count=positive.sum(1)
    valid=count>0
    if not valid.any(): return z.sum()*0
    logp=sim-torch.logsumexp(sim.masked_fill(diag,float('-inf')),dim=1,keepdim=True)
    return -(logp.masked_fill(~positive,0).sum(1)[valid]/count[valid]).mean()


def fit(x,y,a,h,weights,epochs=EPOCHS):
    torch.manual_seed(SEED)
    gen=torch.Generator().manual_seed(SEED)
    x=torch.as_tensor(x,dtype=torch.float32)
    h=torch.as_tensor(h,dtype=torch.float32)
    y=torch.as_tensor(y,dtype=torch.long)
    a=torch.as_tensor(a,dtype=torch.long)
    model=Adapter(x.shape[1])
    opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.01)
    w=torch.tensor(math.sqrt(float((y==0).sum())/float((y==1).sum())),dtype=torch.float32)
    # No held-fold early stopping: epochs and all loss weights are fixed before execution.
    for epoch in range(epochs):
        model.train()
        for ix in torch.randperm(len(x),generator=gen).split(BATCH):
            if len(ix)<2: continue
            r,aux,z=model(x[ix])
            loss=F.binary_cross_entropy_with_logits(r,y[ix].float(),pos_weight=w)
            if weights[0]: loss=loss+weights[0]*sum(F.cross_entropy(q,a[ix,j]) for j,q in enumerate(aux))/3
            if weights[1]: loss=loss+weights[1]*supcon(z,y[ix])
            if not torch.isfinite(loss): raise RuntimeError('Nonfinite training loss')
            opt.zero_grad(set_to_none=True); loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(),1.,error_if_nonfinite=True); opt.step()
    model.eval()
    with torch.inference_mode(): p=torch.sigmoid(model(h)[0]).numpy()
    assert np.isfinite(p).all()
    return p


def metrics(y,p):
    pred=(p>=.5).astype(int)
    n=max(1,int(.2*len(y)))
    top=np.argsort(-p,kind='stable')[:n]
    return {'AP':float(average_precision_score(y,p)), 'ROC_AUC':float(roc_auc_score(y,p)),
            'balanced_accuracy_at_0.5':float(balanced_accuracy_score(y,pred)),
            'macro_F1_at_0.5':float(f1_score(y,pred,average='macro')),
            'minority_recall_at_0.5':float(recall_score(y,pred,zero_division=0)),
            'minority_precision_at_0.5':float(precision_score(y,pred,zero_division=0)),
            'budget20_recall':float(y[top].sum()/y.sum()),'budget20_precision':float(y[top].mean()),
            'n':len(y),'minority':int(y.sum())}


def main():
    from experiments.video_encoder_pilot import compare
    torch.set_num_threads(4)
    start=time.perf_counter()
    base,video,y,g,fold,a=inputs()
    with threadpool_limits(limits=4):
        # Reproduce historical control and the stronger combined linear comparator.
        linear=compare(base,video,y,g,fold)
        control=np.array([r['AP'] for r in linear['V01_control']['folds']])
        if not np.allclose(control,HISTORICAL,rtol=0,atol=.0005):
            raise RuntimeError('Historical control not reproduced; inspect before proceeding')
        combined=np.array([r['AP'] for r in linear['V03_combined']['folds']])
        data=np.c_[base,video]
        results={k:[] for k in VARIANTS}
        for k in range(3):
            tr=fold!=k; ho=~tr
            assert not (set(g[tr])&set(g[ho]))
            prep=preprocessing()
            xt=prep.fit_transform(data[tr]); xh=prep.transform(data[ho])
            assert np.isfinite(xt).all() and np.isfinite(xh).all()
            for name,weight in VARIANTS.items():
                tick=time.perf_counter()
                p=fit(xt,y[tr],a[tr],xh,weight)
                r={'fold':k,**metrics(y[ho],p),'seconds':time.perf_counter()-tick}
                results[name].append(r)
                print(name,json.dumps(r),flush=True)
    summary={}
    for name,rr in results.items():
        ap=np.array([r['AP'] for r in rr]); delta=ap-control
        mean=float(ap.mean())
        gate=(mean-control.mean()>=.03 and (delta>0).sum()>=2 and delta.min()>=-.02
              and mean>combined.mean() and name!='adapter')
        summary[name]={'mean_AP':mean,'gain_vs_control':float(delta.mean()),
                       'wins_vs_control':int((delta>0).sum()),'worst_fold_delta':float(delta.min()),
                       'gain_vs_combined_linear':float(mean-combined.mean()),'advance':bool(gate)}
    report={'scope':'enriched train-only pilot, not final accuracy quota', 'seed':SEED,'epochs':EPOCHS,
            'batch':BATCH,'loss_weights':VARIANTS,'linear':linear,'results':results,'summary':summary,
            'validation_accessed':False,'test_accessed':False,'seconds':time.perf_counter()-start}
    out=Path('experiments/results')/('residual_supcon_pilot_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.json')
    out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2)); print('Saved:',out,flush=True)

if __name__=='__main__': main()
