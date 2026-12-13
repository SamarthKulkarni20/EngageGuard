"""Matched CMOSE -> DAiSEE transfer pilot. Local train split only; ranking metrics only.
Run from EngageGuard in .venv. Reuses benchmark's exact OpenFace fast pipeline.
"""
import argparse, hashlib, json, time, tempfile, math
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
from experiments.active import cmose_temporal_pretrain as src
from experiments.active import openface_fast_benchmark as fast
from experiments.active import dense_behavioral_pilot as dense
from experiments.active import behavioral_temporal_pilot as sparse
from experiments.active import behavioral_full_training as full

CACHE=src.ROOT/'cache'/'openface_fast32_target_pilot_v1'
SOURCE_HASH='b13e4a6140ecb9999469ffb01858c82ef18b4e861f79c1c9e7e596e0efee571f'
PROTOCOL='benchmark-presample-endpoints32-MJPG-22features-mask-v1'
EXPECTED=np.array([.5767660406812262,.4516917547762581,.6482690435237244])
SEEDS=(42,123)
EPOCHS=8


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()


def checkpoint():
    import torch
    path=fast.RUN/'source_pretrained.pt'
    if sha(path)!=SOURCE_HASH: raise ValueError('Source checkpoint differs from benchmark')
    b=json.loads((fast.OUT/'benchmark.json').read_text(encoding='utf-8'))
    if not b['advance'] or b['source_sha256']!=SOURCE_HASH: raise ValueError('Benchmark gate/provenance mismatch')
    ck=torch.load(path,map_location='cpu',weights_only=True)
    if ck['features']!=src.FEATURES or ck['protocol']!=src.PROTOCOL: raise ValueError('Checkpoint schema mismatch')
    mean,std=ck['mean'].numpy(),ck['std'].numpy()
    if mean.shape!=(22,) or std.shape!=(22,) or not np.isfinite(mean).all() or not np.isfinite(std).all() or (std<=0).any(): raise ValueError('Invalid normalization')
    return ck


def installation_signature(exe):
    import cv2
    exe=exe.resolve()
    if not exe.is_file(): raise FileNotFoundError(exe)
    models=[exe.parent/'model'/'patch_experts'/f'cen_patches_{v}_of.dat' for v in ('0.25','0.35','0.50','1.00')]
    return json.dumps([PROTOCOL,str(exe),sha(exe),[(p.name,sha(p)) for p in models],cv2.__version__,sha(Path(fast.__file__)),sha(Path(src.__file__))],sort_keys=True)


def population():
    from experiments.video_encoder_pilot import dataset
    rows,ids,y,g,f,sel=dataset()
    return ids[sel],y[sel],g[sel],f[sel],[Path(rows[i]['video_path']) for i in sel]


def key(clip,video,sig):
    s=video.stat(); meta=json.dumps([str(clip),str(video),s.st_size,s.st_mtime_ns,sig],sort_keys=True)
    return CACHE/(hashlib.sha256(meta.encode()).hexdigest()+'.npz'),meta


def read(path,meta):
    with np.load(path,allow_pickle=False) as z:
        x=z['x']; m=z['mask']; issue=str(z['issue'].item()); saved=str(z['meta'].item())
    if saved!=meta or x.shape!=(32,22) or m.shape!=(32,) or m.dtype!=np.bool_ or np.any(np.isinf(x)) or not np.array_equal(np.isfinite(x).all(1),m) or not np.isnan(x[~m]).all(): raise ValueError('Invalid cache '+str(path))
    return x,m,issue


def extract(exe,ids,paths,sig,cap):
    import cv2
    cv2.setNumThreads(1); CACHE.mkdir(parents=True,exist_ok=True)
    plans=[key(i,p,sig) for i,p in zip(ids,paths)]; missing=sum(not p.exists() for p,_ in plans)
    print(f'OpenFace cache: {len(ids)-missing} existing, {missing} missing',flush=True)
    start=time.monotonic(); durations=[]; nbad=0
    for i,(clip,video,(p,meta)) in enumerate(zip(ids,paths,plans),1):
        if p.exists(): x,m,issue=read(p,meta)
        else:
            if time.monotonic()-start>=cap*60: print('Cap reached, rerun to resume.'); return False
            tick=time.monotonic(); issue=''
            with tempfile.TemporaryDirectory(dir=CACHE) as td:
                d=Path(td); sampled=d/'sample.avi'
                try: fast.presample(video,sampled)
                except ValueError as e:
                    issue='presample: '+str(e); x=np.full((32,22),np.nan,np.float32); m=np.zeros(32,bool)
                else:
                    # Runtime/installation errors are fatal, not silently classified as missing data.
                    x,m=fast.extract(exe,sampled,d/'out')
            if m.sum()<24 and not issue: issue='low coverage'
            src.write_npz(p,x=x,mask=m,meta=np.array(meta),issue=np.array(issue))
            durations.append(time.monotonic()-tick)
            if len(durations)==12:
                eta=(time.monotonic()-start+np.mean(durations)*(missing-len(durations)))/60
                print(f'Projected remaining-run total: {eta:.2f} min; cap={cap}',flush=True)
                if eta>cap: print('Projected cap exceeded; cache retained.'); return False
        nbad+=int(m.sum()<24)
        if issue: print(f'Quality warning {clip}: {issue}; valid={m.sum()}',flush=True)
        if i%50==0 or i==len(ids): print(f'OpenFace {i}/{len(ids)} | elapsed {(time.monotonic()-start)/60:.2f} min | low coverage {nbad}',flush=True)
        if nbad>math.floor(.02*len(ids)): raise ValueError('More than 2% low-coverage clips; stop')
    print('Extraction complete. No raw video or CSV retained.',flush=True); return True


def fit_target(x,m,y,ck,transfer,seed):
    import torch
    from torch.utils.data import DataLoader,TensorDataset
    if len(set(y))!=2: raise ValueError('Both classes required')
    torch.manual_seed(seed); model=src.make_model()
    if transfer:
        # Same randomly initialized target head, only temporal encoder differs.
        model.gru.load_state_dict({k[4:]:v for k,v in ck['state_dict'].items() if k.startswith('gru.')})
    z=src.normalize(x,m,ck['mean'].numpy(),ck['std'].numpy()); target=y.astype(np.float32)
    dl=DataLoader(TensorDataset(torch.from_numpy(z),torch.from_numpy(target)),batch_size=64,shuffle=True,generator=torch.Generator().manual_seed(seed),num_workers=0)
    opt=torch.optim.AdamW(model.parameters(),lr=1e-3,weight_decay=1e-3)
    lossfn=torch.nn.BCEWithLogitsLoss(pos_weight=torch.tensor(float(np.sqrt((len(y)-y.sum())/y.sum()))))
    for e in range(EPOCHS):
        model.train(); losses=[]
        for a,b in dl:
            opt.zero_grad(); loss=lossfn(model(a),b); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),2.0); opt.step(); losses.append(float(loss.detach()))
        if e==EPOCHS-1: print(f'  transfer={transfer} seed={seed} epoch {e+1} loss={np.mean(losses):.4f}',flush=True)
    return model


def percentile(train,p):
    # Mid-rank empirical CDF, estimated only from outer training predictions.
    a=np.sort(np.asarray(train)); p=np.asarray(p)
    if not len(a) or not np.isfinite(a).all() or not np.isfinite(p).all(): raise ValueError('Invalid scores')
    return (np.searchsorted(a,p,'left')+np.searchsorted(a,p,'right'))/(2*len(a))


def rank_metrics(y,p):
    from sklearn.metrics import average_precision_score,roc_auc_score
    if not np.isfinite(p).all() or len(set(y))!=2: raise ValueError('Invalid predictions or labels')
    top=np.argsort(-p,kind='stable')[:int(.2*len(y))]
    return {'AP':float(average_precision_score(y,p)),'ROC_AUC':float(roc_auc_score(y,p)),'budget20_recall':float(y[top].sum()/y.sum()),'budget20_precision':float(y[top].mean())}


def evaluate(x,m,d,y,g,f,ck,verify=True):
    from threadpoolctl import threadpool_limits
    names=('dense_control','scratch','transfer','scratch_fusion','transfer_fusion')
    results={n:[] for n in names}; preds={n:np.full(len(y),np.nan) for n in names}; eligible=m.sum(1)>=24
    with threadpool_limits(limits=4):
        for k in range(3):
            t=np.flatnonzero(f!=k); h=np.flatnonzero(f==k); tv=t[eligible[t]]; hv=h[eligible[h]]
            if set(g[t])&set(g[h]): raise ValueError('Subject overlap')
            if min(len(tv),len(hv))==0: raise ValueError('No valid data')
            ctl=full.build('blendshapes'); ctl.fit(d[t],1-y[t]); raw=full.risk_scores(ctl,d[h]); base=percentile(full.risk_scores(ctl,d[t]),raw)
            preds['dense_control'][h]=raw
            if verify and abs(rank_metrics(y[h],raw)['AP']-EXPECTED[k])>1e-6: raise ValueError('Dense control failed reproduction')
            for transfer in (False,True):
                name='transfer' if transfer else 'scratch'; trainp=[]; holdp=[]
                for seed in SEEDS:
                    net=fit_target(x[tv],m[tv],y[tv],ck,transfer,seed)
                    args=(ck['mean'].numpy(),ck['std'].numpy())
                    trainp.append(src.predict(net,x[tv],m[tv],*args)); holdp.append(src.predict(net,x[hv],m[hv],*args))
                # All candidates evaluated on same population. For low-coverage clips use the dense control percentile.
                # Same scale used for both neural variants, even when no low-coverage clips exist.
                pct=base.copy(); pct[eligible[h]]=percentile(np.mean(trainp,axis=0),np.mean(holdp,axis=0))
                preds[name][h]=pct; preds[name+'_fusion'][h]=(pct+base)/2
            for n in names:
                r=rank_metrics(y[h],preds[n][h]); r['fold']=k; results[n].append(r); print(n,json.dumps(r),flush=True)
    return results,preds


def summarize(results):
    summary={n:{'mean_'+key:float(np.mean([r[key] for r in rr])) for key in ('AP','ROC_AUC','budget20_recall','budget20_precision')} for n,rr in results.items()}
    for name,ref in [('transfer','scratch'),('transfer_fusion','scratch_fusion')]:
        a=summary[name]; b=summary[ref]; c=summary['dense_control']; delta=np.array([r['AP'] for r in results[name]])-np.array([r['AP'] for r in results[ref]]); dc=np.array([r['AP'] for r in results[name]])-np.array([r['AP'] for r in results['dense_control']])
        a.update(matched_control=ref,transfer_AP_gain=float(delta.mean()),transfer_fold_wins=int((delta>0).sum()),worst_transfer_delta=float(delta.min()),dense_AP_gain=float(dc.mean()),dense_fold_wins=int((dc>0).sum()),worst_dense_delta=float(dc.min()),dense_budget20_gain=a['mean_budget20_recall']-c['mean_budget20_recall'])
        a['advance']=bool(a['transfer_AP_gain']>=.03 and a['transfer_fold_wins']>=2 and a['worst_transfer_delta']>=-.02 and a['dense_AP_gain']>=.03 and a['dense_fold_wins']>=2 and a['worst_dense_delta']>=-.02 and a['dense_budget20_gain']>=.05)
    return summary


def compare(ids,y,g,f,paths,sig,ck):
    import torch
    torch.set_num_threads(4)
    items=[read(*key(i,p,sig)) for i,p in zip(ids,paths)]; x=np.stack([r[0] for r in items]); m=np.stack([r[1] for r in items]); valid=m.sum(1)>=24
    quality={'eligible':int(valid.sum()),'low_coverage':int((~valid).sum()),'valid_frame_fraction':float(m.mean()),'by_fold_class':{f'{k}:{c}':int((~valid & (f==k)&(y==c)).sum()) for k in range(3) for c in (0,1)}}
    if (~valid).mean()>.02: raise ValueError('Coverage gate failed')
    print('Quality:',json.dumps(quality),flush=True)
    dense.CACHE=src.ROOT/'cache'/'blendshapes_dense32_train_pilot_v1'
    z,_=dense.dense_sequences(ids,paths); d=sparse.summarize(z)
    if d.shape!=(988,156): raise ValueError('Dense feature mismatch')
    results,preds=evaluate(x,m,d,y,g,f,ck); summary=summarize(results)
    out=Path('experiments/results')/('cmose_transfer_pilot_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True,exist_ok=False)
    report={'scope':'988 enriched DAiSEE train clips; repeated development folds, ranking only','source_sha256':SOURCE_HASH,'extraction_signature':sig,'quality':quality,'seeds':SEEDS,'epochs':EPOCHS,'protocol':'matched source normalization, same fresh target head, GRU initialization only differs; fixed equal train-CDF percentile fusion; low-coverage fallback to dense percentile','gate':'AP gain >=3pp, >=2 fold wins, worst delta >=-2pp against both matched scratch and dense control; dense budget20 recall gain >=5pp','summary':summary,'results':results,'validation_accessed':False,'test_accessed':False}
    (out/'evaluation.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8'); src.write_npz(out/'predictions.npz',clip_ids=ids,labels_risk=y,subjects=g,fold=f,valid=valid,**preds)
    print(json.dumps(summary,indent=2)); print('Saved:',out,'\nNo target final checkpoint, validation/test access, uploads or app changes.',flush=True)


def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',required=True,choices=['extract','compare']); p.add_argument('--openface',required=True); p.add_argument('--max-minutes',type=float,default=60); a=p.parse_args()
    if not math.isfinite(a.max_minutes) or a.max_minutes<=0: p.error('Positive finite cap required')
    exe=Path(a.openface).resolve(); ck=checkpoint(); sig=installation_signature(exe); ids,y,g,f,paths=population()
    if a.mode=='extract':
        if not extract(exe,ids,paths,sig,a.max_minutes): raise SystemExit(2)
    else: compare(ids,y,g,f,paths,sig,ck)

if __name__=='__main__': main()
