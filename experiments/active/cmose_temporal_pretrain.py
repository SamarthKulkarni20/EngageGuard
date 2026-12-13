"""EngageGuard: local CMOSE-only temporal pretraining, no DAiSEE fitting.
Run from repo root. Source dataset split=train only, group CV by recording session.
"""
import argparse, csv, hashlib, io, json, math, os, re, subprocess, tempfile, time, zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(r'D:\EngageGuardData')
SOURCE=ROOT/'supporting'/'cmose'
CACHE=ROOT/'cache'/'cmose_openface32_v1'
N=32
FEATURES=['gaze_angle_x','gaze_angle_y','pose_Rx','pose_Ry','pose_Rz']+[f'AU{i:02d}_r' for i in (1,2,4,5,6,7,9,10,12,14,15,17,20,23,25,26,45)]
COLS=['frame','timestamp','confidence','success']+FEATURES
LABELS={'Highly Disengage':1,'Disengage':1,'Engage':0,'Highly Engage':0}
PROTOCOL='uniform32-row-index_conf>=0.8_min24_mask_v1'


def sample_csv(f):
    d=pd.read_csv(f,skipinitialspace=True,usecols=lambda c:c.strip() in COLS)
    d.columns=d.columns.str.strip()
    if not set(COLS)<=set(d.columns): raise ValueError('Missing required columns: '+str(set(COLS)-set(d.columns)))
    d=d[COLS].apply(pd.to_numeric,errors='coerce')
    # Reject malformed sequences, rather than silently reorder or duplicate samples.
    t=d.timestamp.to_numpy(); fr=d.frame.to_numpy()
    if len(d)<N or not np.isfinite(t).all() or not np.isfinite(fr).all() or np.any(np.diff(t)<0) or np.any(np.diff(fr)<=0):
        return np.full((N,len(FEATURES)),np.nan,np.float32),np.zeros(N,bool)
    d=d.iloc[np.rint(np.linspace(0,len(d)-1,N)).astype(int)]
    x=d[FEATURES].to_numpy(dtype=np.float32)
    mask=(d.success.to_numpy()==1)&(d.confidence.to_numpy()>=.8)&np.isfinite(x).all(axis=1)
    x[~mask]=np.nan
    return x,mask


def write_npz(path,**kw):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    with tmp.open('wb') as f: np.savez_compressed(f,**kw)
    tmp.replace(path)


def source_rows():
    raw=json.loads((SOURCE/'final_data_1.json').read_text(encoding='utf-8-sig'))
    rows=[]
    for k,v in raw.items():
        if v['split']!='train': continue
        m=re.fullmatch(r'video(\d+)_(\d+)_person(\d+)',k)
        if not m or v['label'] not in LABELS: raise ValueError('Unexpected train key or label: '+k)
        rows.append((k,LABELS[v['label']],m.group(1)))
    del raw
    return sorted(rows)


def prepare(max_minutes):
    rows=source_rows(); started=time.monotonic(); CACHE.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(SOURCE/'secondFeature.zip') as z:
        members=defaultdict(list)
        for m in z.infolist():
            if m.filename.lower().endswith('.csv') and '__MACOSX' not in m.filename:
                members[Path(m.filename).stem].append(m)
        missing=[k for k,_,_ in rows if len(members[k])!=1]
        if missing: raise ValueError(f'Missing or ambiguous CSVs: {len(missing)}; examples {missing[:5]}')
        for i,(k,y,g) in enumerate(rows,1):
            m=members[k][0]; path=CACHE/(k+'.npz'); sig=f'{PROTOCOL}:{m.CRC}:{m.file_size}'
            if path.exists():
                with np.load(path,allow_pickle=False) as a:
                    if str(a['signature'])!=sig or a['x'].shape!=(N,len(FEATURES)) or a['mask'].shape!=(N,): raise ValueError('Stale cache '+k)
            else:
                with z.open(m) as f: x,mask=sample_csv(f)
                write_npz(path,x=x,mask=mask,signature=np.array(sig))
            if i%250==0 or i==len(rows): print(f'CMOSE prepared {i}/{len(rows)} | elapsed {(time.monotonic()-started)/60:.2f} min',flush=True)
            if time.monotonic()-started>max_minutes*60:
                print('Preparation cap reached; rerun to resume.',flush=True); return False
    print('Preparation complete. No source test/unlabel CSVs processed.',flush=True); return True


def load_data():
    rows=source_rows(); buckets=defaultdict(list); excluded=0
    with zipfile.ZipFile(SOURCE/'secondFeature.zip') as z:
        info={Path(m.filename).stem:m for m in z.infolist() if m.filename.lower().endswith('.csv') and '__MACOSX' not in m.filename}
        for k,y,g in rows:
            with np.load(CACHE/(k+'.npz'),allow_pickle=False) as a:
                m=info[k]; sig=f'{PROTOCOL}:{m.CRC}:{m.file_size}'
                if str(a['signature'])!=sig: raise ValueError('Cache signature mismatch '+k)
                x=a['x']; mask=a['mask'].astype(bool)
            if x.shape!=(N,len(FEATURES)) or mask.shape!=(N,) or not np.isfinite(x[mask]).all(): raise ValueError('Invalid cache '+k)
            if mask.sum()<24: excluded+=1; continue
            key=hashlib.sha256(np.nan_to_num(x,nan=0).tobytes()+mask.tobytes()).digest()
            buckets[key].append((k,y,g,x,mask))
    clean=[]; redundant=0; conflicting=0
    for b in buckets.values():
        if len({r[1] for r in b})>1 or len({r[2] for r in b})>1: conflicting+=len(b); continue
        clean.append(b[0]); redundant+=len(b)-1
    if not clean: raise ValueError('No eligible source sequences')
    ids,y,g,x,mask=zip(*clean)
    print('Source audit:',json.dumps({'eligible':len(clean),'low_coverage':excluded,'redundant':redundant,'ambiguous_or_cross_session_exact_duplicates':conflicting,'minority':sum(y),'sessions':len(set(g))}),flush=True)
    return np.array(ids),np.array(y),np.array(g),np.stack(x),np.stack(mask)


def normalize_fit(x,mask):
    a=x[mask].astype(np.float64)
    if not len(a): raise ValueError('No valid observations')
    return a.mean(0).astype(np.float32),np.maximum(a.std(0),1e-6).astype(np.float32)


def normalize(x,mask,mean,std):
    z=np.where(mask[...,None],(x-mean)/std,0).astype(np.float32)
    return np.concatenate([z,mask[...,None].astype(np.float32)],axis=-1)


def make_model():
    import torch
    from torch import nn
    class Net(nn.Module):
        def __init__(self):
            super().__init__(); self.gru=nn.GRU(len(FEATURES)+1,48,batch_first=True,bidirectional=True); self.head=nn.Sequential(nn.LayerNorm(96),nn.Dropout(.2),nn.Linear(96,1))
        def forward(self,x):
            h,_=self.gru(x); m=x[:,:,-1:]; h=(h*m).sum(1)/m.sum(1).clamp_min(1); return self.head(h).squeeze(-1)
    return Net()


def fit(x,mask,y,epochs=8,seed=42):
    import torch
    from torch.utils.data import DataLoader,TensorDataset
    torch.manual_seed(seed); mean,std=normalize_fit(x,mask)
    z=normalize(x,mask,mean,std); y=np.asarray(y,dtype=np.float32)
    if not 0<y.sum()<len(y): raise ValueError('Both labels required')
    model=make_model(); opt=torch.optim.AdamW(model.parameters(),lr=1e-3,weight_decay=1e-3)
    lossfn=torch.nn.BCEWithLogitsLoss(pos_weight=torch.tensor(float(np.sqrt((len(y)-y.sum())/y.sum()))))
    loader=DataLoader(TensorDataset(torch.from_numpy(z),torch.from_numpy(y)),batch_size=64,shuffle=True,generator=torch.Generator().manual_seed(seed),num_workers=0)
    for e in range(epochs):
        model.train(); losses=[]
        for a,b in loader:
            opt.zero_grad(); loss=lossfn(model(a),b); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),2.0); opt.step(); losses.append(float(loss.detach()))
        print(f'epoch {e+1}/{epochs} loss={np.mean(losses):.4f}',flush=True)
    return model,mean,std


def predict(model,x,mask,mean,std):
    import torch
    model.eval(); z=normalize(x,mask,mean,std)
    with torch.inference_mode(): return np.concatenate([torch.sigmoid(model(torch.from_numpy(z[i:i+128]))).numpy() for i in range(0,len(z),128)])


def train():
    import torch
    from sklearn.model_selection import GroupKFold
    from sklearn.metrics import average_precision_score,roc_auc_score
    torch.set_num_threads(4)
    ids,y,g,x,m=load_data(); results=[]; oof=np.full(len(y),np.nan); folds=np.full(len(y),-1)
    if len(set(g))<3: raise ValueError('Too few sessions')
    for k,(tr,va) in enumerate(GroupKFold(3).split(x,y,g)):
        assert not set(g[tr])&set(g[va])
        print('Held-out sessions:',sorted(set(g[va])),flush=True)
        model,mean,std=fit(x[tr],m[tr],y[tr]); p=predict(model,x[va],m[va],mean,std); oof[va]=p; folds[va]=k
        top=np.argsort(-p,kind='stable')[:max(1,int(.2*len(va)))]
        r={'fold':k,'n':len(va),'prior':float(y[va].mean()),'AP':float(average_precision_score(y[va],p)),'ROC_AUC':float(roc_auc_score(y[va],p)),'budget20_recall':float(y[va][top].sum()/y[va].sum()),'sessions':sorted(set(g[va]))}; results.append(r); print(json.dumps(r),flush=True)
    ap=float(np.mean([r['AP'] for r in results])); roc=float(np.mean([r['ROC_AUC'] for r in results])); gain=float(np.mean([r['AP']-r['prior'] for r in results])); gate=ap>=.36 and roc>=.65 and gain>=.10 and all(r['AP']>r['prior'] for r in results)
    out=Path('experiments/results')/('cmose_temporal_pretrain_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True,exist_ok=False)
    report={'scope':'CMOSE designated train only; session-grouped development; global participant disjointness unverified','protocol':PROTOCOL,'features':FEATURES,'n':len(y),'minority':int(y.sum()),'epochs':8,'folds':results,'mean_AP':ap,'mean_ROC_AUC':roc,'mean_AP_gain_over_fold_prior':gain,'gate':'mean AP>=.36, ROC>=.65, mean AP minus prior>=.10, all folds above prior','advance':bool(gate)}
    write_npz(out/'source_oof.npz',ids=ids,y=y,groups=g,folds=folds,prob_risk=oof)
    (out/'evaluation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    if gate:
        model,mean,std=fit(x,m,y)
        torch.save({'state_dict':model.state_dict(),'mean':torch.from_numpy(mean),'std':torch.from_numpy(std),'features':FEATURES,'protocol':PROTOCOL,'label':'1=lower engagement'},out/'source_pretrained.pt')
    print(json.dumps(report,indent=2)); print('Saved:',out,flush=True)


def benchmark(exe):
    exe=Path(exe).resolve()
    if not exe.is_file(): raise FileNotFoundError(exe)
    manifest=ROOT/'processed'/'daisee'/'train'/'manifest.csv'
    with manifest.open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
    rng=np.random.default_rng(42); chosen=[]
    for condition in (True,False):
        eligible=[r for r in rows if (int(r['engagement'])<2)==condition]
        chosen.extend(eligible[int(i)] for i in rng.choice(len(eligible),2,replace=False))
    out=ROOT/'cache'/'openface_benchmark_v1'; out.mkdir(parents=True,exist_ok=True); results=[]
    for i,r in enumerate(chosen):
        path=Path(r['video_path']); target=out/f'clip_{i}'; target.mkdir(exist_ok=True)
        # Use full original videos to preserve OpenFace temporal AU calibration.
        start=time.monotonic()
        with tempfile.TemporaryDirectory(dir=target) as td:
            proc=subprocess.run([str(exe),'-f',str(path),'-out_dir',td,'-aus','-gaze','-pose'],cwd=exe.parent,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180)
            (target/'openface_log.txt').write_bytes(proc.stdout)
            files=list(Path(td).glob('*.csv'))
            if proc.returncode or len(files)!=1: raise RuntimeError(f'OpenFace failed; inspect {target}/openface_log.txt')
            x,m=sample_csv(files[0]); write_npz(target/'sample.npz',x=x,mask=m)
        dt=time.monotonic()-start; record={'clip_id':r['clip_id'],'seconds':dt,'valid_samples':int(m.sum())}; results.append(record); print(record,flush=True)
    median=float(np.median([r['seconds'] for r in results])); report={'samples':results,'median_seconds_per_clip':median,'projected_988_minutes':median*988/60,'projected_5358_minutes':median*5358/60,'coverage_gate_all_at_least_24':all(r['valid_samples']>=24 for r in results)}
    (out/'benchmark.json').write_text(json.dumps(report,indent=2),encoding='utf-8'); print(json.dumps(report,indent=2))


def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['prepare','train','benchmark'],required=True); p.add_argument('--max-minutes',type=float,default=25); p.add_argument('--openface'); a=p.parse_args()
    if not math.isfinite(a.max_minutes) or a.max_minutes<=0: p.error('Positive finite cap required')
    if a.mode=='prepare':
        if not prepare(a.max_minutes): raise SystemExit(2)
    elif a.mode=='train': train()
    else:
        if not a.openface: p.error('--openface required for benchmark')
        benchmark(a.openface)

if __name__=='__main__': main()
