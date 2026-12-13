"""Matched frozen vs partially fine-tuned MobileNetV2 on raw clips; validation only."""
import argparse, json, random, time
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import torch
from PIL import Image
from torch import nn
from torch.utils.data import Dataset, DataLoader
from torchvision import transforms
from torchvision.models import mobilenet_v2, MobileNet_V2_Weights
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score, precision_score, recall_score, average_precision_score, confusion_matrix

class Clips(Dataset):
    def __init__(self,root,rows):
        self.root=root; self.rows=rows
        self.tf=transforms.Compose([transforms.Resize((224,224)),transforms.ToTensor(),transforms.Normalize([.485,.456,.406],[.229,.224,.225])])
    def __len__(self): return len(self.rows)
    def __getitem__(self,i):
        r=self.rows[i]; images=[]
        for name in r['frames']:
            with Image.open(self.root/name) as im: images.append(self.tf(im.convert('RGB')))
        n=len(images); images += [images[-1]]*(8-n)
        return torch.stack(images),n,int(r['label']>=2)

class Model(nn.Module):
    def __init__(self,mode,pretrained=True):
        super().__init__(); self.mode=mode
        self.backbone=mobilenet_v2(weights=MobileNet_V2_Weights.DEFAULT if pretrained else None)
        self.backbone.classifier=nn.Identity()
        self.backbone.requires_grad_(False)
        if mode=='finetune': self.backbone.features[14:].requires_grad_(True)
        self.head=nn.Sequential(nn.Linear(1280,128),nn.ReLU(),nn.LayerNorm(128),nn.Dropout(.4),nn.Linear(128,64),nn.ReLU(),nn.Dropout(.3),nn.Linear(64,1))
    def train(self,mode=True):
        super().train(mode)
        # Hold running BN statistics fixed in both arms, including trainable blocks.
        self.backbone.eval()
        return self
    def forward(self,x,n):
        b,t=x.shape[:2]; mask=torch.arange(t,device=x.device)[None,:]<n[:,None]
        # Process only genuine frames; padded positions never enter the CNN.
        f=self.backbone(x[mask]); idx=mask.nonzero()[:,0]
        pooled=f.new_zeros((b,1280)).index_add(0,idx,f)/n[:,None]
        return self.head(pooled).squeeze(-1)

def metrics(y,p,t,ap):
    pred=(p>=t).astype(int)
    return dict(engaged_threshold=float(t),accuracy=float(accuracy_score(y,pred)),balanced_accuracy=float(balanced_accuracy_score(y,pred)),macro_f1=float(f1_score(y,pred,average='macro',zero_division=0)),at_risk_recall=float(recall_score(y,pred,pos_label=0,zero_division=0)),at_risk_precision=float(precision_score(y,pred,pos_label=0,zero_division=0)),at_risk_average_precision=float(ap),confusion_matrix=confusion_matrix(y,pred,labels=[0,1]).tolist())

def dump(path,obj): path.write_text(json.dumps(obj,indent=2),encoding='utf-8')

def run(a,mode,train,val,device):
    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)
    if device.type=='cuda': torch.cuda.manual_seed_all(a.seed)
    m=Model(mode).to(device); initial={k:v.detach().cpu().clone() for k,v in m.backbone.named_parameters() if v.requires_grad}
    params=[{'params':m.head.parameters(),'lr':a.head_lr}]
    if initial: params.append({'params':[p for p in m.backbone.parameters() if p.requires_grad],'lr':a.backbone_lr})
    opt=torch.optim.AdamW(params,weight_decay=1e-4)
    opts=dict(batch_size=a.batch_size,num_workers=a.workers,pin_memory=device.type=='cuda')
    tr=DataLoader(train,shuffle=True,generator=torch.Generator().manual_seed(a.seed),**opts); va=DataLoader(val,shuffle=False,**opts)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f'); out=a.output/f'raw_{mode}_seed{a.seed}_{stamp}'; out.mkdir(parents=True,exist_ok=False)
    cfg=dict(mode=mode,seed=a.seed,epochs=a.epochs,batch_size=a.batch_size,head_lr=a.head_lr,backbone_lr=a.backbone_lr,device=str(device),torch_version=str(torch.__version__),train_clips=len(train),validation_clips=len(val),test_used=False,trainable_parameters=sum(p.numel() for p in m.parameters() if p.requires_grad),objective='unweighted_binary_bce',preprocessing='resize224_imagenet_normalization',backbone='MobileNetV2 ImageNet DEFAULT',pooling='mean over distinct extracted frame positions',selection_metric='validation_macro_f1')
    dump(out/'config.json',cfg); hist=[]; best=-1.; start=time.perf_counter()
    for epoch in range(1,a.epochs+1):
        m.train(); total=0.
        for i,(x,n,y) in enumerate(tr,1):
            x,n,y=x.to(device),n.to(device),y.to(device).float()
            opt.zero_grad(set_to_none=True); loss=nn.functional.binary_cross_entropy_with_logits(m(x,n),y); loss.backward(); nn.utils.clip_grad_norm_(m.parameters(),1.); opt.step(); total+=loss.item()*len(y)
            if i%100==0 or i==len(tr): print(f'{mode} epoch {epoch} batch {i}/{len(tr)} loss={total/min(i*a.batch_size,len(train)):.4f}',flush=True)
        m.eval(); ps=[]; ys=[]
        with torch.inference_mode():
            for x,n,y in va:
                ps.append(m(x.to(device),n.to(device)).sigmoid().cpu().numpy()); ys.append(y.numpy())
        p=np.concatenate(ps); y=np.concatenate(ys); ap=average_precision_score(y==0,1-p)
        selected=max((metrics(y,p,t,ap) for t in np.linspace(.01,.99,99)),key=lambda r:(r['macro_f1'],r['balanced_accuracy'],-abs(r['engaged_threshold']-.5)))
        delta=max((float((v.detach().cpu()-initial[k]).abs().max()) for k,v in m.backbone.named_parameters() if k in initial),default=0.)
        if mode=='finetune' and not delta>0: raise RuntimeError('Backbone weights did not update')
        row=dict(epoch=epoch,train_loss=total/len(train),backbone_max_abs_parameter_change=delta,default_threshold=metrics(y,p,.5,ap),selected_threshold=selected,elapsed_seconds=time.perf_counter()-start)
        hist.append(row); dump(out/'history.json',hist); print(json.dumps(row),flush=True)
        if selected['macro_f1']>best:
            best=selected['macro_f1']; dump(out/'best_validation.json',dict(epoch=epoch,**selected)); torch.save(dict(model_state_dict=m.state_dict(),config=cfg,epoch=epoch,optimal_threshold=selected['engaged_threshold']),out/'best_model.pt'); np.savez_compressed(out/'validation_predictions.npz',clip_ids=np.array([r['clip_id'] for r in val.rows]),labels=y,p_engaged=p)
    print('Saved:',out,flush=True)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--data',type=Path,required=True); p.add_argument('--output',type=Path,default=Path('raw_results')); p.add_argument('--mode',choices=['frozen','finetune','both'],default='both'); p.add_argument('--epochs',type=int,default=3); p.add_argument('--batch-size',type=int,default=4); p.add_argument('--workers',type=int,default=2); p.add_argument('--seed',type=int,default=42); p.add_argument('--head-lr',type=float,default=3e-4); p.add_argument('--backbone-lr',type=float,default=1e-5); p.add_argument('--device',choices=['cuda','cpu'],default='cuda'); a=p.parse_args()
    if min(a.epochs,a.batch_size)<1 or a.workers<0: p.error('Invalid training arguments')
    device=torch.device(a.device)
    if device.type=='cuda' and not torch.cuda.is_available(): raise RuntimeError('GPU unavailable; enable GPU runtime first')
    rows=json.loads((a.data/'manifest.json').read_text()); train=[r for r in rows if r['split']=='train']; val=[r for r in rows if r['split']=='validation']
    if len(rows)!=len(train)+len(val) or len(train)!=5358 or len(val)!=1429: raise ValueError('Unexpected split counts')
    if {r['subject_id'] for r in train}&{r['subject_id'] for r in val} or len({r['clip_id'] for r in rows})!=len(rows): raise ValueError('Split integrity failure')
    for r in rows:
        if r['label'] not in range(4) or not 1<=len(r['frames'])<=8: raise ValueError('Invalid manifest')
    for mode in ['frozen','finetune'] if a.mode=='both' else [a.mode]: run(a,mode,Clips(a.data,train),Clips(a.data,val),device)
    print('Test split not accessed. Raw-frame checkpoints require new inference integration.')

if __name__=='__main__': main()
