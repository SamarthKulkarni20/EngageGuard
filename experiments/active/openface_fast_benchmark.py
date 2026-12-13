"""Paired target-train-only extraction feasibility check. No target training or uploads."""
import argparse, json, subprocess, tempfile, time, hashlib
from pathlib import Path
import numpy as np
from experiments.active import cmose_temporal_pretrain as src
from experiments.video_encoder_pilot import dataset

RUN=Path('experiments/results/cmose_temporal_pretrain_20261209_142851_231123')
OUT=src.ROOT/'cache'/'openface_fast_benchmark_v1'

def extract(exe,video,folder):
    folder.mkdir(parents=True,exist_ok=True)
    p=subprocess.run([str(exe),'-f',str(video),'-out_dir',str(folder),'-aus','-gaze','-pose'],cwd=exe.parent,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180)
    (folder/'run.log').write_bytes(p.stdout)
    files=list(folder.glob('*.csv'))
    if p.returncode or len(files)!=1: raise RuntimeError(f'OpenFace failed: {p.returncode}; {folder}')
    return src.sample_csv(files[0])

def presample(video,dest):
    import cv2
    cap=cv2.VideoCapture(str(video)); writer=None
    try:
        n=int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); fps=cap.get(cv2.CAP_PROP_FPS)
        if not cap.isOpened() or n<32 or not np.isfinite(fps) or fps<=0: raise ValueError('Invalid video metadata')
        ix=np.rint(np.linspace(0,n-1,32)).astype(int); wanted=set(ix.tolist()); written=0
        for i in range(n):
            if not cap.grab(): raise ValueError(f'Incomplete decoding at frame {i}/{n}')
            if i not in wanted: continue
            ok,frame=cap.retrieve()
            if not ok or frame is None: raise ValueError('Frame retrieve failed')
            if writer is None:
                h,w=frame.shape[:2]
                writer=cv2.VideoWriter(str(dest),cv2.VideoWriter_fourcc(*'MJPG'),32*fps/n,(w,h))
                if not writer.isOpened(): raise RuntimeError('Cannot create temporary AVI')
            writer.write(frame); written+=1
        if written!=32: raise ValueError(f'Expected 32 frames, wrote {written}')
    finally:
        cap.release()
        if writer is not None: writer.release()

def main():
    import torch, cv2
    p=argparse.ArgumentParser(); p.add_argument('--openface',required=True); a=p.parse_args(); exe=Path(a.openface).resolve()
    if not exe.is_file(): raise FileNotFoundError(exe)
    torch.set_num_threads(4); cv2.setNumThreads(1)
    ck=RUN/'source_pretrained.pt'; state=torch.load(ck,map_location='cpu',weights_only=True)
    if state['features']!=src.FEATURES or state['protocol']!=src.PROTOCOL: raise ValueError('Source schema mismatch')
    model=src.make_model(); model.load_state_dict(state['state_dict']); mean=state['mean'].numpy(); std=state['std'].numpy()
    rows,ids,y,g,folds,sel=dataset(); rng=np.random.default_rng(20261209); chosen=[]
    for k in range(3):
        for label in (0,1):
            pool=sel[(folds[sel]==k)&(y[sel]==label)]; chosen.extend(rng.choice(pool,2,replace=False).tolist())
    OUT.mkdir(parents=True,exist_ok=True); records=[]
    for i in chosen:
        video=Path(rows[i]['video_path']); record={'clip_id':str(ids[i]),'fold':int(folds[i]),'risk':int(y[i])}
        try:
            # No persistent frames, video or raw OpenFace CSVs.
            with tempfile.TemporaryDirectory(dir=OUT) as td:
                d=Path(td); tick=time.perf_counter(); x,m=extract(exe,video,d/'full'); record['full_seconds']=time.perf_counter()-tick
                tick=time.perf_counter(); fast=d/'sample.avi'; presample(video,fast); z,v=extract(exe,fast,d/'fast'); record['fast_seconds']=time.perf_counter()-tick
                record['full_valid']=int(m.sum()); record['fast_valid']=int(v.sum())
                if m.sum()<24 or v.sum()<24: raise ValueError('Insufficient valid samples')
                pred=src.predict(model,np.stack([x,z]),np.stack([m,v]),mean,std)
                record.update(full_score=float(pred[0]),fast_score=float(pred[1]),abs_score_delta=float(abs(pred[0]-pred[1])))
                common=m&v
                record['normalized_feature_mae']=float(np.abs((x[common]-z[common])/std).mean()) if common.any() else None
                src.write_npz(OUT/(str(ids[i])+'.npz'),full=x,full_mask=m,fast=z,fast_mask=v)
        except Exception as e:
            record['error']=str(e)
        records.append(record); print(json.dumps(record),flush=True)
    good=[r for r in records if 'error' not in r]; med=float(np.median([r['fast_seconds'] for r in good])) if good else None
    mean_delta=float(np.mean([r['abs_score_delta'] for r in good])) if good else None
    max_delta=max([r['abs_score_delta'] for r in good],default=None)
    from scipy.stats import spearmanr
    rho=float(spearmanr([r['full_score'] for r in good],[r['fast_score'] for r in good]).statistic) if len(good)>2 else float('nan')
    rho=rho if np.isfinite(rho) else None
    projected=med*988/60 if med is not None else None
    gate=len(good)==12 and projected<=60 and mean_delta<=.10 and max_delta<=.25 and rho is not None and rho>=.8
    report={'scope':'12 target training clips; engineering feasibility only; no accuracy claims','source_sha256':hashlib.sha256(ck.read_bytes()).hexdigest(),'samples':records,'successful_pairs':len(good),'median_fast_seconds':med,'projected_988_minutes':projected,'mean_abs_score_delta':mean_delta,'max_abs_score_delta':max_delta,'spearman_score_correlation':rho,'gate':'12/12 valid, projected <=60 min, mean delta <=.10, max delta <=.25, Spearman >=.8','advance':bool(gate)}
    (OUT/'benchmark.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8'); print(json.dumps(report,indent=2,allow_nan=False))
if __name__=='__main__': main()
