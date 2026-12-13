"""EngageGuard: fixed, train-only structured HELP supervision experiment.
No new feature extraction, original video decoding, validation/test or network access.
Run from EngageGuard with the existing .venv. Labels are annotation proxies, not mental-state ground truth.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.nn import functional as F
from sklearn.compose import ColumnTransformer
from sklearn.decomposition import PCA
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.metrics import accuracy_score, f1_score, cohen_kappa_score
from threadpoolctl import threadpool_limits

ROOT=Path(r'D:\EngageGuardData')
LABELS=ROOT/'supporting'/'help'/'train_labels_daisee_dataset.csv'
EXPECTED_SHA='f8378c3e19a77fbc9e57d987b55d1fb98cb95bd9c41de73d8e7fee26ae0884f7'
OLD=Path('experiments/results/dense_behavioral_full_20261209_130603_175567')
MODES=('original_only','direct_multitask','structured_multitask')
SEED=42
EPOCHS=12
BATCH=128


def align(path, manifest, ids, y):
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    if digest!=EXPECTED_SHA: raise ValueError('HELP checksum differs from audited file')
    h=pd.read_csv(path,dtype={'ClipID':str}); h.columns=h.columns.str.strip()
    m=manifest.copy()
    for a,c in [(h,'ClipID'),(m,'clip_id')]:
        if a[c].isna().any(): raise ValueError('Missing ID')
        a[c]=a[c].str.strip()
        if not a[c].is_unique: raise ValueError('Duplicate ID')
    if len(h)!=5358 or len(m)!=5358 or set(h.ClipID)!=set(ids) or set(m.clip_id)!=set(ids):
        raise ValueError('Exact clip-ID alignment failed; no fuzzy or positional matching')
    h=h.set_index('ClipID').loc[ids]; m=m.set_index('clip_id').loc[ids]
    fields=['Behavioral State','Emotional State','New Engagement State','Original Engagement State']
    arr=[]
    for col,allowed in zip(fields,[[0,1],range(4),[0,1],range(4)]):
        v=pd.to_numeric(h[col],errors='raise').to_numpy()
        if not np.isin(v,list(allowed)).all(): raise ValueError('Invalid label: '+col)
        arr.append(v.astype(np.int64))
    b,e,help_eng,o=arr
    if not np.array_equal(o,m.engagement.to_numpy()) or not np.array_equal(o<2,y):
        raise ValueError('Original labels do not match clip by clip')
    rule=((b==1)&(e!=0)).astype(int)
    if not np.array_equal(rule,help_eng):
        raise ValueError(f'Published HELP rule mismatch in {int((rule!=help_eng).sum())} records; stop before fitting')
    hr=1-help_eng
    audit={'sha256':digest,'n':len(o),'original_risk':int(y.sum()),'HELP_risk':int(hr.sum()),
           'rule_mismatches':0,'original_label_mismatches':0,
           'original_ordinal_by_HELP_engaged_0_1':[[int(((o==k)&(help_eng==v)).sum()) for v in range(2)] for k in range(4)],
           'behavior_by_emotion':np.bincount(4*b+e,minlength=8).reshape(2,4).tolist(),
           'binary_disagreement_count':int((hr!=y).sum()),'binary_disagreement_fraction':float((hr!=y).mean()),
           'binary_kappa':float(cohen_kappa_score(y,hr))}
    return o,b,e,hr,audit


def prep():
    def standard(): return make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler())
    return ColumnTransformer([
        ('spatial',make_pipeline(StandardScaler(),PCA(n_components=64,random_state=SEED,svd_solver='randomized')),slice(0,384)),
        ('geometry',standard(),slice(384,408)),('dense',standard(),slice(408,564))])


class Model(nn.Module):
    def __init__(self,d):
        super().__init__()
        self.encoder=nn.Sequential(nn.Linear(d,64),nn.LayerNorm(64),nn.GELU(),nn.Dropout(.25),nn.Linear(64,32),nn.GELU(),nn.Dropout(.2))
        self.ordinal=nn.Linear(32,4)
        self.direct=nn.Linear(32,1)
        self.joint=nn.Linear(32,8)
    def forward(self,x):
        h=self.encoder(x)
        return self.ordinal(h),self.direct(h).squeeze(1),self.joint(h)


def grouped_logit(z, split):
    return torch.logsumexp(z[:,:split],dim=1)-torch.logsumexp(z[:,split:],dim=1)


def objective(out,labels,mode,pos_weight):
    o,b,e,hr=labels.T
    original,direct,joint=out
    # Ordered cumulative probabilities from a single normalized four-state distribution.
    # Middle boundary is original binary risk; other boundaries preserve ordinal information.
    middle=F.binary_cross_entropy_with_logits(grouped_logit(original,2),(o<2).float(),pos_weight=pos_weight)
    edges=.5*(F.binary_cross_entropy_with_logits(grouped_logit(original,1),(o<1).float())+
              F.binary_cross_entropy_with_logits(grouped_logit(original,3),(o<3).float()))
    loss=middle+.5*edges
    if mode=='direct_multitask':
        loss=loss+.5*F.binary_cross_entropy_with_logits(direct,hr.float())
    elif mode=='structured_multitask':
        # Joint index = 4*behavior + emotion. Risk states are indices 0..4;
        # engaged states 5..7, as specified by HELP Table 2.
        loss=loss+.5*F.binary_cross_entropy_with_logits(grouped_logit(joint,5),hr.float())+.5*F.cross_entropy(joint,4*b+e)
    return loss


def train(x, labels, mode, seed=SEED, epochs=EPOCHS):
    torch.manual_seed(seed)
    model=Model(x.shape[1]); opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.01)
    a=torch.as_tensor(x,dtype=torch.float32); l=torch.as_tensor(labels,dtype=torch.long)
    risk=(l[:,0]<2).sum().item()
    if not 0<risk<len(l): raise ValueError('Single-class training fold')
    w=torch.tensor(((len(l)-risk)/risk)**.5,dtype=torch.float32)
    rng=torch.Generator().manual_seed(seed)
    model.train()
    for _ in range(epochs):
        for ix in torch.randperm(len(a),generator=rng).split(BATCH):
            opt.zero_grad(set_to_none=True)
            loss=objective(model(a[ix]),l[ix],mode,w)
            if not torch.isfinite(loss): raise ValueError('Nonfinite loss')
            loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),5.)
            opt.step()
    return model.eval()


@torch.no_grad()
def predict(model,x,mode):
    o,d,j=model(torch.as_tensor(x,dtype=torch.float32)); op=o.softmax(dim=1).numpy()
    jp=j.softmax(dim=1).numpy()
    p={'original':op[:,:2].sum(1).astype(float),'ordinal':op}
    if mode=='direct_multitask': p['help']=d.sigmoid().numpy().astype(float)
    if mode=='structured_multitask':
        p['help']=jp[:,:5].sum(1).astype(float); p['joint']=jp
    for v in p.values():
        if not np.isfinite(v).all(): raise ValueError('Nonfinite score')
    p['original']=np.clip(p['original'],0,1)
    if 'help' in p: p['help']=np.clip(p['help'],0,1)
    return p


def transformed(x,t,h):
    pre=prep(); a=pre.fit_transform(x[t]).astype(np.float32); b=pre.transform(x[h]).astype(np.float32)
    if not np.isfinite(a).all() or not np.isfinite(b).all(): raise ValueError('Nonfinite preprocessed data')
    return pre,a,b


def compare(x,l,y,g,f,full,previous):
    hr=l[:,3]; results={n:[] for n in ('dense_reference',)+MODES}; predictions={n:np.full(len(y),np.nan) for n in results}
    hp={n:np.full(len(y),np.nan) for n in MODES[1:]}; joints=np.full((len(y),8),np.nan); ordinals={n:np.full((len(y),4),np.nan) for n in MODES}
    for k in range(3):
        t=np.flatnonzero(f!=k); h=np.flatnonzero(f==k)
        assert not set(g[t])&set(g[h])
        p=previous['scores'][h]; r=full.metrics(y[h],p,previous['thresholds'][k]); r['fold']=k
        results['dense_reference'].append({'original':r}); predictions['dense_reference'][h]=p
        inner=list(StratifiedGroupKFold(n_splits=3,shuffle=True,random_state=100+k).split(x[t],y[t],g[t]))
        ip={n:np.full(len(t),np.nan) for n in MODES}; ihp={n:np.full(len(t),np.nan) for n in MODES[1:]}
        for it,iv in inner:
            a,b=t[it],t[iv]; assert not set(g[a])&set(g[b])
            _,xa,xb=transformed(x,a,b)
            for mode in MODES:
                model=train(xa,l[a],mode); p=predict(model,xb,mode)
                ip[mode][iv]=p['original']
                if mode in ihp: ihp[mode][iv]=p['help']
        _,xa,xb=transformed(x,t,h)
        for mode in MODES:
            model=train(xa,l[t],mode); p=predict(model,xb,mode)
            r=full.metrics(y[h],p['original'],full.threshold(y[t],ip[mode])); r['fold']=k
            record={'original':r,'ordinal_QWK':float(cohen_kappa_score(l[h,0],p['ordinal'].argmax(1),weights='quadratic',labels=[0,1,2,3]))}
            predictions[mode][h]=p['original']; ordinals[mode][h]=p['ordinal']
            if mode in hp:
                rh=full.metrics(hr[h],p['help'],full.threshold(hr[t],ihp[mode])); rh['fold']=k
                record['HELP']=rh; hp[mode][h]=p['help']
            if mode=='structured_multitask':
                j=p['joint']; joints[h]=j
                record['behavior_macro_F1']=float(f1_score(l[h,1],(j[:,4:].sum(1)>=.5).astype(int),average='macro',zero_division=0))
                record['emotion_macro_F1']=float(f1_score(l[h,2],j.reshape(-1,2,4).sum(1).argmax(1),labels=[0,1,2,3],average='macro',zero_division=0))
            results[mode].append(record); print('Fold',k,mode,json.dumps(record),flush=True)
    for v in list(predictions.values())+list(hp.values())+list(ordinals.values())+[joints]: assert np.isfinite(v).all()
    return results,predictions,hp,ordinals,joints


def summarize(results):
    keys=['AP','ROC_AUC','BA','macro_F1','recall','precision','budget20_recall']
    means={n:{target:{m:float(np.mean([r[target][m] for r in rs])) for m in keys} for target in ('original','HELP') if target in rs[0]} for n,rs in results.items()}
    s=means['structured_multitask']['original']; base=means['dense_reference']['original']; direct=means['direct_multitask']['original']; matched=means['original_only']['original']
    delta=np.array([r['original']['AP'] for r in results['structured_multitask']])-np.array([r['original']['AP'] for r in results['dense_reference']])
    gate={'AP_gain_vs_dense_ge_3pp':s['AP']-base['AP']>=.03,'AP_gain_vs_original_only_ge_3pp':s['AP']-matched['AP']>=.03,
          'AP_gain_vs_direct_ge_1pp':s['AP']-direct['AP']>=.01,'budget_recall_gain_vs_dense_ge_5pp':s['budget20_recall']-base['budget20_recall']>=.05,
          'BA_decline_vs_dense_le_2pp':s['BA']-base['BA']>=-.02,'fold_wins_vs_dense_ge_2':int((delta>0).sum())>=2,'worst_AP_delta_vs_dense_ge_minus_2pp':float(delta.min())>=-.02}
    targets={'BA':.7,'macro_F1':.7,'recall':.65,'precision':.4,'ROC_AUC':.8,'budget20_recall':.6}
    return {'means':means,'original_gates':gate,'advance':all(gate.values()),'original_quota_development':{m:bool(s[m]>=v) for m,v in targets.items()},'HELP_AP_gain_vs_direct':means['structured_multitask']['HELP']['AP']-means['direct_multitask']['HELP']['AP'],'HELP_not_substitute_for_original':True}


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--audit-only',action='store_true'); args=ap.parse_args()
    from experiments.active import dense_behavioral_full as df, dense_behavioral_pilot as dense, behavioral_temporal_pilot as sparse, behavioral_full_training as full
    from experiments.video_encoder_pilot import control_features
    torch.set_num_threads(4)
    _,ids,y,g,f,_,paths=df.population()
    m=pd.read_csv(ROOT/'processed'/'daisee'/'train'/'manifest.csv',dtype={'clip_id':str})
    o,b,e,hr,audit=align(LABELS,m,ids,y); print('ALIGNMENT AUDIT:',json.dumps(audit,indent=2),flush=True)
    if args.audit_only: return
    l=np.c_[o,b,e,hr]
    out=Path('experiments/results')/('help_structured_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True,exist_ok=False)
    (out/'label_audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')
    dense.CACHE=df.CACHE; seq,marker=dense.dense_sequences(ids,paths); z=sparse.summarize(seq); del seq
    a=control_features(ids); x=np.c_[a,z].astype(np.float32); assert x.shape==(5358,564)
    old=json.loads((OLD/'evaluation.json').read_text(encoding='utf-8'))
    with np.load(OLD/'training_oof_predictions.npz',allow_pickle=False) as d:
        for key,expected in [('clip_ids',ids),('labels_risk',y),('subjects',g),('fold',f)]:
            if not np.array_equal(d[key],expected): raise ValueError('Saved reference alignment failed: '+key)
        previous={'scores':d['dense_behavior'].copy(),'thresholds':[r['engaged_threshold'] for r in old['results']['dense_behavior']]}
    if old['cache_signature']!=marker['signature']: raise ValueError('Dense cache provenance mismatch')
    with threadpool_limits(limits=4):
        results,p,h,ordinals,j=compare(x,l,y,g,f,full,previous); summary=summarize(results)
        report={'scope':'original training only; reused subject-disjoint development folds, exploratory','annotation_audit':audit,'feature_cache_signature':marker['signature'],'seed':SEED,'epochs':EPOCHS,'batch':BATCH,'threshold_protocol':'inner three-fold subject-grouped maximum macro-F1, separate per protocol','results':results,**summary,'validation_accessed':False,'test_accessed':False,'deployment':False}
        np.savez_compressed(out/'training_oof_predictions.npz',clip_ids=ids,subjects=g,fold=f,labels_risk=y,labels_HELP_risk=hr,labels_ordinal=o,labels_behavior=b,labels_emotion=e,**p,**{'HELP_'+n:v for n,v in h.items()},**{'ordinal_'+n:v for n,v in ordinals.items()},joint_structured=j)
        if summary['advance']:
            import joblib
            pre=prep(); xa=pre.fit_transform(x).astype(np.float32); model=train(xa,l,'structured_multitask')
            joblib.dump(pre,out/'preprocessor.joblib'); torch.save({'state_dict':model.state_dict(),'input_dim':xa.shape[1],'mode':'structured_multitask'},out/'candidate.pt')
            report['thresholds_engaged']={'original':full.threshold(y,p['structured_multitask']),'HELP':full.threshold(hr,h['structured_multitask'])}
        (out/'evaluation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2)); print('Saved:',out,'\nNo validation/test, new video inference, uploads or app changes.',flush=True)

if __name__=='__main__': main()
