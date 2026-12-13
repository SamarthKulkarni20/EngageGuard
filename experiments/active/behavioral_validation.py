"""Evaluate the locked Phase 20 candidate on the previously inspected validation split.
No training, threshold fitting, test access, uploads, or application changes.
Use geometry environment for extract; main environment for compare.
"""
import argparse
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
from experiments.active import behavioral_temporal_pilot as pilot
from experiments.active import behavioral_full_training as full

ROOT = pilot.ROOT
CACHE = ROOT / 'cache' / 'blendshapes_validation_v1'
RUN = Path('experiments/results/behavioral_full_train_20261209_101752_938741')
BASE = Path('experiments/results/fusion_nested_20261209_042035_105670')


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024*1024), b''):
            h.update(b)
    return h.hexdigest()


def population():
    from experiments.geometry_experiments import rows_for
    train = rows_for(ROOT/'processed'/'daisee', 'train')
    val = rows_for(ROOT/'processed'/'daisee', 'validation')
    ids = np.array([r['id'] for r in val]); y = np.array([1-r['label'] for r in val]); g = np.array([r['subject'] for r in val])
    if len(train)!=5358 or sum(1-r['label'] for r in train)!=247 or len(val)!=1429 or y.sum()!=166 or len(set(g))!=19:
        raise ValueError('Unexpected population')
    if set(ids)&{r['id'] for r in train} or set(g)&{r['subject'] for r in train}:
        raise ValueError('Train/validation overlap')
    return val, ids, y, g


def gate(candidate, baseline):
    changes = {'AP_gain':candidate['AP']-baseline['AP'],
               'budget20_recall_gain':candidate['budget20_recall']-baseline['budget20_recall'],
               'BA_gain':candidate['BA']-baseline['BA']}
    changes['validation_progress_gate'] = bool(changes['AP_gain']>=.03 and changes['budget20_recall_gain']>=.05 and changes['BA_gain']>=-.02)
    return changes


def compare(val, ids, y, g, run):
    import joblib, torch
    from threadpoolctl import threadpool_limits
    from experiments.geometry_experiments import load_geometry
    from experiments.dino_experiments import load_dino
    from experiments.feature_review_experiments_fixed import features
    torch.set_num_threads(4)
    report = json.loads((run/'evaluation.json').read_text(encoding='utf-8'))
    old = json.loads((BASE/'selection.json').read_text(encoding='utf-8'))
    marker = json.loads((CACHE/'complete.json').read_text(encoding='utf-8'))
    train_marker = json.loads((full.FULL_CACHE/'complete.json').read_text(encoding='utf-8'))
    if report['selected']!='control_plus_blendshapes' or not report['summary'][report['selected']]['advance'] or report['validation_accessed'] or report['test_accessed']:
        raise ValueError('Incorrect Phase 20 selection record')
    if old['selected']!='lr_C0.01' or old['validation_accessed'] or old['test_accessed']:
        raise ValueError('Unexpected baseline selection record')
    if marker['signature']!=report['cache_signature'] or marker['signature']!=train_marker['signature'] or marker['names']!=train_marker['names']:
        raise ValueError('Blendshape training/validation provenance mismatch')
    with np.load(run/'training_oof_predictions.npz',allow_pickle=False) as oof:
        if len(oof['clip_ids'])!=5358 or set(oof['clip_ids'])!=set(train_marker['clip_ids']) or set(oof['clip_ids'])&set(ids) or set(oof['subjects'])&set(g):
            raise ValueError('OOF/validation provenance mismatch')
    paths = {'candidate':run/'candidate.joblib','baseline':BASE/'selected_model.joblib'}
    hashes = {k:sha(p) for k,p in paths.items()}
    thresholds = {'candidate':float(report['candidate_engaged_threshold']), 'baseline':float(old['selected_oof_threshold'])}
    if not all(np.isfinite(t) and 0<=t<=np.nextafter(1.,np.inf) for t in thresholds.values()):
        raise ValueError('Invalid saved threshold')
    with threadpool_limits(limits=4):
        d = features(load_dino(val,ROOT/'cache'/'dinov2_small_v1'/'validation','validation'))['mean']
        geo, cov = load_geometry(val,ROOT/'cache'/'geometry_v1'/'validation','validation')
        seq,_ = pilot.sequences(val); z = pilot.summarize(seq)
        X = np.c_[d,geo]; V = np.c_[X,z]
        if X.shape!=(1429,408) or V.shape!=(1429,564) or not np.isfinite(d).all() or np.isinf(V).any():
            raise ValueError('Feature schema mismatch')
        models = {k:joblib.load(p) for k,p in paths.items()} # own trusted local checkpoints only
        preds = {k:full.risk_scores(models[k],a) for k,a in [('baseline',X),('candidate',V)]}
        results = {k:full.metrics(y,p,thresholds[k]) for k,p in preds.items()}
    if any(sha(paths[k])!=h for k,h in hashes.items()): raise ValueError('Checkpoint changed during evaluation')
    quotas={'BA':.70,'macro_F1':.70,'recall':.65,'precision':.40,'ROC_AUC':.80,'budget20_recall':.60}
    quota={k:bool(results['candidate'][k]>=v) for k,v in quotas.items()}
    payload={'scope':'previously inspected official validation; exploratory, no independent confirmation',
             'candidate_run':str(run),'baseline_run':str(BASE),'checkpoint_sha256':hashes,
             'thresholds_engaged':thresholds,'fit_or_threshold_tuning':False,'test_accessed':False,
             'subjects':len(set(g)),'blendshape_coverage':marker['coverage'],
             'metrics':results,'changes':gate(results['candidate'],results['baseline']),
             'quota_targets':quotas,'quota_pass':quota,'quota_count':sum(quota.values())}
    out=Path('experiments/results')/('behavioral_validation_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f'))
    out.mkdir(parents=True,exist_ok=False)
    (out/'evaluation.json').write_text(json.dumps(payload,indent=2),encoding='utf-8')
    np.savez_compressed(out/'validation_predictions.npz',clip_ids=ids,labels_risk=y,subjects=g,**preds)
    print(json.dumps(payload,indent=2)); print('Saved:',out,'\nNo test access, no fitting, no threshold changes, no uploads, no app changes.',flush=True)


def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['extract','compare'],required=True); p.add_argument('--max-minutes',type=float,default=5); p.add_argument('--run',type=Path,default=RUN); a=p.parse_args()
    if a.max_minutes<=0: p.error('Positive extraction cap required')
    val,ids,y,g=population(); pilot.CACHE=CACHE
    if a.mode=='extract':
        if not pilot.extract(val,a.max_minutes): raise SystemExit(2)
    else: compare(val,ids,y,g,a.run)

if __name__=='__main__': main()
