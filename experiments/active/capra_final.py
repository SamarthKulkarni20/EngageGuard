"""Train-only CAPRA experiment. Full-batch AP surrogate (not SOAP), capacity swap loss.
No raw-video decoding, feature extraction, validation/test access or application changes.
Run in EngageGuard: python -m experiments.active.capra_final
"""
import argparse, hashlib, json, math, time
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.metrics import average_precision_score, roc_auc_score, f1_score, balanced_accuracy_score
from threadpoolctl import threadpool_limits

SEEDS=(42,123,2026)
NAMES=('control','sparse_fusion','dense_behavior')
MODES=('BCE','AP','CAPRA')
KINDS=('control','control_plus_blendshapes','blendshapes')
OLD=Path('experiments/results/dense_behavioral_full_20261209_130603_175567')
DEADLINE=float('inf')
PROTOCOL={'seed_list':SEEDS,'hidden':12,'dropout':.1,'AP_epochs':25,'capacity_epochs':20,'BCE_epochs':45,'full_batch_updates_per_epoch':4,'AP_margin':1.,'capacity_margin':.2,'AP_lr':.001,'capacity_lr':.0003,'BCE_anchor':.1,'L2':.001,'budget_fraction':.2,'budget_rounding':'floor, same as historical reference','threshold':'max recall at precision>=.40 on nested meta OOF, otherwise no alerts','AP_optimizer':'Adam, exact empirical squared hinge AP ratio gradient, not SOAP','initialization':'shared prevalence-logit intercept; same seed-specific weights across variants','capacity_optimizer':'AdamW, explicit L2 and zero decoupled weight decay','outer_folds':'existing fixed 3 subject-disjoint folds','inner_folds':3,'scope':'original train only; exploratory reused development folds'}

def tick():
    if time.monotonic()>DEADLINE: raise TimeoutError('30-minute experiment cap reached; no further fitting')
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dump(p,d): Path(p).write_text(json.dumps(d,indent=2,allow_nan=False),encoding='utf-8')
def top(p): return np.argsort(-p,kind='stable')[:max(1,int(.2*len(p)))]
def validate_split(t,h,y,g):
    if len(set(t)&set(h)) or set(g[t])&set(g[h]) or set(y[t])!={0,1} or set(y[h])!={0,1}: raise ValueError('Invalid grouped split or missing class')
def splits(ix,y,g,seed):
    out=[]
    for a,b in StratifiedGroupKFold(3,shuffle=True,random_state=seed).split(np.zeros(len(ix)),y[ix],g[ix]):
        t,h=ix[a],ix[b]; validate_split(t,h,y,g); out.append((t,h))
    if not np.array_equal(np.sort(np.concatenate([h for t,h in out])),np.sort(ix)): raise ValueError('Fold coverage failure')
    return out

def ecdf(ref,p):
    ref=np.sort(ref); return (np.searchsorted(ref,p,'left')+np.searchsorted(ref,p,'right'))/(2*len(ref))
def features(r): return np.c_[r,r.std(1),r.max(1)-r.min(1)].astype(np.float32)

class Ranker(nn.Module):
    def __init__(self):
        super().__init__(); self.net=nn.Sequential(nn.Linear(5,12),nn.GELU(),nn.Dropout(.1),nn.Linear(12,1))
    def forward(self,x): return self.net(x).squeeze(-1)

def ap_loss(q,y):
    # Full empirical compositional ratio surrogate motivated by Qi et al. 2021.
    # All comparisons including self, margin=1; exact gradient, no stochastic moving averages.
    s=q.sigmoid(); pos=s[y==1]; d=F.relu(1+s[None,:]-pos[:,None]).square()
    return -(d[:,y==1].sum(1)/d.sum(1).clamp_min(1e-12)).mean()

def cap_loss(q,y,p,n):
    swap=F.softplus(.2+q[n][None,:]-q[p][:,None]).mean() if len(p) and len(n) else q.sum()*0
    return swap+.1*F.binary_cross_entropy_with_logits(q,y)

def fit_rankers(x,y):
    a=torch.tensor(x,dtype=torch.float32); b=torch.tensor(y,dtype=torch.float32)
    models={m:[] for m in MODES}
    for seed in SEEDS:
        tick(); torch.manual_seed(seed); m=Ranker()
        # Shared prevalence-aware intercept prevents BCE spending its budget learning class prior.
        with torch.no_grad(): m.net[-1].bias.fill_(math.log(float(y.mean())/(1-float(y.mean()))))
        init={k:v.clone() for k,v in m.state_dict().items()}
        for mode in ('BCE','AP'):
            torch.manual_seed(seed); m=Ranker(); m.load_state_dict(init); opt=torch.optim.Adam(m.parameters(),lr=.001)
            for ep in range(45 if mode=='BCE' else 25):
                tick(); m.train()
                for _ in range(4):
                    opt.zero_grad(set_to_none=True); q=m(a)
                    loss=F.binary_cross_entropy_with_logits(q,b) if mode=='BCE' else ap_loss(q,b)
                    loss=loss+.001*sum(v.square().sum() for v in m.parameters())
                    if not torch.isfinite(loss): raise ValueError('Nonfinite ranker loss')
                    loss.backward(); opt.step()
            models[mode].append(m.eval())
        c=Ranker(); c.load_state_dict(models['AP'][-1].state_dict()); opt=torch.optim.AdamW(c.parameters(),lr=.0003,weight_decay=0)
        for ep in range(20):
            tick(); c.eval()
            with torch.no_grad():
                order=top(c(a).numpy()); mask=np.zeros(len(y),bool); mask[order]=True
                p=torch.tensor(np.flatnonzero((y==1)&~mask)); n=torch.tensor(np.flatnonzero((y==0)&mask))
            c.train()
            for _ in range(4):
                opt.zero_grad(set_to_none=True); loss=cap_loss(c(a),b,p,n)+.001*sum(v.square().sum() for v in c.parameters())
                if not torch.isfinite(loss): raise ValueError('Nonfinite capacity loss')
                loss.backward(); opt.step()
        models['CAPRA'].append(c.eval())
    return models

@torch.no_grad()
def predict(models,x):
    a=torch.tensor(x,dtype=torch.float32)
    out={m:np.mean([net(a).numpy().astype(float) for net in ms],axis=0) for m,ms in models.items()}
    if not all(np.isfinite(p).all() for p in out.values()): raise ValueError('Invalid predictions')
    return out

def base_predict(data,y,g,t,h,build):
    validate_split(t,h,y,g); rr=[]; raw=[]; fitted=[]; refs=[]
    for kind,x in zip(KINDS,data):
        tick(); m=build(kind); m.fit(x[t],1-y[t]); assert np.array_equal(m.classes_,[0,1])
        ref=m.predict_proba(x[t])[:,0]; s=m.predict_proba(x[h])[:,0]
        if not np.isfinite(ref).all() or not np.isfinite(s).all(): raise ValueError('Invalid base score')
        rr.append(ecdf(ref,s)); raw.append(s); fitted.append(m); refs.append(np.sort(ref))
    return features(np.stack(rr,axis=1)),np.stack(raw,axis=1),fitted,refs

def fit_stack(data,y,g,t,h,build,seed,inner=None):
    # Never reuse global OOF base scores to fit a stack inside an outer split.
    z=np.full((len(y),5),np.nan,np.float32)
    for a,b in (inner if inner is not None else splits(t,y,g,seed)):
        if not set(a).issubset(t) or not set(b).issubset(t): raise ValueError('Cross-fit escaped training population')
        z[b]=base_predict(data,y,g,a,b,build)[0]
    if not np.isfinite(z[t]).all(): raise ValueError('Incomplete meta features')
    models=fit_rankers(z[t],y[t]); zh,raw,base,refs=base_predict(data,y,g,t,h,build)
    return predict(models,zh),raw,models,base,refs

def curve(y,p):
    order=np.argsort(-p,kind='stable'); ys=y[order]; ps=p[order]
    ends=np.r_[np.flatnonzero(ps[1:]!=ps[:-1]),len(y)-1]; tp=np.cumsum(ys)[ends]; count=ends+1
    return ps[ends],tp/y.sum(),tp/count

def threshold(y,p):
    th,r,pr=curve(y,p); ok=np.flatnonzero((pr>=.4)&(r>0))
    if not len(ok): return None
    i=max(ok,key=lambda i:(r[i],pr[i],th[i])); return float(th[i])

def metrics(y,p,t,pred=None):
    if pred is None: pred=np.zeros(len(y),bool) if t is None else p>=t
    _,r,pr=curve(y,p); tp=int((pred&(y==1)).sum()); fp=int((pred&(y==0)).sum()); k=top(p)
    return {'AP':float(average_precision_score(y,p)),'ROC_AUC':float(roc_auc_score(y,p)),'BA':float(balanced_accuracy_score(y,pred)), 'macro_F1':float(f1_score(y,pred,average='macro',zero_division=0)), 'recall':tp/int(y.sum()),'precision':tp/max(1,tp+fp),'budget20_recall':float(y[k].sum()/y.sum()),'precision_at_recall65':float(pr[r>=.65].max()),'threshold':t,'alerts':tp+fp,'tp':tp,'fp':fp,'fn':int(y.sum())-tp,'tn':int((y==0).sum())-fp}

def load():
    from experiments.active import dense_behavioral_full as df, dense_behavioral_pilot as dense, behavioral_full_training as full, behavioral_temporal_pilot as sparse
    from experiments.video_encoder_pilot import control_features
    rows,ids,y,g,f,_,paths=df.population()
    dense.CACHE=df.CACHE; seq,marker=dense.dense_sequences(ids,paths); d=sparse.summarize(seq); del seq
    original=sparse.CACHE
    try:
        sparse.CACHE=full.FULL_CACHE; seq,_=sparse.sequences(rows); b=sparse.summarize(seq); del seq
    finally: sparse.CACHE=original
    a=control_features(ids); data=[a,np.c_[a,b],d]
    assert [x.shape for x in data]==[(5358,408),(5358,564),(5358,156)]
    old=json.loads((OLD/'evaluation.json').read_text(encoding='utf-8'))
    if marker['signature']!=old['cache_signature']: raise ValueError('Dense cache signature mismatch')
    with np.load(OLD/'training_oof_predictions.npz',allow_pickle=False) as z:
        for key,v in [('clip_ids',ids),('labels_risk',y),('subjects',g),('fold',f)]:
            if not np.array_equal(z[key],v): raise ValueError('Reference alignment mismatch '+key)
        saved={m:z[m].copy() for m in NAMES}
    return ids,y,g,f,data,full.build,saved,old

def summarize(rs):
    keys=('AP','ROC_AUC','BA','macro_F1','recall','precision','budget20_recall','precision_at_recall65')
    return {m:{k:float(np.mean([r[k] for r in v])) for k in keys} for m,v in rs.items()}

def bootstrap(y,g,f,preds,alerts,reps=500):
    # Resample subjects within each fixed held-out fold; preserve fold-level estimand.
    rng=np.random.default_rng(2026); keys=('AP','ROC_AUC','BA','macro_F1','budget20_recall')
    groups=[ [np.flatnonzero((f==k)&(g==v)) for v in np.unique(g[f==k])] for k in range(3)]
    samples=[]
    for _ in range(reps):
        tick(); diffs=[]
        for pool in groups:
            ix=np.concatenate([pool[j] for j in rng.integers(len(pool),size=len(pool))])
            if len(np.unique(y[ix]))!=2: break
            a=metrics(y[ix],preds['CAPRA'][ix],None,alerts['CAPRA'][ix]); b=metrics(y[ix],preds['dense_behavior'][ix],None,alerts['dense_behavior'][ix])
            diffs.append([a[k]-b[k] for k in keys])
        if len(diffs)==3: samples.append(np.mean(diffs,axis=0))
    if not samples: return {'valid_replicates':0}
    q=np.percentile(samples,[2.5,97.5],axis=0)
    return {'valid_replicates':len(samples),'requested':reps,'method':'paired subject bootstrap stratified by fixed fold; conditional on fitted predictions, not retraining uncertainty','CAPRA_minus_dense_95CI':{k:q[:,i].tolist() for i,k in enumerate(keys)}}

def run(out):
    import joblib
    ids,y,g,f,data,build,saved,old=load(); tick(); print('All cached inputs aligned:',len(y),'clips;',int(y.sum()),'risk; subjects',len(set(g)),flush=True)
    rs={m:[] for m in NAMES+MODES}; preds={m:np.full(len(y),np.nan) for m in rs}; alerts={m:np.zeros(len(y),bool) for m in rs}
    for k in range(3):
        t=np.flatnonzero(f!=k); h=np.flatnonzero(f==k); validate_split(t,h,y,g)
        inner=splits(t,y,g,100+k); pin={m:np.full(len(y),np.nan) for m in MODES}
        for j,(a,b) in enumerate(inner):
            tick(); print('Outer',k,'threshold inner',j,flush=True)
            p,_,_,_,_=fit_stack(data,y,g,a,b,build,1000+10*k+j)
            for m in MODES: pin[m][b]=p[m]
        th={m:threshold(y[t],pin[m][t]) for m in MODES}
        p,raw,_,_,_=fit_stack(data,y,g,t,h,build,100+k,inner=inner)
        for j,m in enumerate(NAMES):
            if not np.allclose(raw[:,j],saved[m][h],atol=1e-6,rtol=0): raise ValueError('Base reference reproduction failed: '+m)
            p[m]=saved[m][h]; th[m]=1-old['results'][m][k]['engaged_threshold']
        for m in rs:
            preds[m][h]=p[m]
            if m in NAMES: pred=(1-p[m])<old['results'][m][k]['engaged_threshold']
            else: pred=np.zeros(len(h),bool) if th[m] is None else p[m]>=th[m]
            alerts[m][h]=pred; r=metrics(y[h],p[m],th[m],pred); rs[m].append(r); print(k,m,json.dumps(r),flush=True)
        dump(out/'partial_metrics.json',rs)
    s=summarize(rs); b=s['dense_behavior']; c=s['CAPRA']; delta=np.array([r['AP']-q['AP'] for r,q in zip(rs['CAPRA'],rs['dense_behavior'])])
    gates={'AP_absolute':c['AP']>=.221945,'AP_gain':c['AP']-b['AP']>=.03,'budget_recall':c['budget20_recall']>=.60,'fold_wins':int((delta>0).sum())>=2,'worst_fold':float(delta.min())>=-.02,'BA':c['BA']-b['BA']>=-.02,'F1':c['macro_F1']-b['macro_F1']>=-.02,'precision_at_recall65_gain':c['precision_at_recall65']-b['precision_at_recall65']>=.05}
    gates={k:bool(v) for k,v in gates.items()}; advance=all(gates.values())
    quota={k:bool(c[k]>=v) for k,v in [('BA',.7),('macro_F1',.7),('recall',.65),('precision',.4),('ROC_AUC',.8),('budget20_recall',.6)]}
    np.savez_compressed(out/'training_oof_predictions.npz',clip_ids=ids,labels_risk=y,subjects=g,fold=f,**preds,**{'alerts_'+m:v for m,v in alerts.items()})
    report={'means':s,'folds':rs,'gates':gates,'advance':advance,'development_quota':quota,'threshold_infeasible_folds':{m:sum(r['threshold'] is None for r in rs[m]) for m in MODES},'capacity_vs_AP':{k:c[k]-s['AP'][k] for k in c},'capacity_vs_BCE':{k:c[k]-s['BCE'][k] for k in c},'validation_accessed':False,'test_accessed':False,'candidate_saved':False}
    dump(out/'evaluation.json',report)
    report['bootstrap']=bootstrap(y,g,f,preds,alerts); dump(out/'evaluation.json',report); print(json.dumps(report,indent=2),flush=True)
    # Final fitting only after passing every gate. Cross-fit base features on fixed outer folds.
    if advance:
        ix=np.arange(len(y)); z=np.full((len(y),5),np.nan,np.float32)
        for k in range(3): z[f==k]=base_predict(data,y,g,ix[f!=k],ix[f==k],build)[0]
        models=fit_rankers(z,y)['CAPRA']; base=[]; refs=[]
        for kind,x in zip(KINDS,data):
            tick(); m=build(kind); m.fit(x,1-y); base.append(m); refs.append(np.sort(m.predict_proba(x)[:,0]))
        joblib.dump({'base_models':base,'cdf_references':refs,'base_names':NAMES},out/'base_models.joblib')
        torch.save({'state_dicts':[m.state_dict() for m in models],'risk_threshold':threshold(y,preds['CAPRA']),'protocol':PROTOCOL},out/'capra.pt')
        report['candidate_saved']=True; report['candidate_hashes']={p:sha(out/p) for p in ('base_models.joblib','capra.pt')}; dump(out/'evaluation.json',report)
    print('Saved:',out,'Advance:',advance,'No validation/test, new extraction, uploads or app changes.',flush=True)

def main():
    global DEADLINE
    p=argparse.ArgumentParser(); p.add_argument('--max-minutes',type=float,default=30); a=p.parse_args()
    if not math.isfinite(a.max_minutes) or not 0<a.max_minutes<=30: p.error('Cap must be in (0,30] minutes')
    DEADLINE=time.monotonic()+60*a.max_minutes; torch.set_num_threads(4)
    out=Path('experiments/results')/('capra_final_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')); out.mkdir(parents=True)
    dump(out/'protocol.json',dict(PROTOCOL,script_sha256=sha(__file__),max_minutes=a.max_minutes,gate_spec={'mean_AP_min':.221945,'AP_gain_min':.03,'budget20_recall_min':.6,'AP_fold_wins_min':2,'worst_AP_delta_min':-.02,'BA_delta_min':-.02,'macro_F1_delta_min':-.02,'precision_at_recall65_gain_min':.05},bootstrap_replicates=500))
    try:
        with threadpool_limits(limits=4): run(out)
    except Exception as e:
        dump(out/'failure.json',{'error':str(e),'type':type(e).__name__}); print('Partial artifacts:',out,flush=True); raise
if __name__=='__main__': main()
