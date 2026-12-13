import pytest
from src.anomaly.robust_baseline import analyze_deviations
from src.dashboard.review_queue import build_review_queue

H = [{'x': x} for x in [-2,-1,-1,0,0,0,1,1,2,2]]

def analyze(values, **kwargs):
    return analyze_deviations(H, [{'x':x} for x in values], features=['x'], **kwargs)

def test_normal():
    assert not analyze([0,1,-1])['review_suggested']

def test_persistence_and_direction():
    assert analyze([10,10,10])['steps'][-1]['status']=='sustained_deviation'
    assert not analyze([10,-10,10])['review_suggested']
    assert not analyze([10,10,None,10])['review_suggested']

def test_isolated():
    assert analyze([10,0,0])['steps'][0]['status']=='isolated_deviation'
    assert not analyze([10,0,0])['review_suggested']

def test_constant():
    a=analyze_deviations([{'x':1}]*10,[{'x':2}]*3,features=['x'])
    assert a['steps'][0]['status']=='insufficient_data'
    b=analyze_deviations([{'x':1}]*10,[{'x':2}]*3,features=['x'],scale_floors={'x':.1})
    assert b['review_suggested']

def test_partial_coverage():
    a=analyze_deviations(H,[{'x':0,'y':0}],features=['x','y'])
    assert a['steps'][0]['coverage']==.5
    assert a['steps'][0]['status']=='insufficient_data'

def test_window_and_frozen_reference():
    a=analyze_deviations([{'x':999}]*10+H,[{'x':100}]*10,features=['x'],window=10)
    assert a['baseline']['x']['center']==0
    assert a['review_suggested']

def test_invalid_settings():
    with pytest.raises(ValueError): analyze([0],threshold=float('nan'))
    with pytest.raises(ValueError): analyze([0],window=5)

def test_queue_cap_and_tie():
    a=build_review_queue([{'clip_id':c,'risk_score':s} for c,s in [('b',.9),('a',.9),('c',.2),('d',None),('e',.1)]])
    assert a['capacity']==1 and a['selected'][0]['clip_id']=='a'
    assert a['unavailable_clip_ids']==['d']
    assert a['selected_count']==1

def test_queue_empty_and_small():
    assert build_review_queue([])['capacity']==0
    assert build_review_queue([{'clip_id':'a','risk_score':.9}])['selected']==[]

def test_queue_invalid():
    with pytest.raises(ValueError): build_review_queue([{'clip_id':'a','risk_score':float('nan')}])
    with pytest.raises(ValueError): build_review_queue([{'clip_id':'a','risk_score':.5}]*2)
