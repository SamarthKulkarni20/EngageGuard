"""Train-only density ablation. All video data stays on local disk.
Reuse Phase 19 sparse features and original subject folds. No validation/test.
Run extract in .venv-geometry, compare in .venv.
"""
import argparse
import hashlib
import json
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from experiments.active import behavioral_temporal_pilot as sparse
from experiments.active import behavioral_full_training as full

ROOT = sparse.ROOT
CACHE = ROOT / 'cache' / 'blendshapes_dense32_train_pilot_v1'
N = 32
PROTOCOL = 'uniform-midpoints-32-native-resolution-image-mode-2faces-v1'
EXPECTED = {
    'control': [.4161125680977518, .3553874177337488, .373445416767068],
    'sparse_behavior': [.5110359574932364, .43072258236427385, .49468360026218583],
    'sparse_fusion': [.486190322967999, .4134838290048949, .4255115757008001],
}


def population():
    from experiments.video_encoder_pilot import dataset
    rows, ids, y, groups, folds, selected = dataset()
    picked, ids2, y2, g2, f2, sel2 = sparse.population()
    for a, b in zip((ids,y,groups,folds,selected),(ids2,y2,g2,f2,sel2)):
        if not np.array_equal(a,b):
            raise ValueError('Population mismatch')
    assert len(selected)==988 and y[selected].sum()==247 and len(set(groups[selected]))==67
    paths = [Path(rows[i]['video_path']) for i in selected]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(path)
    return picked, ids, y, groups, folds, selected, paths


def indices(count):
    if count < N:
        raise ValueError('Too few source frames for 32 distinct samples')
    ix = np.floor((np.arange(N) + .5) * count / N).astype(np.int64)
    if len(set(ix)) != N or ix[0] < 0 or ix[-1] >= count:
        raise ValueError('Invalid sampling indices')
    return ix


def source_key(clip, path, signature):
    stat = path.stat()
    meta = json.dumps([str(clip), str(path), stat.st_size, stat.st_mtime_ns, signature], sort_keys=True)
    return CACHE / (hashlib.sha256(meta.encode()).hexdigest()+'.npz'), meta


def read_record(path, meta, names):
    with np.load(path, allow_pickle=False) as z:
        x = z['x']; saved = str(z['meta'].item()); n = z['names']; duration = float(z['duration'].item())
    if saved != meta or x.shape != (N,52) or not np.array_equal(n,names):
        raise ValueError('Cache provenance/schema mismatch')
    good = np.isfinite(x)
    if np.isinf(x).any() or np.any(good.any(1)!=good.all(1)) or np.any((x[good]<0)|(x[good]>1)) or not math.isfinite(duration) or duration<=0:
        raise ValueError('Invalid dense record')
    return x, duration


def schema():
    marker=json.loads((sparse.CACHE/'complete.json').read_text(encoding='utf-8'))
    digest=hashlib.sha256(sparse.MODEL.read_bytes()).hexdigest()
    if not marker['signature'].startswith(digest+':'):
        raise ValueError('Sparse checkpoint mismatch')
    names=np.asarray(marker['names'])
    assert names.shape==(52,) and len(set(names))==52
    return digest,names,marker


def extract(ids, paths, cap):
    import cv2
    import mediapipe as mp
    cv2.setNumThreads(1)
    if mp.__version__!='0.10.21':
        raise RuntimeError('Use existing .venv-geometry / MediaPipe 0.10.21')
    digest,names,_=schema()
    signature=':'.join([digest,mp.__version__,cv2.__version__,PROTOCOL])
    CACHE.mkdir(parents=True,exist_ok=True)
    planned=[source_key(i,p,signature) for i,p in zip(ids,paths)]
    missing=sum(not p.is_file() for p,m in planned)
    print(f'Dense cache: {len(ids)-missing} existing, {missing} missing',flush=True)
    vision=mp.tasks.vision
    options=vision.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=str(sparse.MODEL)),running_mode=vision.RunningMode.IMAGE,num_faces=2,output_face_blendshapes=True)
    start=time.perf_counter(); times=[]; good=0; durations=[]; decode_issues=[]
    with vision.FaceLandmarker.create_from_options(options) as detector:
        for j,(src,(p,meta)) in enumerate(zip(paths,planned),1):
            decode_missing=[]
            if p.is_file():
                x,duration=read_record(p,meta,names)
                with np.load(p,allow_pickle=False) as cached:
                    if 'decode_missing' in cached.files:
                        decode_missing=cached['decode_missing'].astype(int).tolist()
            else:
                if (time.perf_counter()-start)/60>=cap:
                    print('Time cap reached; cache retained. No comparison.',flush=True); return False
                tick=time.perf_counter()
                capv=cv2.VideoCapture(str(src))
                x=np.full((N,52),np.nan,np.float32)
                try:
                    fps=capv.get(cv2.CAP_PROP_FPS); count=int(capv.get(cv2.CAP_PROP_FRAME_COUNT))
                    if not capv.isOpened() or not math.isfinite(fps) or fps<=0:
                        raise ValueError('Video metadata invalid')
                    ix=indices(count); duration=count/fps
                    wanted={int(v):i for i,v in enumerate(ix)}
                    for i in range(int(ix[-1])+1):
                        # Decoder recovery v1: preserve original sampling positions.
                        if not capv.grab():
                            decode_missing.extend(slot for frame_index,slot in wanted.items() if frame_index>=i)
                            break
                        if i not in wanted: continue
                        ok,frame=capv.retrieve()
                        if not ok or frame is None:
                            decode_missing.append(wanted[i])
                            continue
                        result=detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)))
                        if len(result.face_landmarks)!=1 or len(result.face_blendshapes)!=1: continue
                        cats=sorted(result.face_blendshapes[0],key=lambda c:c.category_name)
                        n=np.array([c.category_name for c in cats]); values=np.array([c.score for c in cats],np.float32)
                        if not np.array_equal(n,names) or not np.isfinite(values).all() or np.any((values<0)|(values>1)):
                            raise ValueError('Unexpected blendshape output')
                        x[wanted[i]]=values
                except Exception:
                    print(f'Extraction failed for clip {ids[j-1]}: {src}',flush=True)
                    raise
                finally:
                    capv.release()
                tmp=p.with_suffix('.tmp')
                with tmp.open('wb') as fh:
                    np.savez_compressed(fh,x=x,names=names,meta=np.array(meta),duration=np.array(duration),decode_missing=np.asarray(decode_missing,dtype=np.int32))
                os.replace(tmp,p)
                times.append(time.perf_counter()-tick)
                if len(times)==12:
                    eta=((time.perf_counter()-start)+np.mean(times)*(missing-len(times)))/60
                    print(f'Projected total extraction: {eta:.2f} min; cap={cap:.1f}',flush=True)
                    if eta>cap:
                        print('Projected budget exceeded; cache retained. No comparison.',flush=True); return False
            if decode_missing:
                item={'clip_id':str(ids[j-1]),'missing_sample_slots':sorted(set(decode_missing)),
                      'valid_single_face_samples':int(np.isfinite(x).all(1).sum())}
                decode_issues.append(item)
                print(f"Decode warning: {item['clip_id']} | unavailable={len(item['missing_sample_slots'])}/{N}",flush=True)
            good+=int(np.isfinite(x).all(1).sum()); durations.append(duration)
            if j%50==0 or j==len(ids):
                print(f'Dense blendshapes {j}/{len(ids)} | elapsed={(time.perf_counter()-start)/60:.2f} min',flush=True)
    coverage=good/(N*len(ids))
    print(f'Valid single-face coverage: {coverage:.2%}',flush=True)
    issue_rate=len(decode_issues)/len(ids)
    audit={'total_clips':len(ids),'affected_clips':len(decode_issues),'affected_fraction':issue_rate,
           'missing_decode_samples':sum(len(r['missing_sample_slots']) for r in decode_issues),
           'issues':decode_issues,'policy':'original sampling positions; unavailable frames remain NaN; no clips dropped'}
    audit_tmp=CACHE/'decode_audit.tmp'
    audit_tmp.write_text(json.dumps(audit,indent=2),encoding='utf-8')
    os.replace(audit_tmp,CACHE/'decode_audit.json')
    print(f'Decode audit: {len(decode_issues)}/{len(ids)} affected clips ({issue_rate:.2%})',flush=True)
    if issue_rate>.01:
        print('More than 1% of clips affected by decoding. Stop before comparison.',flush=True)
        return False
    if coverage<.75: print('Coverage below 75%. Stop.'); return False
    record={'signature':signature,'clip_ids':ids.tolist(),'names':names.tolist(),'coverage':coverage,'median_duration_seconds':float(np.median(durations)),'frames_per_clip':N,'decode_audit':audit}
    tmp=CACHE/'complete.tmp'; tmp.write_text(json.dumps(record,indent=2),encoding='utf-8'); os.replace(tmp,CACHE/'complete.json')
    return True


def dense_sequences(ids,paths):
    digest,names,_=schema()
    marker=json.loads((CACHE/'complete.json').read_text(encoding='utf-8'))
    sig=marker['signature']
    if marker['clip_ids']!=ids.tolist() or marker['names']!=names.tolist() or not sig.startswith(digest+':') or not sig.endswith(':'+PROTOCOL):
        raise ValueError('Dense cache identity mismatch')
    if marker['coverage']<.75: raise ValueError('Inadequate coverage')
    x=np.stack([read_record(*source_key(i,p,sig),names)[0] for i,p in zip(ids,paths)])
    assert x.shape==(len(ids),N,52)
    return x,marker


def evaluate(data,y,g,f):
    from threadpoolctl import threadpool_limits
    from sklearn.model_selection import StratifiedGroupKFold
    from sklearn.metrics import average_precision_score
    kinds={'control':'control','sparse_behavior':'blendshapes','sparse_fusion':'control_plus_blendshapes',
           'dense_behavior':'blendshapes','dense_fusion':'control_plus_blendshapes'}
    results={n:[] for n in kinds}; preds={n:np.full(len(y),np.nan) for n in kinds}
    with threadpool_limits(limits=4):
        for k in range(3):
            t=np.flatnonzero(f!=k); h=np.flatnonzero(f==k)
            assert not set(g[t])&set(g[h]) and len(set(y[h]))==2
            inner=list(StratifiedGroupKFold(n_splits=3,shuffle=True,random_state=100+k).split(data['control'][t],y[t],g[t]))
            for name,kind in kinds.items():
                a=data[name]; pin=np.full(len(t),np.nan)
                for it,ih in inner:
                    assert not set(g[t[it]])&set(g[t[ih]]) and len(set(y[t[it]]))==2
                    m=full.build(kind); m.fit(a[t[it]],1-y[t[it]]); pin[ih]=full.risk_scores(m,a[t[ih]])
                if not np.isfinite(pin).all(): raise ValueError('Incomplete inner predictions')
                th=full.threshold(y[t],pin)
                m=full.build(kind); m.fit(a[t],1-y[t]); p=full.risk_scores(m,a[h]); preds[name][h]=p
                r=full.metrics(y[h],p,th); r['fold']=k; results[name].append(r)
                if name in EXPECTED and abs(average_precision_score(y[h],p)-EXPECTED[name][k])>1e-6:
                    raise ValueError(f'Sparse control failed reproduction: {name}, fold {k}')
                print(name,json.dumps(r),flush=True)
    assert all(np.isfinite(p).all() for p in preds.values())
    return results,preds


def summarize(results):
    keys=('AP','ROC_AUC','BA','macro_F1','recall','precision','budget20_recall','budget20_precision')
    summary={n:{'mean_'+k:float(np.mean([r[k] for r in rs])) for k in keys} for n,rs in results.items()}
    best_sparse=max(summary[n]['mean_AP'] for n in ('sparse_behavior','sparse_fusion'))
    for n,ref in [('dense_behavior','sparse_behavior'),('dense_fusion','sparse_fusion')]:
        a=summary[n]; b=summary[ref]; d=np.array([r['AP'] for r in results[n]])-np.array([r['AP'] for r in results[ref]])
        a.update(matched_sparse=ref,AP_gain=float(d.mean()),fold_wins=int((d>0).sum()),worst_fold_AP_delta=float(d.min()),budget20_recall_gain=a['mean_budget20_recall']-b['mean_budget20_recall'],BA_gain=a['mean_BA']-b['mean_BA'],gain_vs_best_sparse=a['mean_AP']-best_sparse)
        a['advance']=bool(a['AP_gain']>=.03 and a['budget20_recall_gain']>=.05 and a['BA_gain']>=-.02 and a['fold_wins']>=2 and a['worst_fold_AP_delta']>=-.02 and a['gain_vs_best_sparse']>0)
    return summary


def compare(rows,ids,y,g,f,sel,paths):
    from experiments.video_encoder_pilot import control_features
    import torch
    torch.set_num_threads(4)
    old, _=sparse.sequences(rows); new,marker=dense_sequences(ids[sel],paths)
    # Identical feature summarizer: mean, std and mean absolute adjacent difference.
    # Different intervals change the interpretation of the last statistic; no blink-rate claim.
    a=control_features(ids)[sel]; b=sparse.summarize(old); c=sparse.summarize(new)
    assert a.shape==(988,408) and b.shape==c.shape==(988,156)
    data={'control':a,'sparse_behavior':b,'sparse_fusion':np.c_[a,b],'dense_behavior':c,'dense_fusion':np.c_[a,c]}
    results,preds=evaluate(data,y[sel],g[sel],f[sel]); summary=summarize(results)
    out=Path('experiments/results')/('dense_behavioral_pilot_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f'))
    out.mkdir(parents=True)
    report={'scope':'988 enriched training-only development clips; not independent confirmation','sampling':PROTOCOL,'frames_per_clip':N,'coverage':marker['coverage'],'median_duration_seconds':marker['median_duration_seconds'],'signature':marker['signature'],'threshold_protocol':'inner subject-grouped OOF macro-F1; no outer threshold fitting','gate':'matched sparse AP gain >=3pp, budget20 recall gain >=5pp, BA gain >=-2pp, wins >=2/3, worst AP delta >=-2pp, beats best sparse mean AP','results':results,'summary':summary,'validation_accessed':False,'test_accessed':False}
    (out/'evaluation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    np.savez_compressed(out/'predictions.npz',clip_ids=ids[sel],labels_risk=y[sel],subjects=g[sel],fold=f[sel],**preds)
    print(json.dumps(summary,indent=2)); print('Saved:',out,'\nNo validation/test accessed. No data uploaded. No app changes.',flush=True)


def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',required=True,choices=['extract','compare']); p.add_argument('--max-minutes',type=float,default=15); a=p.parse_args()
    if not math.isfinite(a.max_minutes) or a.max_minutes<=0: p.error('Positive finite cap required')
    rows,ids,y,g,f,sel,paths=population()
    if a.mode=='extract':
        if not extract(ids[sel],paths,a.max_minutes): raise SystemExit(2)
    else: compare(rows,ids,y,g,f,sel,paths)

if __name__=='__main__': main()
