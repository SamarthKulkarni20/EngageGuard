"""Phase 30: descriptive audit of existing validation predictions only.
No model training, threshold selection, inference, raw data or test access.
"""
import argparse
import json
import hashlib
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

RUN = Path('experiments/results/dense_behavioral_validation_20261209_132436_682941')
NAMES = ('baseline', 'sparse_fusion', 'dense_behavior')
TARGETS = dict(BA=.70, macro_F1=.70, recall=.65, precision=.40, ROC_AUC=.80, budget20_recall=.60)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def divide(a, b):
    return np.divide(a, b, out=np.zeros_like(a, dtype=float), where=np.asarray(b)!=0)


def operating_points(y, p):
    # Only attainable score cuts: tied scores enter together. Include no flags.
    order = np.argsort(-p, kind='stable')
    s = p[order]; yy = y[order]
    ends = np.r_[np.flatnonzero(s[:-1] != s[1:]), len(s)-1]
    tp = np.r_[0, np.cumsum(yy)[ends]]
    nflag = np.r_[0, ends+1]
    fp = nflag-tp; fn = y.sum()-tp; tn = len(y)-y.sum()-fp
    recall = tp/y.sum(); precision = divide(tp, nflag)
    ba = (recall+tn/(len(y)-y.sum()))/2
    f1 = (divide(2*tp, 2*tp+fp+fn)+divide(2*tn, 2*tn+fp+fn))/2
    return dict(BA=ba, macro_F1=f1, recall=recall, precision=precision)


def audit(y, g, scores, thresholds):
    y=np.asarray(y); g=np.asarray(g); n=len(y); pos=y==1; budget=int(.2*n)
    require(y.ndim==1 and g.shape==y.shape and set(y)=={0,1}, 'Invalid labels/groups')
    reports={}; top={}; locked={}; auc=roc_auc_score
    for name,p in scores.items():
        p=np.asarray(p); require(p.shape==y.shape and np.isfinite(p).all() and ((p>=0)&(p<=1)).all(), 'Invalid scores: '+name)
        order=np.argsort(-p,kind='stable'); m=np.zeros(n,dtype=bool); m[order[:budget]]=True; top[name]=m
        q=(1-p)<thresholds[name]; locked[name]=q
        t=operating_points(y,p); joint=(t['BA']>=.70)&(t['macro_F1']>=.70)&(t['recall']>=.65)&(t['precision']>=.40)
        at_precision=t['recall'][t['precision']>=.40]; at_recall=t['precision'][t['recall']>=.65]
        groups=[]; weights=[]; values=[]; positives=[]
        for subject in np.unique(g):
            a=g==subject; k=int(pos[a].sum()); total=int(a.sum())
            positives.append(k)
            if 0<k<total:
                values.append(float(auc(y[a],p[a]))); weights.append(k*(total-k))
            groups.append(dict(n=total, risk=k, missed=int((pos&a&~q).sum()), top_budget_captured=int((pos&a&m).sum())))
        # No subject IDs leave the audit output. Sort by error count, then population.
        groups.sort(key=lambda r:(-r['missed'],-r['risk'],-r['n']))
        missed=int((pos&~q).sum())
        reports[name]=dict(AP=float(average_precision_score(y,p)), ROC_AUC=float(auc(y,p)), budget20_recall=float(pos[m].sum()/pos.sum()), locked_confusion=dict(tp=int((pos&q).sum()),fp=int((~pos&q).sum()),fn=missed,tn=int((~pos&~q).sum())), descriptive_threshold_feasibility=dict(any_joint_four_classification_targets=bool(joint.any()), any_all_six_targets=bool(joint.any() and auc(y,p)>=.80 and pos[m].sum()/pos.sum()>=.60), maximum_BA=float(t['BA'].max()),maximum_macro_F1=float(t['macro_F1'].max()),max_recall_at_precision_40=float(at_precision.max()) if len(at_precision) else None,max_precision_at_recall_65=float(at_recall.max()) if len(at_recall) else None), within_subject_auc=dict(mixed_label_subjects=len(values),macro=float(np.mean(values)) if values else None,pair_weighted=float(np.average(values,weights=weights)) if values else None), missed_risk_in_top3_error_subjects=int(sum(r['missed'] for r in groups[:3])), fraction_of_misses_in_top3=float(sum(r['missed'] for r in groups[:3])/missed) if missed else None, anonymized_subject_counts=groups)
    def overlap(masks):
        a=np.stack(list(masks.values())); count=a.sum(axis=0)
        return dict(review_union_count=int((count>0).sum()), risk_captured_by_any=int((pos&(count>0)).sum()),risk_missed_by_all=int((pos&(count==0)).sum()),risk_captured_by_all=int((pos&(count==len(masks))).sum()),risk_captured_by_exactly_k_models={str(k):int((pos&(count==k)).sum()) for k in range(len(masks)+1)})
    return dict(n=n,risk=int(pos.sum()),subjects=len(set(g)),budget=budget,models=reports,locked_overlap=overlap(locked),budget20_overlap=overlap(top), notes=['Threshold feasibility uses validation labels retrospectively; optimistic diagnostic only, not a threshold selection protocol. No threshold values are saved.', 'The union of different models may exceed the 20% review budget; it is not a deployable fusion result or a ceiling on future models.', 'Within-subject AUC is computed only for mixed-label subjects; not a prediction model or evidence of causality.'])


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--run',type=Path,default=RUN); args=ap.parse_args()
    source=args.run/'validation_predictions.npz'; report=args.run/'evaluation.json'
    before=hashlib.sha256(source.read_bytes()).hexdigest(); ref=json.loads(report.read_text(encoding='utf-8'))
    require(ref['fit_or_threshold_tuning'] is False and ref['test_accessed'] is False,'Unexpected input protocol')
    with np.load(source,allow_pickle=False) as f:
        ids=f['clip_ids']; y=f['labels_risk']; g=f['subjects']; scores={k:f[k] for k in NAMES}
    require(len(ids)==len(y)==1429 and len(set(ids))==1429 and int(y.sum())==166 and len(set(g))==19,'Unexpected validation population')
    r=audit(y,g,scores,ref['thresholds_engaged'])
    for k,v in r['models'].items():
        old=ref['metrics'][k]
        for metric in ('AP','ROC_AUC','budget20_recall'):
            require(np.isclose(v[metric],old[metric],rtol=0,atol=1e-10),f'Prior metric mismatch {k}/{metric}')
        require(v['locked_confusion']==old['confusion'],f'Prior confusion mismatch {k}')
    require(before==hashlib.sha256(source.read_bytes()).hexdigest(),'Predictions changed')
    r.update(scope='Previously inspected official validation; descriptive diagnosis only',prediction_sha256=before,source_run=str(args.run),test_accessed=False,trained=False,threshold_selected=False)
    out=Path('experiments/results')/('bottleneck_audit_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True,exist_ok=False)
    (out/'audit.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
    # Full anonymous per-subject counts retained locally; concise console summary.
    brief={**r,'models':{k:{j:x for j,x in v.items() if j!='anonymized_subject_counts'} for k,v in r['models'].items()}}
    print(json.dumps(brief,indent=2)); print('Saved:',out/'audit.json'); print('No fitting, threshold selection, model loading, test access or uploads.')

if __name__=='__main__': main()
