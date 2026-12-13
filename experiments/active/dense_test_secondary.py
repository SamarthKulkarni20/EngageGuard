"""Secondary test evaluation after the frozen decoder gate failed.
No extraction, cache edits, fitting, threshold selection or population changes.
Original protocol and failed audit remain untouched.
"""
import hashlib
import json
from collections import Counter
from pathlib import Path
import numpy as np
from experiments.active import dense_final_test as original

OUT = original.OUT.parent / 'dense_final_test_secondary_v1'


def audit_cache(ids, paths, groups):
    dense = original.dense
    dense.CACHE = original.CACHE
    train = original.read(original.val.TRAIN_CACHE / 'complete.json')
    signature = train['signature']
    digest, names, _ = dense.schema()
    if not signature.startswith(digest + ':') or not signature.endswith(':' + dense.PROTOCOL):
        raise ValueError('Unexpected training feature signature')
    if train['names'] != names.tolist():
        raise ValueError('Training feature order mismatch')
    audit_path = original.CACHE / 'decode_audit.json'
    audit = original.read(audit_path)
    if audit['total_clips'] != len(ids) or audit['affected_clips'] != 19 or audit['missing_decode_samples'] != 19 or not np.isclose(audit['affected_fraction'], 19/1784):
        raise ValueError('Unexpected decoding audit; stop, do not broaden exception')
    issue_map = {r['clip_id']: r for r in audit['issues']}
    if len(issue_map) != 19 or not set(issue_map).issubset(set(ids)):
        raise ValueError('Unexpected issue IDs')
    seq = []
    hashes = hashlib.sha256()
    affected_groups = Counter()
    for i, path, group in zip(ids, paths, groups):
        record, meta = dense.source_key(i, path, signature)
        x, duration = dense.read_record(record, meta, names)
        with np.load(record, allow_pickle=False) as z:
            missing = z['decode_missing'].astype(int).tolist() if 'decode_missing' in z.files else []
        if len(missing) != len(set(missing)) or any(k < 0 or k >= 32 for k in missing):
            raise ValueError('Invalid decode mask')
        item = issue_map.get(i)
        if item is None:
            if missing:
                raise ValueError('Unreported missing sample')
        else:
            if len(missing) != 1 or sorted(missing) != item['missing_sample_slots'] or not np.isnan(x[missing]).all():
                raise ValueError('Exception requires exactly one recorded missing position per affected clip')
            if int(np.isfinite(x).all(1).sum()) != item['valid_single_face_samples']:
                raise ValueError('Affected clip coverage mismatch')
            affected_groups[str(group)] += 1
        seq.append(x)
        hashes.update((str(i) + ':' + original.sha(record) + '\n').encode())
    seq = np.stack(seq)
    valid = np.isfinite(seq).all(2).sum(1)
    coverage = float(valid.sum() / (len(ids)*32))
    if seq.shape != (1784,32,52) or coverage < .99:
        raise ValueError('Secondary quality requirement failed')
    info = {'original_quality_gate_passed': False, 'original_affected_clip_limit': .01,
            'original_decode_audit': audit, 'decode_audit_sha256': original.sha(audit_path),
            'cache_records_sha256': hashes.hexdigest(), 'feature_signature': signature,
            'valid_single_face_coverage': coverage, 'clips_below_24_valid_frames': int((valid<24).sum()),
            'affected_subject_count': len(affected_groups),
            'affected_clips_per_subject': sorted(affected_groups.values(), reverse=True),
            'secondary_rule': 'exact observed 19 affected clips; each has one missing sampled position; total valid single-face coverage >=99%; original samples retained, no cache changes or exclusions'}
    return seq, info


def main():
    import joblib, sklearn
    from threadpoolctl import threadpool_limits
    if sklearn.__version__ != '1.5.2':
        raise ValueError('Expected sklearn 1.5.2')
    if (original.OUT/'evaluation.json').exists():
        raise FileExistsError('Original evaluation already exists; stop')
    if (OUT/'evaluation.json').exists():
        raise FileExistsError('Secondary evaluation already completed; do not repeat')
    p = original.verify()  # verify all original fingerprints; never rewrite them
    ids,y,g,paths,_ = original.population()
    seq,quality = audit_cache(ids,paths,g)
    amendment = {'scope': 'secondary diagnostic evaluation on historically inspected official DAiSEE test after original decoding gate failed; not a protocol-compliant primary result or independent confirmation',
                 'reason': '19 clips each missing one sample; original 1% affected-clip gate failed; retain all 1784 clips with original missing-value handling',
                 'original_protocol_sha256': original.sha(original.OUT/'protocol.json'),
                 'secondary_script_sha256': original.sha(Path(__file__)),
                 'frozen_checkpoint_sha256': p['candidate_sha256'], 'thresholds_engaged': {'dense_behavior':p['engaged_threshold'],'historical_fusion':p['historical_fusion_engaged_threshold']},
                 'quality':quality, 'model_scores_or_metrics_examined_when_amending':False,
                 'no_fitting_or_threshold_selection': True}
    OUT.mkdir(parents=True,exist_ok=True)
    apath=OUT/'protocol_deviation.json'
    if apath.exists():
        if original.read(apath)!=amendment: raise ValueError('Secondary amendment changed; stop')
    else:
        original.write(apath,amendment)
    print('Original gate FAILED. Secondary protocol deviation recorded before candidate inference:',apath,flush=True)
    print('Audited cache records:',len(ids),'coverage:',quality['valid_single_face_coverage'],flush=True)
    X=original.sparse.summarize(seq)
    if X.shape!=(1784,156) or np.isinf(X).any(): raise ValueError('Invalid summaries')
    with np.load(original.OLD/'test_predictions.npz',allow_pickle=False) as z:
        ix={str(i):k for k,i in enumerate(z['clip_ids'])}
        if len(ix)!=1784 or len(z['clip_ids'])!=1784 or set(ix)!=set(ids): raise ValueError('Historical IDs mismatch')
        j=[ix[i] for i in ids]
        if not np.array_equal(1-z['labels'][j],y) or not np.array_equal(z['subjects'][j],g): raise ValueError('Historical labels or subjects mismatch')
        b=z['fusion_raw'][j]
    t=p['engaged_threshold']; bt=p['historical_fusion_engaged_threshold']
    with threadpool_limits(limits=4):
        m=joblib.load(original.CKPT)
        if m.n_features_in_!=156: raise ValueError('Checkpoint input mismatch')
        scores=original.full.risk_scores(m,X)
        a=original.metric(y,scores,t); old=original.metric(y,b,bt)
        if not np.isclose(old['AP'],.141285,atol=1e-6) or old['confusion']!={'tp':18,'fp':83,'fn':70,'tn':1613}: raise ValueError('Historical reference reproduction failed')
        ci=original.bootstrap(y,g,scores,b,t,bt,p['bootstrap_replicates'])
    original.verify()
    passed={k:bool(a[k]>=v) for k,v in original.QUOTAS.items()}
    report={'scope':amendment['scope'],'selection':p['selection'],'original_quality_gate_passed':False,'protocol_deviation_sha256':original.sha(apath),'candidate_sha256':original.sha(original.CKPT),'n':len(y),'subjects':len(set(g)),'risk':int(y.sum()),'majority_accuracy':float(1-y.mean()),'feature_coverage':quality['valid_single_face_coverage'],'clips_below_24_valid_frames':quality['clips_below_24_valid_frames'],'decode_audit':quality['original_decode_audit'],'affected_subject_count':quality['affected_subject_count'],'metrics':{'dense_behavior':a,'historical_fusion':old},'bootstrap':ci,'quota_targets':original.QUOTAS,'quota_pass':passed,'quota_count':sum(passed.values()),'fit_or_threshold_tuning':False,'no_uploads':True}
    np.savez_compressed(OUT/'test_predictions.npz',clip_ids=ids,labels_risk=y,subjects=g,dense_behavior=scores,historical_fusion=b)
    original.write(OUT/'evaluation.json',report)
    print(json.dumps(report,indent=2)); print('Saved secondary evaluation:',OUT,'Original protocol/cache unchanged; no extraction, fitting or threshold changes.')

if __name__=='__main__': main()
