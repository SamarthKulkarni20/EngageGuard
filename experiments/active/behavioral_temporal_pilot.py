"""Local train-only pilot: supplement existing CNN-BiGRU with facial blendshapes.
Extract using geometry environment; evaluate using original research environment.
No data upload, test access, application changes, or checkpoint replacement.
"""
import argparse, hashlib, json, time, os
from pathlib import Path
from datetime import datetime, timezone
from types import SimpleNamespace
import numpy as np
ROOT=Path(r'D:\EngageGuardData')
MODEL=ROOT/'pretrained'/'face_landmarker_v1.task'
CACHE=ROOT/'cache'/'blendshapes_pilot_v1'
CONTROL=np.array([.4161125680977518,.3553874177337488,.373445416767068])
PREVIOUS=.3914689804165749
SEED=42

def population():
    from experiments.video_encoder_pilot import dataset
    from experiments.geometry_experiments import rows_for
    rows,ids,y,g,f,sel=dataset()
    source=rows_for(ROOT/'processed'/'daisee','train')
    by={r['id']:r for r in source}
    assert len(sel)==988 and y[sel].sum()==247 and len(set(g[sel]))==67
    picked=[by[ids[i]] for i in sel]
    assert all(r['subject']==g[i] and r['label']==1-y[i] for r,i in zip(picked,sel))
    return picked,ids,y,g,f,sel

def cache_key(r,signature):
    payload=json.dumps([r['id'],signature,[(str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in r['paths']]],sort_keys=True)
    return CACHE/(hashlib.sha256(payload.encode()).hexdigest()+'.npz'),payload

def read(p,meta,n):
    with np.load(p,allow_pickle=False) as d:
        x=d['x']; names=d['names']; saved=str(d['meta'].item())
    if saved!=meta or x.shape!=(n,52) or names.shape!=(52,) or len(set(names))!=52 or np.isinf(x).any() or np.any(np.isfinite(x).any(1)!=np.isfinite(x).all(1)) or np.any((x[np.isfinite(x)]<0)|(x[np.isfinite(x)]>1)):
        raise ValueError('Invalid blendshape cache')
    return x,names

def extract(rows,cap):
    import cv2, mediapipe as mp
    cv2.setNumThreads(1)
    if mp.__version__!='0.10.21': raise RuntimeError(f'Expected MediaPipe 0.10.21; found {mp.__version__}')
    signature=hashlib.sha256(MODEL.read_bytes()).hexdigest()+':'+mp.__version__+':'+cv2.__version__+':image-mode-2faces-v1'
    CACHE.mkdir(parents=True,exist_ok=True)
    planned=[cache_key(r,signature) for r in rows]
    missing=sum(not p.exists() for p,m in planned)
    print('Blendshape cache:',len(rows)-missing,'existing,',missing,'missing',flush=True)
    names=None; start=time.perf_counter(); timings=[]; done=0; coverage=[]
    V=mp.tasks.vision
    opts=V.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=str(MODEL)),running_mode=V.RunningMode.IMAGE,num_faces=2,output_face_blendshapes=True)
    with V.FaceLandmarker.create_from_options(opts) as detector:
        for j,(r,(p,meta)) in enumerate(zip(rows,planned),1):
            if p.exists():
                x,n=read(p,meta,len(r['paths']))
            else:
                if (time.perf_counter()-start)/60>=cap:
                    print('Time budget reached; cached work preserved. No training.',flush=True); return False
                tick=time.perf_counter(); x=np.full((len(r['paths']),52),np.nan,np.float32)
                # Known model ordering must be established from a valid single face.
                for i,path in enumerate(r['paths']):
                    frame=cv2.imread(str(path))
                    if frame is None: raise ValueError('Unreadable extracted frame')
                    result=detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)))
                    if len(result.face_landmarks)!=1 or len(result.face_blendshapes)!=1: continue
                    categories=sorted(result.face_blendshapes[0],key=lambda c:c.category_name)
                    n0=np.array([c.category_name for c in categories]); v=np.array([c.score for c in categories],np.float32)
                    if len(n0)!=52 or len(set(n0))!=52 or not np.isfinite(v).all(): raise ValueError('Unexpected model output')
                    if names is None: names=n0
                    if not np.array_equal(n0,names): raise ValueError('Blendshape schema changed')
                    x[i]=v
                # No guessed category names if all initial clips lack a face.
                if names is None: raise RuntimeError('No valid face yet; cannot establish feature schema')
                n=names
                tmp=p.with_suffix('.tmp')
                with tmp.open('wb') as out: np.savez_compressed(out,x=x,names=n,meta=np.array(meta))
                os.replace(tmp,p); timings.append(time.perf_counter()-tick); done+=1
            if names is None: names=n
            if not np.array_equal(n,names): raise ValueError('Blendshape schema mismatch')
            coverage.extend(np.isfinite(x).all(1).tolist())
            if done==12 and len(timings)==12:
                eta=(time.perf_counter()-start+np.mean(timings)*(missing-done))/60
                print(f'Projected total extraction: {eta:.2f} min; cap={cap}',flush=True)
                if eta>cap: print('Projected budget exceeded; cached work preserved.'); return False
                # avoid repeating the estimate for subsequent cache hits
                timings.append(float(np.mean(timings)))
            if j%100==0 or j==len(rows): print(f'Blendshapes {j}/{len(rows)} | elapsed={(time.perf_counter()-start)/60:.2f} min',flush=True)
    rate=float(np.mean(coverage)); print(f'Valid single-face frame coverage: {rate:.2%}',flush=True)
    if rate<.75: print('Coverage below 75%; stop before training.'); return False
    marker={'signature':signature,'clip_ids':[r['id'] for r in rows],'coverage':rate,'names':names.tolist()}
    tmp=CACHE/'complete.tmp'; tmp.write_text(json.dumps(marker,indent=2)); os.replace(tmp,CACHE/'complete.json'); return True

def sequences(rows):
    marker=json.loads((CACHE/'complete.json').read_text())
    if marker['clip_ids']!=[r['id'] for r in rows] or not marker['signature'].startswith(hashlib.sha256(MODEL.read_bytes()).hexdigest()+':'): raise ValueError('Cache provenance mismatch')
    x=np.full((len(rows),8,52),np.nan,np.float32); lengths=[]
    for i,r in enumerate(rows):
        p,m=cache_key(r,marker['signature']); a,n=read(p,m,len(r['paths']))
        assert n.tolist()==marker['names']; x[i,:len(a)]=a; lengths.append(len(a))
    return x,np.array(lengths)

def summarize(x):
    out=np.full((len(x),156),np.nan,np.float32)
    for i,a in enumerate(x):
        valid=np.isfinite(a).all(1); z=a[valid]
        if len(z): out[i,:52]=z.mean(0)
        if len(z)>=2: out[i,52:104]=z.std(0)
        pairs=valid[1:]&valid[:-1]
        if pairs.any(): out[i,104:]=np.abs(np.diff(a,axis=0)[pairs]).mean(0)
    return out

def metrics(y,p,k):
    from sklearn.metrics import average_precision_score,roc_auc_score,balanced_accuracy_score,f1_score,recall_score,precision_score
    pred=p>=.5; n=int(len(y)*.2); top=np.argsort(-p,kind='stable')[:n]
    return dict(fold=k,AP=float(average_precision_score(y,p)),ROC_AUC=float(roc_auc_score(y,p)),BA=float(balanced_accuracy_score(y,pred)),macro_F1=float(f1_score(y,pred,average='macro')),recall=float(recall_score(y,pred,zero_division=0)),precision=float(precision_score(y,pred,zero_division=0)),budget20_recall=float(y[top].sum()/y.sum()),budget20_precision=float(y[top].mean()))

def fit_gru(cnn,bs,lengths,y,t,h,enhanced):
    import torch
    from torch import nn
    from torch.nn.utils.rnn import pack_padded_sequence
    from sklearn.preprocessing import StandardScaler
    torch.manual_seed(SEED)
    # Fit normalization solely on real training frames; ignore padding.
    valid=np.arange(8)[None,:]<lengths[:,None]
    scaler=StandardScaler().fit(cnn[t][valid[t]])
    a=scaler.transform(cnn.reshape(-1,1280)).reshape(cnn.shape).astype(np.float32)
    if enhanced:
        bvalid=np.isfinite(bs).all(2)&valid
        if not bvalid[t].any(): raise ValueError('No usable training blendshapes')
        bsc=StandardScaler().fit(bs[t][bvalid[t]])
        b=np.zeros_like(bs); b[bvalid]=bsc.transform(bs[bvalid]); b=np.clip(b,-8,8)
        b=np.concatenate([b,bvalid[:,:,None].astype(np.float32)],2)
    else: b=np.zeros((len(a),8,53),np.float32)
    class Net(nn.Module):
        def __init__(self):
            super().__init__(); self.visual=nn.Sequential(nn.Linear(1280,128),nn.LayerNorm(128),nn.ReLU()); self.gru=nn.GRU(128+(53 if enhanced else 0),64,batch_first=True,bidirectional=True); self.head=nn.Sequential(nn.LayerNorm(128),nn.Dropout(.3),nn.Linear(128,1))
        def forward(self,x,b,l):
            z=self.visual(x)
            if enhanced:z=torch.cat([z,b],-1)
            _,hidden=self.gru(pack_padded_sequence(z,l,batch_first=True,enforce_sorted=False))
            return self.head(torch.cat([hidden[0],hidden[1]],1)).squeeze(-1)
    m=Net(); opt=torch.optim.AdamW(m.parameters(),lr=.001,weight_decay=.01)
    weight=torch.tensor(float(np.sqrt((y[t]==0).sum()/(y[t]==1).sum())))
    loss_fn=nn.BCEWithLogitsLoss(pos_weight=weight)
    A,B,L,Y=map(torch.from_numpy,(a,b,lengths.astype(np.int64),y.astype(np.float32)))
    rng=np.random.default_rng(SEED)
    for epoch in range(10):
        m.train()
        for ix in np.array_split(rng.permutation(np.flatnonzero(t)),int(np.ceil(t.sum()/64))):
            opt.zero_grad(set_to_none=True); loss=loss_fn(m(A[ix],B[ix],L[ix]),Y[ix]); loss.backward(); nn.utils.clip_grad_norm_(m.parameters(),1.); opt.step()
    m.eval()
    with torch.no_grad(): p=torch.cat([m(A[ix],B[ix],L[ix]).sigmoid() for ix in np.array_split(np.flatnonzero(h),int(np.ceil(h.sum()/64)))]).numpy()
    if not np.isfinite(p).all(): raise ValueError('Nonfinite prediction')
    return p

def compare(rows,ids,y,g,f,sel):
    import torch
    from experiments.video_encoder_pilot import control_features
    from experiments.architecture_experiments import load_split
    from experiments.fusion_nested_selection import build
    from sklearn.pipeline import make_pipeline
    from sklearn.compose import ColumnTransformer
    from sklearn.preprocessing import StandardScaler
    from sklearn.impute import SimpleImputer
    from sklearn.decomposition import PCA
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits
    torch.set_num_threads(4)
    bs,lengths=sequences(rows); z=summarize(bs)
    base=control_features(ids)[sel]; assert base.shape==(988,408)
    args=SimpleNamespace(cache_dir=ROOT/'cache'/'engageguard_mobilenet_v2',splits_dir=ROOT/'processed'/'daisee')
    x,labels,cache_ids,n,subjects,verified=load_split(args,'train')
    lookup={i:j for j,i in enumerate(cache_ids)}; ix=[lookup[i] for i in ids[sel]]
    assert verified and np.array_equal(n[ix].numpy(),lengths) and np.array_equal(labels[ix].numpy(),1-y[sel]) and np.array_equal(np.array(subjects)[ix],g[sel])
    cnn=x[ix,:8].float().numpy(); del x
    y=y[sel]; g=g[sel]; f=f[sel]
    names=['control','blendshapes','control_plus_blendshapes','cnn_bigru','cnn_bigru_plus_blendshapes']; res={n:[] for n in names}
    def prep(): return make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler())
    def clf(): return LogisticRegression(C=.01,max_iter=1000,random_state=42)
    out=Path('experiments/results')/('behavioral_temporal_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.json'); out.parent.mkdir(parents=True,exist_ok=True)
    report={'scope':'enriched train-only development pilot','test_accessed':False,'validation_accessed':False,'results':res,'gru_epochs':10,'model_sha256':hashlib.sha256(MODEL.read_bytes()).hexdigest()}
    with threadpool_limits(limits=4):
        for k in range(3):
            h=f==k; t=~h; assert not set(g[t])&set(g[h])
            models=[(build('lr_C0.01',4),base),(make_pipeline(prep(),clf()),z),(make_pipeline(ColumnTransformer([('dino',make_pipeline(StandardScaler(),PCA(n_components=64,random_state=42,svd_solver='randomized')),slice(0,384)),('geo',prep(),slice(384,408)),('behavior',prep(),slice(408,None))]),clf()),np.c_[base,z])]
            for name,(m,a) in zip(names,models):
                m.fit(a[t],1-y[t]); p=m.predict_proba(a[h])[:,0]; r=metrics(y[h],p,k); res[name].append(r); print(name,r,flush=True)
            for name,enhanced in zip(names[3:],[False,True]):
                p=fit_gru(cnn,bs,lengths,y,t,h,enhanced); r=metrics(y[h],p,k); res[name].append(r); print(name,r,flush=True)
            out.write_text(json.dumps(report,indent=2),encoding='utf-8')
    b=np.array([r['AP'] for r in res['control']]); assert np.allclose(b,CONTROL,atol=1e-6,rtol=0), 'Historical control did not reproduce'
    summary={}
    for name,rs in res.items():
        a=np.array([r['AP'] for r in rs]); delta=a-b
        advance=bool(delta.mean()>=.03 and (delta>0).sum()>=2 and delta.min()>=-.02 and a.mean()>PREVIOUS and name in ('control_plus_blendshapes','cnn_bigru_plus_blendshapes'))
        s={'mean_AP':float(a.mean()),'mean_ROC_AUC':float(np.mean([r['ROC_AUC'] for r in rs])),'gain_vs_control':float(delta.mean()),'wins_vs_control':int((delta>0).sum()),'worst_fold_delta':float(delta.min()),'advance':advance}
        if name=='cnn_bigru_plus_blendshapes':
            gain=float(a.mean()-np.mean([r['AP'] for r in res['cnn_bigru']])); s['gain_vs_matched_cnn_bigru']=gain; s['advance']=bool(advance and gain>0)
        summary[name]=s
    report['summary']=summary; out.write_text(json.dumps(report,indent=2),encoding='utf-8'); print(json.dumps(summary,indent=2)); print('Saved:',out,'\nNo data uploaded. No app changes.')

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['extract','compare'],required=True); p.add_argument('--max-minutes',type=float,default=15); a=p.parse_args()
    if a.max_minutes<=0: p.error('positive time cap required')
    rows,ids,y,g,f,sel=population()
    if a.mode=='extract':
        if not extract(rows,a.max_minutes): raise SystemExit(2)
    else: compare(rows,ids,y,g,f,sel)
if __name__=='__main__': main()
