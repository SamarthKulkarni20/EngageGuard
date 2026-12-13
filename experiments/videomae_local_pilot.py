"""Local-only, train-only frozen VideoMAE pilot; no cloud or validation/test access."""
import argparse, hashlib, json, math, os, time
from datetime import datetime, timezone
from pathlib import Path
import numpy as np

ROOT = Path(r'D:\EngageGuardData')
MODEL = ROOT/'pretrained'/'videomae_small_safe'
CACHE = ROOT/'cache'/'videomae_small_2x16_8fps_v1'
CONTROL = np.array([.4161125680977518,.3553874177337488,.373445416767068])
COMBINED = .3914689804165749


def decode(path):
    import cv2
    cap = cv2.VideoCapture(str(path))
    try:
        fps=cap.get(cv2.CAP_PROP_FPS); count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not cap.isOpened() or not math.isfinite(fps) or fps<8 or count<16:
            raise ValueError('Unsupported video')
        views=[np.rint(c*(count-1)+(np.arange(16)-7.5)*fps/8).astype(int) for c in (.25,.75)]
        if any(v[0]<0 or v[-1]>=count or len(set(v))!=16 for v in views):
            raise ValueError('Insufficient frames')
        wanted=set(np.concatenate(views)); frames={}
        for i in range(max(wanted)+1):
            if not cap.grab(): raise ValueError('Incomplete video')
            if i in wanted:
                ok, frame=cap.retrieve()
                if not ok or frame is None: raise ValueError('Decode failed')
                frames[i]=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
        return [[frames[int(i)] for i in v] for v in views]
    finally: cap.release()


def model_hash(folder):
    h=hashlib.sha256()
    for name in ('model.safetensors','config.json','preprocessor_config.json'):
        p=folder/name
        if not p.is_file(): raise FileNotFoundError(p)
        h.update(name.encode())
        with p.open('rb') as f:
            for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()


def key(row, signature):
    path=Path(row['video_path']); s=path.stat()
    meta=json.dumps(dict(clip=row['clip_id'],path=str(path),size=s.st_size,mtime=s.st_mtime_ns,
                         model=signature,protocol='2x16 8fps centers .25/.75 mean classifier-input fp32 v1'),sort_keys=True)
    return CACHE/(hashlib.sha256(meta.encode()).hexdigest()+'.npz'),meta


def read_cache(p,meta,dim):
    with np.load(p,allow_pickle=False) as f:
        x=f['feature']
        if str(f['meta'].item())!=meta or x.shape!=(dim,) or not np.isfinite(x).all():
            raise ValueError(f'Invalid cache record: {p}')
        return x.astype(np.float32)


def compare(base, video, y, groups, folds):
    from sklearn.compose import ColumnTransformer
    from sklearn.pipeline import make_pipeline
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import StandardScaler
    from sklearn.decomposition import PCA
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score,roc_auc_score
    from threadpoolctl import threadpool_limits
    def proj(): return make_pipeline(StandardScaler(),PCA(n_components=64,random_state=42,svd_solver='randomized'))
    def geo(): return make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler())
    data={'control':base,'videomae':video,'combined':np.c_[base,video]}
    results={n:[] for n in data}
    with threadpool_limits(limits=4):
        for k in range(3):
            t=folds!=k; h=~t
            assert not set(groups[t])&set(groups[h])
            for n,x in data.items():
                if n=='videomae': prep=proj()
                else:
                    cols=[('dino',proj(),slice(0,384)),('geo',geo(),slice(384,408))]
                    if n=='combined': cols.append(('video',proj(),slice(408,None)))
                    prep=ColumnTransformer(cols)
                m=make_pipeline(prep,LogisticRegression(C=.01,max_iter=1000,random_state=42))
                m.fit(x[t],1-y[t]); p=m.predict_proba(x[h])[:,0]
                r=dict(fold=k,AP=float(average_precision_score(y[h],p)),ROC_AUC=float(roc_auc_score(y[h],p)),n=int(h.sum()),minority=int(y[h].sum()))
                results[n].append(r); print(n,r,flush=True)
    actual=np.array([r['AP'] for r in results['control']])
    summary={}
    for n,rs in results.items():
        vals=np.array([r['AP'] for r in rs]); gain=float((vals-actual).mean()); wins=int((vals>actual).sum()); worst=float((vals-actual).min())
        summary[n]=dict(mean_AP=float(vals.mean()),mean_ROC_AUC=float(np.mean([r['ROC_AUC'] for r in rs])),gain_vs_control=gain,wins_vs_control=wins,worst_fold_delta=worst,gain_vs_previous_combined=float(vals.mean()-COMBINED),advance=bool(n!='control' and gain>=.03 and wins>=2 and worst>=-.02 and vals.mean()>COMBINED))
    return results,summary,actual


def main():
    p=argparse.ArgumentParser(); p.add_argument('--max-extraction-minutes',type=float,default=45); p.add_argument('--threads',type=int,default=4); a=p.parse_args()
    if not 1<=a.threads<=8 or a.max_extraction_minutes<=0: p.error('Invalid limits')
    os.environ['HF_HUB_OFFLINE']='1'; os.environ['TRANSFORMERS_OFFLINE']='1'; os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
    import torch, cv2, transformers
    from transformers import VideoMAEForVideoClassification,VideoMAEImageProcessor
    from experiments.video_encoder_pilot import dataset,control_features
    torch.set_num_threads(a.threads); cv2.setNumThreads(1)
    signature=model_hash(MODEL)+':'+transformers.__version__+':'+torch.__version__+':'+cv2.__version__
    model,info=VideoMAEForVideoClassification.from_pretrained(MODEL,local_files_only=True,use_safetensors=True,output_loading_info=True)
    issues={k:v for k,v in info.items() if v}
    if issues: raise RuntimeError(f'Checkpoint not loaded exactly: {issues}')
    if model.config.num_frames!=16 or model.config.num_labels!=400: raise RuntimeError('Unexpected checkpoint configuration')
    proc=VideoMAEImageProcessor.from_pretrained(MODEL,local_files_only=True)
    dim=model.config.hidden_size
    model.classifier=torch.nn.Identity(); model.eval()
    print(f'Exact local checkpoint load passed: hidden={dim}, torch={torch.__version__}, transformers={transformers.__version__}',flush=True)
    rows,ids,y,g,folds,selected=dataset()
    assert len(selected)==988 and y[selected].sum()==247 and len(set(g[selected]))==67
    CACHE.mkdir(parents=True,exist_ok=True)
    records={int(i):key(rows[i],signature) for i in selected}
    missing=[int(i) for i in selected if not records[int(i)][0].exists()]
    print(f'Pilot cache: {988-len(missing)} existing, {len(missing)} missing',flush=True)
    def extract(i):
        path,meta=records[i]
        if path.exists(): return read_cache(path,meta,dim)
        with torch.inference_mode():
            views=[]
            for frames in decode(Path(rows[i]['video_path'])):
                z=proc(frames,return_tensors='pt')['pixel_values']
                if tuple(z.shape)!=(1,16,3,224,224): raise ValueError(f'Unexpected input {z.shape}')
                views.append(model(pixel_values=z).logits[0].cpu().numpy())
        x=np.mean(views,axis=0).astype(np.float32)
        if x.shape!=(dim,) or not np.isfinite(x).all(): raise ValueError('Invalid features')
        tmp=path.with_suffix('.tmp')
        with tmp.open('wb') as f: np.savez(f,feature=x,meta=np.array(meta))
        os.replace(tmp,path)
        return x
    out=Path('experiments/results')/('videomae_local_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.json')
    out.parent.mkdir(parents=True,exist_ok=True)
    report=dict(scope='988 enriched training-only development clips',model='MCG-NJU/videomae-small-finetuned-kinetics',revision='1bf2b82c809609f5df1ea7648aee577e2e486b63',signature=signature,validation_accessed=False,test_accessed=False,cap_minutes=a.max_extraction_minutes)
    def save(): out.write_text(json.dumps(report,indent=2),encoding='utf-8')
    rng=np.random.default_rng(43); bench=[]
    for k in range(3):
        for c in (0,1):
            eligible=[i for i in missing if folds[i]==k and y[i]==c]
            if eligible: bench.append(int(rng.choice(eligible)))
    if not bench and missing: bench=missing[:6]
    times=[]; started=time.perf_counter()
    for i in bench:
        t=time.perf_counter(); extract(i); times.append(time.perf_counter()-t)
        print(f'Benchmark {len(times)}/{len(bench)}: {times[-1]:.2f} s/clip',flush=True)
        if time.perf_counter()-started>=a.max_extraction_minutes*60: break
    remaining=[i for i in missing if not records[i][0].exists()]
    projected=(sum(times)+float(np.mean(times))*len(remaining))/60 if times else 0.
    report.update(benchmark_seconds=times,projected_extraction_minutes=projected)
    print(f'Projected extraction time: {projected:.2f} min; cap {a.max_extraction_minutes:.1f} min',flush=True)
    if projected>a.max_extraction_minutes:
        report['status']='stopped: projected extraction exceeds time cap'; save(); print('Saved:',out); return
    for j,i in enumerate(remaining,1):
        if time.perf_counter()-started>=a.max_extraction_minutes*60:
            report['status']='stopped: extraction time cap reached'; save(); print('Saved:',out); return
        extract(i)
        if j==1 or j%25==0 or j==len(remaining): print(f'Extraction {988-len(remaining)+j}/988 | elapsed {(time.perf_counter()-started)/60:.2f} min',flush=True)
    video=np.stack([read_cache(*records[int(i)],dim) for i in selected]); del model,proc
    base=control_features(ids)[selected]
    assert base.shape==(988,408)
    results,summary,actual=compare(base,video,y[selected],g[selected],folds[selected])
    report.update(results=results,summary=summary,control_reproduced=bool(np.allclose(actual,CONTROL,atol=1e-5,rtol=0)))
    if not report['control_reproduced']:
        report['status']='blocked: historical control mismatch'
        for v in summary.values(): v['advance']=False
    else: report['status']='completed'
    save(); print(json.dumps(report,indent=2)); print('Saved:',out); print('No data uploaded. No app changes.')

if __name__=='__main__': main()
