"""Validation-only experiments. Run from repository root with python -m experiments.temporal_experiments."""
import argparse
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
import torch
from PIL import Image
from torch import nn
from torch.utils.data import DataLoader, TensorDataset, WeightedRandomSampler
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score, precision_score, recall_score, average_precision_score, confusion_matrix
from src.models.temporal_v2 import BinaryTemporalModel, CLASS_NAMES, load_model, frame_transform, sample_paths

BASELINE = Path('models/temporal_binary/best_binary_temporal_model.pt')


def load_cache(root, split):
    p = torch.load(root / f'{split}_seq12_features.pt', map_location='cpu', weights_only=True)
    x,y,ids = p['features'],p['labels'],list(map(str,p['clip_ids']))
    assert tuple(x.shape[1:]) == (12,1280) and len(x)==len(y)==len(ids)
    assert p['class_names']==CLASS_NAMES and set(y.tolist())=={0,1}
    assert len(ids)==len(set(ids))
    assert all(torch.isfinite(z).all().item() for z in x.split(256))
    return x, y.long(), ids


def metrics(y,p,t):
    pred = (p>=t).astype(int)
    return dict(engaged_threshold=float(t), accuracy=float(accuracy_score(y,pred)),
        balanced_accuracy=float(balanced_accuracy_score(y,pred)),
        macro_f1=float(f1_score(y,pred,average='macro')),
        at_risk_precision=float(precision_score(y,pred,pos_label=0,zero_division=0)),
        at_risk_recall=float(recall_score(y,pred,pos_label=0,zero_division=0)),
        at_risk_f1=float(f1_score(y,pred,pos_label=0,zero_division=0)),
        at_risk_average_precision=float(average_precision_score(y==0,1-p)),
        confusion_matrix=confusion_matrix(y,pred,labels=[0,1]).tolist())


def best_threshold(y,p):
    # Same resolution as spatial baselines, but expressed as P(Engaged).
    candidates = [metrics(y,p,t) for t in np.linspace(.01,.99,99)]
    return max(candidates,key=lambda m:(m['macro_f1'],m['balanced_accuracy'],-abs(m['engaged_threshold']-.5)))


def predict(model,x,y,batch):
    model.eval()
    with torch.inference_mode():
        return torch.cat([torch.sigmoid(model(a)) for a,b in DataLoader(TensorDataset(x,y),batch_size=batch)]).numpy()


def dump(path,data):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,indent=2),encoding='utf-8')
    tmp.replace(path)


def audit(args,train,val,model,ck):
    x,y,ids=val
    p=predict(model,x,y,args.batch_size)
    m=metrics(y.numpy(),p,float(ck['optimal_threshold']))
    print('BASELINE AT SAVED THRESHOLD',json.dumps(m,indent=2))
    print('BASELINE AT 0.5',json.dumps(metrics(y.numpy(),p,.5),indent=2))
    expected=float(ck['best_validation_macro_f1'])
    if abs(m['macro_f1']-expected)>1e-5:
        raise RuntimeError(f'Baseline reproduction mismatch: expected {expected}, actual {m["macro_f1"]}')
    print('Baseline validation reproduced.')
    tables={}
    for split,(features,labels,clip_ids) in [('train',train),('validation',val)]:
        manifest=args.splits_dir/split/'manifest.csv'
        df=pd.read_csv(manifest,dtype={'clip_id':str})
        print(split,'manifest columns:',list(df.columns))
        assert df.clip_id.is_unique, 'Duplicate manifest clip IDs'
        assert set(df.clip_id)==set(clip_ids), 'Manifest/cache clip set mismatch'
        df=df.set_index('clip_id').loc[clip_ids]
        assert np.array_equal((df.engagement.to_numpy()>=2).astype(int),labels.numpy()), 'Manifest/cache labels mismatch'
        tables[split]=df
        # Re-extract a few samples from the checkpoint backbone to check cache compatibility.
        rng=np.random.default_rng(args.seed)
        for label in [0,1]:
            for index in rng.choice(np.flatnonzero(labels.numpy()==label),size=2,replace=False):
                paths=sample_paths(sorted(Path(df.iloc[index].frame_dir).glob('frame_*.jpg')),12)
                images=[]
                transform=frame_transform()
                for path in paths:
                    with Image.open(path) as im:
                        images.append(transform(im.convert('RGB')))
                with torch.inference_mode():
                    computed=model.backbone(torch.stack(images)).half().float()
                cached=features[index].float()
                cosine=float(nn.functional.cosine_similarity(computed,cached,dim=1).mean())
                mae=float((computed-cached).abs().mean())
                print(f'{split} {clip_ids[index]} unique_frames={len(set(paths))} cosine={cosine:.6f} MAE={mae:.6f}')
                if cosine<.999 or mae>.005:
                    raise RuntimeError('Sampled cache/backbone compatibility check failed')
    print('Sampled feature compatibility passed (not a full provenance proof).')
    for name in ['subject_id','participant_id','student_id','user_id','subject','participant','student','user']:
        if all(name in df.columns for df in tables.values()):
            if any(df[name].isna().any() for df in tables.values()):
                print('Incomplete subject identifiers:',name)
                continue
            overlap=set(tables['train'][name].astype(str)) & set(tables['validation'][name].astype(str))
            print('Subject overlap using',name,':',len(overlap))
            if overlap: raise RuntimeError('Subject-level overlap detected')
            break
    else:
        print('Subject-level separation NOT verified: no recognized complete subject column.')
    print('AUDIT PASSED; test not accessed.')


def run(args,train,val,baseline):
    x,y,ids=train
    vx,vy,vids=val
    random.seed(args.seed); np.random.seed(args.seed); torch.manual_seed(args.seed)
    model=BinaryTemporalModel()
    model.backbone.load_state_dict(baseline.backbone.state_dict())
    optimizer=torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],lr=args.lr,weight_decay=1e-4)
    counts=torch.bincount(y,minlength=2).float()
    weights=len(y)/(2*counts)
    sampler=None
    gen=torch.Generator().manual_seed(args.seed)
    if args.mode=='weighted_sampler':
        sampler=WeightedRandomSampler(weights[y].double(),len(y),replacement=True,generator=gen)
    loader=DataLoader(TensorDataset(x,y),batch_size=args.batch_size,shuffle=sampler is None,sampler=sampler,generator=gen,num_workers=0)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    out=Path('experiments/results')/f'{args.mode}_seed{args.seed}_{stamp}'
    out.mkdir(parents=True,exist_ok=False)
    config=dict(mode=args.mode,seed=args.seed,epochs=args.epochs,batch_size=args.batch_size,lr=args.lr,cpu_threads=args.threads,training_counts=counts.int().tolist(),class_weights=weights.tolist(),test_used=False,sequence_length=12,threshold_positive_class='Engaged',feature_cache=str(args.cache_dir),backbone_source=str(BASELINE),focal_alpha_at_risk=.9,focal_gamma=2)
    dump(out/'config.json',config)
    history=[]; best=-1.; best_epoch=0; start=time.perf_counter()
    for epoch in range(1,args.epochs+1):
        model.train(); model.backbone.eval(); total=0.; n=0
        for step,(features,labels) in enumerate(loader,1):
            optimizer.zero_grad(set_to_none=True)
            logits=model(features); targets=labels.float()
            bce=nn.functional.binary_cross_entropy_with_logits(logits,targets,reduction='none')
            if args.mode=='weighted_bce': loss=(weights[labels]*bce).mean()
            elif args.mode=='focal':
                pt=torch.exp(-bce)
                alpha=torch.where(labels==0,.9,.1)
                loss=(alpha*(1-pt).pow(2)*bce).mean()
            else: loss=bce.mean()
            loss.backward(); nn.utils.clip_grad_norm_(model.parameters(),1.0); optimizer.step()
            total+=float(loss.item())*len(labels); n+=len(labels)
            if step%20==0 or step==len(loader): print(f'{args.mode} epoch {epoch} batch {step}/{len(loader)} loss={total/n:.4f}',flush=True)
        p=predict(model,vx,vy,args.batch_size)
        default=metrics(vy.numpy(),p,.5); selected=best_threshold(vy.numpy(),p)
        row=dict(epoch=epoch,train_loss=total/n,default_threshold=default,selected_threshold=selected,elapsed_seconds=time.perf_counter()-start)
        history.append(row); dump(out/'training_history.json',history)
        print('VALIDATION',json.dumps(row),flush=True)
        if selected['macro_f1']>best:
            best=selected['macro_f1']; best_epoch=epoch
            torch.save(dict(model_state_dict=model.state_dict(),best_validation_macro_f1=best,optimal_threshold=selected['engaged_threshold'],sequence_length=12,epoch=epoch,config=config),out/'best_model.pt')
            np.savez_compressed(out/'validation_predictions.npz',clip_ids=np.asarray(vids),labels=vy.numpy(),p_engaged=p)
            dump(out/'best_validation.json',dict(epoch=epoch,**selected))
        if epoch-best_epoch>=args.patience: break
    print('BEST VALIDATION', (out/'best_validation.json').read_text(),flush=True)
    print('Saved:',out,'; test not accessed.',flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--mode',choices=['audit','bce','weighted_bce','weighted_sampler','focal'],required=True)
    parser.add_argument('--cache-dir',type=Path,default=Path(r'D:\EngageGuardData\cache\engageguard_mobilenet_v2'))
    parser.add_argument('--splits-dir',type=Path,default=Path(r'D:\EngageGuardData\processed\daisee'))
    parser.add_argument('--seed',type=int,default=42); parser.add_argument('--epochs',type=int,default=4)
    parser.add_argument('--patience',type=int,default=4); parser.add_argument('--batch-size',type=int,default=64)
    parser.add_argument('--threads',type=int,default=4); parser.add_argument('--lr',type=float,default=3e-4)
    args=parser.parse_args(); torch.set_num_threads(args.threads)
    train=load_cache(args.cache_dir,'train'); val=load_cache(args.cache_dir,'validation')
    assert not (set(train[2]) & set(val[2])), 'Clip leakage'
    model,ck=load_model(BASELINE)
    if args.mode=='audit': audit(args,train,val,model,ck)
    else: run(args,train,val,model)

if __name__=='__main__': main()
