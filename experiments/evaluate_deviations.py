"""Reproducible synthetic event-level evaluation, not real student validation."""
import csv
import random
from datetime import datetime, timezone
from pathlib import Path
from src.anomaly.robust_baseline import analyze_deviations
from src.anomaly.student_baseline import score_against_student_baseline


def main():
    rng = random.Random(42)
    names = ['f1','f2','f3']
    trials = 300
    scenarios = ['stable','isolated_spike','sustained_shift','contaminated_history_shift','contaminated_history_stable']
    result=[]
    for scenario in scenarios:
        flags={'legacy':0,'robust_single':0,'robust_persistent':0}
        expected=scenario in ['sustained_shift','contaminated_history_shift']
        for _ in range(trials):
            history=[{f:rng.gauss(0,1) for f in names} for _ in range(30)]
            current=[{f:rng.gauss(0,1) for f in names} for _ in range(8)]
            if scenario.startswith('contaminated'):
                for j in range(4): history[j]['f1']+=10
            if scenario=='isolated_spike': current[3]['f1']+=6
            if expected:
                for j in range(3,8): current[j]['f1']+=6
            flags['legacy']+=any(score_against_student_baseline(r,history,min_observations=10)['anomaly_flag'] for r in current)
            for key,k in [('robust_single',1),('robust_persistent',3)]:
                flags[key]+=analyze_deviations(history,current,features=names,consecutive=k)['review_suggested']
        for method,n in flags.items():
            result.append({'scenario':scenario,'expected_sustained_shift':expected,'method':method,
                           'trials':trials,'review_events':n,'review_rate':n/trials})
    out=Path('experiments/results')/('synthetic_deviations_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.csv')
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(result[0]));w.writeheader();w.writerows(result)
    for r in result: print(f"{r['scenario']:30} {r['method']:19} {r['review_events']:3}/{trials} {r['review_rate']:.2%}")
    print('Saved:',out)
    print('Synthetic only. Legacy threshold 2.5 SD; robust threshold 3.5 scaled MAD. Not matched false-alarm operating points.')
if __name__=='__main__': main()
