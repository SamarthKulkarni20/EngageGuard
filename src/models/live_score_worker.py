"""Reuse exact frozen score function; no fitting."""
import json
import sys
import numpy as np
from src.models.dense_runtime import configuration,load_predictor,score_sequence,CHECKPOINT_SHA,PROTOCOL
from src.dashboard.final_records import FEATURES

def main():
    data=json.load(sys.stdin); cfg=configuration(); model=load_predictor()
    if data.get('verify_only'):
        print(json.dumps({'checkpoint_sha256':CHECKPOINT_SHA}));return
    if data['names']!=cfg['names'] or data['protocol']!=PROTOCOL: raise ValueError('Worker schema mismatch')
    row=score_sequence(model,np.asarray(data['sequence'],dtype=np.float32),cfg['names'])
    row['behavior']={k:v for k,v in row['behavior'].items() if k in FEATURES}
    row.update(processing_seconds=data['processing_seconds'],worker_peak_rss_mib=data['worker_peak_rss_mib'])
    print(json.dumps(row,allow_nan=False))

if __name__=='__main__':main()
