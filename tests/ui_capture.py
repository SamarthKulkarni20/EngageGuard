"""Isolated Chrome walkthrough. Only test data is used. Run from the repository root."""
import csv
import re
import json
import os
import socket
import sys
import tempfile
import time
import subprocess
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright

STAGE = sys.argv[1]
if STAGE not in ('before','after','pass1','pass2','check'):
    raise ValueError("Expected a known capture folder")
BEFORE = STAGE == 'before'
TARGET = ROOT / ('docs/ui_redesign' if STAGE in ('before','after') else '.qa') / STAGE
TARGET.mkdir(parents=True, exist_ok=True)
SIZES = [(1366,768),(1280,720),(1920,1080),(768,1024),(390,844),(360,800),(844,390)]
# This bootstrap runs exclusively in a temporary Studio subprocess.
BOOT = """
import sys, time, os, threading, datetime
sys.path.insert(0, 'tests')
from test_monitoring import visibility_snapshot as snapshot
from src.dashboard import archive
from EngageGuard_Host import preferences, controller
from EngageGuard_Host.host_support import LOCAL_BASE
assert archive.ROOT.name.startswith('eg-qa-')
preferences.profile_status=lambda: ('saved', LOCAL_BASE)
state=archive.ROOT/'mode'
host=controller.host
original=host.status
doc=snapshot()
key=doc['room']
doc['started_at']=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(minutes=3)).isoformat()
doc['records']=[]
for i,s in enumerate([.085,.125,None,.192,.142,.097]):
    doc['records'].append(dict(participant_instance='P01-01',clip_id='example-'+str(i+1),session_id=key,
        window_start_sec=i*15,window_end_sec=i*15+10,received_samples=32,valid_samples=30 if s else 9,
        risk_score=s,threshold_alert=None if s is None else s>.1625,behavior={},camera_coverage=1,
        face_detection_coverage=.9375 if s else .28125,status='scored' if s else 'insufficient_observation',
        sampled_blink_events=2 if s else 0,head_motion_pairs=98 if s else 22,mean_head_angle_change_deg=2.4,
        no_face_samples=2 if s else 23,eye_valid_seconds=9.7 if s else 2.2,behaviour_effective_hz=10,observation_state='complete_observation' if s else 'insufficient_facial_detections'))
fixture_records = list(doc['records'])
def tick():
    while True:
        if state.exists():
            doc['updated_at']=archive.now()
            status=state.read_text()
            doc['active']=status=='live'
            doc['records']=fixture_records[:3] if (archive.ROOT/'partial').exists() else fixture_records
            archive.record_stage(key,'running' if doc['active'] else status,doc['started_at'])
            for ch in doc['guard_status']['P01-01'].values(): ch['at']=archive.now()
            archive.write(archive.ROOT/'live_meetings',key,doc)
        time.sleep(1)
threading.Thread(target=tick,daemon=True).start()
def status():
    result=original()
    if state.exists():
        mode=state.read_text()
        result.update(running=mode in ('live','connection','closing'),state=mode,room=key,
            base=LOCAL_BASE,expires=time.time()+717,codes={'P01':'','P02':'','shared':'DEMO-ONLY','instructor':'DEMO-ONLY'},
            issued=['P01','P02'],tunnel={'provider':'local','state':'ready'})
    return result
host.status=status
controller.run_diagnostics=lambda *a,**kw:dict(provider='local',guest_local='standby',executable=None,checked_network=False)
host.start=lambda *a:state.write_text('connection')
host.send=lambda *a:state.write_text('closing')
from streamlit.web.cli import main
sys.argv=['streamlit','run','app_final.py','--server.headless=true','--server.fileWatcherType=none',
          '--server.address=127.0.0.1','--server.port='+sys.argv[1]]
main()
"""
SDK = """
class Room {
 constructor(){
   const c=document.createElement('canvas');c.width=960;c.height=540;
   const g=c.getContext('2d');
   function slide(){
     g.fillStyle='#fcfcfc';g.fillRect(0,0,960,540);
     g.fillStyle='#204463';g.font='bold 42px sans-serif';g.fillText('Seminar discussion',64,125);
     g.font='28px sans-serif';g.fillText('01    Examine the evidence',64,240);
     g.fillText('02    Compare approaches',64,310);g.fillText('03    Discuss limitations',64,380);
     g.fillStyle='#178e82';g.fillRect(64,60,72,8);
     g.strokeStyle='#d2daea';g.lineWidth=6;g.strokeRect(0,0,960,540);
   }
   slide();setInterval(slide,150);
   const stream=c.captureStream(10);
   const screen={attach(v){v.srcObject=stream},detach(v){v.srcObject=null}};
   this.localParticipant={identity:'P01',attributes:{},getTrackPublication(){},
       async setAttributes(a){Object.assign(this.attributes,a)},async setCameraEnabled(x){this.isCameraEnabled=x}};
   const host={identity:'instructor',attributes:{},getTrackPublication:s=>s==='screen'&&window.presenting?{track:screen}:null};
   this.remoteParticipants=new Map([['i',host],['s',{identity:'P02',getTrackPublication(){}}]]);
 }
 on(){} async connect(){} async disconnect(){}
}
window.LivekitClient={Room,RoomEvent:{},Track:{Source:{Camera:'cam',Microphone:'mic',ScreenShare:'screen'}}};
"""
def shot(p,name,size=(1366,768)):
    w,h=size
    p.set_viewport_size(dict(width=w,height=h))
    p.wait_for_timeout(500)
    if not BEFORE and p.locator('.stApp').count():
        p.wait_for_function("!document.querySelector('[data-stale=true]')", timeout=7500)
    assert not p.locator('[data-testid=stException]').count(), p.locator('[data-testid=stException]').first.inner_text()[:500]
    overflow=p.evaluate('document.documentElement.scrollWidth-innerWidth')
    if not BEFORE:
        assert overflow<=1,(name,size,overflow)
        if p.locator('#meeting').is_visible():
            assert p.evaluate("""()=>{
                const controls = [...document.querySelectorAll('header button,.controls button')].filter(b=>b.offsetWidth);
                const rects = controls.map(b=>b.getBoundingClientRect());
                return document.documentElement.scrollHeight<=innerHeight+1
                    && rects.every(b=>b.left>=0 && b.right<=innerWidth+1 && b.bottom<=innerHeight+1 && b.height>=44 && b.width>=44)
                    && controls.every(b=>b.querySelector('svg.icon'))
                    && getComputedStyle(document.querySelector('#focus-video')).objectFit==='contain';
            }"""),(name,size)
        if name=='join' and w>760:
            preview = p.locator('.preview').bounding_box()
            form = p.locator('#join-form').bounding_box()
            assert preview['x']+preview['width'] < form['x'], (name,size)
        if name=='home':
            box=p.get_by_role('button',name='Start meeting').bounding_box()
            assert box['y']+box['height']<=h,(name,size)
        if name=='sample':
            assert p.locator('svg.eg-chart').count()==2
    p.screenshot(path=TARGET/f'{name}-{w}x{h}.png',animations='disabled')
    print(name,w,flush=True)

def guest(browser):
    p=browser.new_page(has_touch=True,is_mobile=True)
    p.set_default_timeout(5000)
    p.on('pageerror',lambda e: print('Client error',str(e)[:180]))
    def route(req):
        n=urlsplit(req.request.url).path.split('/')[-1]
        if 'cdn.jsdelivr' in req.request.url:req.fulfill(body=SDK,content_type='application/javascript')
        elif n=='join':req.fulfill(json={'url':'wss://example.livekit.cloud','token':'fixture'},headers={'X-Guard-Session':'test'})
        elif n=='guard':req.fulfill(status=204,headers={'X-Guard-Ack':'','X-Guard-Revision':str(req.request.post_data_json['revision'])})
        elif n in ('','index.html','meet.css','meet.js','ready.js'):req.fulfill(path=str(ROOT/'meet'/(n or 'index.html')))
        else:req.abort()
    p.route('**/*',route)
    p.goto('http://127.0.0.1:8765/')
    shot(p,'manual')
    p.fill('#code','invalid')
    p.check('#adult')
    p.click('#join')
    shot(p,'error',SIZES[5])
    p.goto('http://127.0.0.1:8765/index.html#code=ABCD-EFGH-JKLM-NPQR')
    for s in SIZES:shot(p,'join',s)
    p.check('#adult')
    p.click('#join')
    p.locator('#meeting').wait_for()
    for s in SIZES:shot(p,'room',s)
    p.set_viewport_size(dict(width=390,height=844))
    if not BEFORE:
        p.click('#people')
        shot(p,'participants',SIZES[4])
        p.keyboard.press('Escape')
        assert p.locator('#people-panel').is_hidden()
    p.click('#permission-shortcut')
    shot(p,'permission',SIZES[4])
    p.click('#allow')
    if BEFORE:p.check('#guard-keys')
    p.locator('#key-pad').focus()
    shot(p,'guard',SIZES[4])
    if not BEFORE:
        shot(p,'guard',SIZES[5])
        shot(p,'guard',SIZES[6])
        p.set_viewport_size(dict(width=390,height=844))
    p.click('#withdraw')
    if not BEFORE:p.keyboard.press('Escape')
    p.evaluate('window.presenting=true')
    if BEFORE:p.click('#focus')
    p.locator('#focus-video').wait_for()
    if not BEFORE:p.locator('#status').filter(has_text='Permission withdrawn').wait_for(state='hidden',timeout=8500)
    for s in SIZES:shot(p,'presentation',s)
    p.click('#egr-fullscreen')
    for s in [SIZES[6],SIZES[1]]:shot(p,'fullscreen',s)
    p.click('#egr-fullscreen')
    p.click('#leave')
    p.locator('#lobby').wait_for()
    p.close()


def upload_check(p,folder):
    video=Path(folder)/"synthetic.avi"
    generate="""import cv2, numpy as np, sys
writer=cv2.VideoWriter(sys.argv[1],cv2.VideoWriter_fourcc(*'MJPG'),15,(320,240))
assert writer.isOpened()
for i in range(150):writer.write(np.full((240,320,3),100+i%40,dtype=np.uint8))
writer.release()
"""
    subprocess.run([ROOT/".venv-geometry/Scripts/python.exe","-c",generate,video],check=True,timeout=30)
    p.locator('input[type=file]').set_input_files(video)
    p.get_by_text('synthetic.avi',exact=True).first.wait_for()
    p.get_by_text('Single complete clip',exact=True).click()
    p.get_by_text('I have permission to analyse this participant.',exact=True).click()
    p.get_by_role('button',name='Run observations').click()
    p.get_by_text('Analysis complete. Results saved to session history.',exact=True).wait_for(timeout=50000)
    for label in ['Download JSON report','Download CSV summary']:
        with p.expect_download() as info:
            p.get_by_text(label,exact=True).click()
        content=info.value.path().read_text()
        assert 'risk_score' in content and 'synthetic.avi' not in content
        if 'JSON' in label:
            import json
            record,=json.loads(content)['records']
            assert record['risk_score'] is None and record['valid_samples']==0
    p.locator('.eg-analysis').first.evaluate("node=>node.scrollIntoView({block:'center'})")
    p.get_by_text("1 · 100.0%",exact=True).first.wait_for()
    shot(p,'unavailable')
    print('Uploaded synthetic AVI decoded, abstained and exported in both formats')


def studio(browser,folder):
    from EngageGuard_Host.access import issue
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        port=s.getsockname()[1]
    base='http://127.0.0.1:'+str(port)
    env=dict(os.environ,ENGAGEGUARD_TEST_OUTPUT=folder)
    proc=subprocess.Popen([sys.executable,'-c',BOOT,str(port)],cwd=ROOT,env=env,stdout=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                with urllib.request.urlopen(base+'/_stcore/health',timeout=1) as r:
                    if r.status==200:break
            except OSError:time.sleep(.35)
        else:raise TimeoutError('Studio health')
        p=browser.new_page()
        p.set_default_timeout(13000)
        def goto(path,sentinel):
            p.goto(base+path+'?entry='+issue())
            try:
                p.get_by_text(sentinel,exact=True).first.wait_for(timeout=17000)
            except Exception:
                print(p.locator('body').inner_text()[:600])
                raise
            p.wait_for_timeout(450)
        if 'upload' in sys.argv:
            goto('/','Local analysis')
            upload_check(p,folder)
            return
        if 'reports' in sys.argv:
            mode=Path(folder)/'mode'
            partial=Path(folder)/'partial'
            partial.touch()
            mode.write_text('live')
            time.sleep(1.25)
            goto('/Live_Meeting','Acknowledge')
            p.locator('.eg-share').get_by_text("3",exact=True).wait_for()
            partial.unlink()
            p.locator('.eg-share').get_by_text("6",exact=True).wait_for(timeout=12000)
            assert p.locator(".eg-segment").count()==3
            picker=p.locator('[data-testid="stSelectbox"]:visible').filter(
                has=p.locator('input[aria-label^="Activity to review"]'))
            picker.scroll_into_view_if_needed()
            picker.locator('input').click()
            p.get_by_role("option",name=re.compile("Page visible")).first.click()
            p.get_by_role('button',name='Acknowledge',exact=True).click()
            p.get_by_text('Acknowledged',exact=True).first.wait_for()
            p.get_by_role('button',name='Mark activity reviewed',exact=True).click()
            p.get_by_text('Reviewed',exact=True).first.wait_for()
            if STAGE != 'check':
                for size in SIZES[:4]:
                    shot(p,'analytics',size)
                p.set_viewport_size(dict(width=1366,height=768))
            def choose_view(name):
                selector = p.locator('[data-testid="stSelectbox"]:visible').filter(
                    has=p.locator('input[aria-label="Chart view"]'))
                selector.scroll_into_view_if_needed()
                field = selector.locator('input')
                field.click()
                if field.get_attribute('aria-expanded') != 'true':
                    field.press("ArrowDown")
                p.get_by_role('option',name=name,exact=True).click()
            choose_view("P02-01")
            p.get_by_text("No completed observations in this view.",exact=False).first.wait_for()
            assert not p.locator('.eg-share').count()
            mode.write_text('ended')
            time.sleep(1.25)
            goto('/Live_Meeting','All observations')
            if p.get_by_text("No completed observations in this view.",exact=False).count():
                choose_view("All participants")
            p.locator('.eg-analysis').first.evaluate("node=>node.scrollIntoView({block:'start'})")
            assert p.get_by_text('No permission', exact=True).first.is_visible()
            if STAGE != 'check':shot(p,'report')
            goto('/Observed_Sessions','Export session JSON')
            if STAGE != 'check':
                for size in SIZES[:4]:shot(p,'history',size)
            assert p.locator('.eg-breakdown').get_by_text('4 · 66.7%',exact=True).count()==1
            p.get_by_role('tab',name='Guard activity').click()
            p.get_by_text('Pad edits 3 · Keydowns 1',exact=True).wait_for()
            p.get_by_text('Absence warning',exact=True).first.wait_for()
            p.get_by_role('button',name='Acknowledge',exact=True).click()
            p.get_by_text('Acknowledged',exact=True).first.wait_for()
            p.get_by_role('button',name='Mark activity reviewed',exact=True).click()
            p.get_by_text('Reviewed',exact=True).nth(1).wait_for()
            for label in ('Guard CSV','Observation CSV','Export session JSON'):
                with p.expect_download(timeout=10000) as info:
                    p.get_by_text(label,exact=True).click()
                with info.value.path().open(encoding='utf-8-sig',newline='') as source:
                    if label=='Observation CSV':
                        rows=list(csv.DictReader(source))
                        assert len(rows)==6 and sum(not r['risk_score'] for r in rows)==1
                        continue
                    if label=='Guard CSV':
                        events=list(csv.DictReader(source))
                        assert all(float(e["connection_observed_away_seconds"])==32.5 for e in events)
                    else:
                        saved=json.load(source)
                        events=saved['guard_events']
                        summary=saved['guard_summary']['P01-01']
                        assert summary['visibility_transitions']==2 and summary['absence_warnings']==1
                        assert summary['longest_absence_seconds']==32.5
                    assert any(ev.get('action')=='returned' and ev['review_status']=='Reviewed' for ev in events)
                    entry,=[ev for ev in events if ev['kind']=='keyboard_count']
                    assert entry['review_status']=='Reviewed'
                    assert [float(entry[k]) for k in ('value','edit_count','keydown_count')]==[4,3,1]
            subprocess.run([sys.executable,'tests/guard_history_acceptance.py','eg-meet-abcdef123456'],
                           env=env,cwd=ROOT,check=True,timeout=42)
            print('Reviewed keyboard split, both CSVs, JSON and isolated history reopen passed.')
            if STAGE == 'check':return
            p.set_viewport_size(dict(width=1366,height=768))
            goto('/','Local analysis')
            p.get_by_text('Sample',exact=True).last.click()
            p.locator('.eg-analysis').first.evaluate("node=>node.scrollIntoView({block:'center'})")
            shot(p,'sample')
            return
        if 'short' not in sys.argv:
            goto('/Meetings','Start meeting')
            for s in SIZES[:4]:shot(p,'home',s)
            p.set_viewport_size(dict(width=1366,height=768))
            if not BEFORE:
                interval = p.get_by_role('spinbutton', name='Observation interval (seconds)')
                interval.fill('30')
                interval.press('Enter')
                p.get_by_text('20s between windows',exact=True).wait_for()
                interval.fill('60')
                interval.press('Enter')
                p.get_by_text('50s between windows',exact=True).wait_for()
            p.get_by_text('Connection settings',exact=True).first.click()
            p.get_by_text('Save tunnel settings',exact=True).wait_for()
            p.wait_for_timeout(600)
            p.get_by_text('Save tunnel settings',exact=True).scroll_into_view_if_needed()
            if not BEFORE:p.get_by_text('Connection settings',exact=True).first.evaluate("node=>node.scrollIntoView({block:'start'})")
            shot(p,'settings')
            goto('/Observed_Sessions','Saved sessions')
            shot(p,'empty')
            goto('/Live_Meeting','Live analytics')
            shot(p,'waiting')
            goto('/','Session analytics' if BEFORE else 'Local analysis')
            shot(p,'analysis')
            if BEFORE:
                p.locator('[data-testid="stSelectbox"]').first.click()
                p.keyboard.press('ArrowDown')
                p.keyboard.press('Enter')
            else:
                p.get_by_text('Webcam',exact=True).last.click()
            shot(p,'webcam')
            if not BEFORE:
                p.get_by_text('Sample',exact=True).last.click()
                p.locator('.eg-analysis').first.evaluate("node=>node.scrollIntoView({block:'center'})")
            shot(p,'sample')
        mode=Path(folder)/'mode'
        for v in ('connection','live'):
            mode.write_text(v)
            time.sleep(1.15)
            goto('/Meetings','End meeting' if v=='live' else 'Cancel setup')
            shot(p,v)
        p.get_by_role('button',name='End meeting',exact=True).click()
        p.get_by_text('End for everyone',exact=True).wait_for()
        shot(p,'confirm')
        goto('/Live_Meeting','Acknowledge')
        for s in SIZES[:4]:
            shot(p,'analytics',s)
        p.set_viewport_size(dict(width=1366,height=768))
        if not BEFORE:
            assert p.locator('.eg-share').count()==1 and p.locator('.eg-timeline').count()==1
            assert p.locator('.eg-breakdown').get_by_text("1 · 16.7%",exact=True).count()==2
            p.get_by_text('Participant details',exact=True).first.click()
            p.wait_for_timeout(450)
            p.get_by_text('Participant details',exact=True).first.evaluate("node=>node.scrollIntoView({block:'start'})")
            shot(p,'participant')
        p.get_by_text('Acknowledge',exact=True).first.scroll_into_view_if_needed()
        shot(p,'alerts')
        if not BEFORE:
            p.get_by_role("button",name="Acknowledge",exact=True).click()
            p.get_by_text('Acknowledged',exact=True).first.wait_for()
            p.get_by_role("button",name="Mark activity reviewed",exact=True).click()
            p.get_by_text('Reviewed',exact=True).first.wait_for()
            p.get_by_role('tab',name='All observations').click()
            panel=p.locator('[role="tabpanel"]:visible').last
            assert panel.get_by_text("Blinks",exact=True).count()==0
            panel.get_by_text('Face missed in 23 frames', exact=True).wait_for()
            panel.evaluate("node=>node.scrollIntoView({block:'start'})")
            shot(p,'observations')
        for v,label in (('closing','Meetings'),('interrupted','Start meeting'),('ended','Start meeting')):
            mode.write_text(v)
            time.sleep(1.2)
            goto('/Meetings',label)
            shot(p,v)
        goto('/Observed_Sessions','Export session JSON')
        if not BEFORE:
            p.locator('.eg-analysis').first.wait_for()
            assert p.locator('.eg-breakdown').get_by_text("4 · 66.7%",exact=True).count()==1
        for s in SIZES[:4]:shot(p,'history',s)
        if not BEFORE:
            p.get_by_role('tab',name='Guard activity').click()
            p.get_by_text('Reviewed',exact=True).first.wait_for()
            shot(p,'reviewed')
            p.get_by_role('tab',name='Session details').click()
            shot(p,'details')
            for label in ['Guard CSV','Observation CSV','Export session JSON']:
                with p.expect_download() as info:
                    p.get_by_text(label,exact=True).click()
                assert info.value.path().stat().st_size>80
        p.close()
    finally:
        if proc.poll() is None:
            subprocess.run(['taskkill','/T','/PID',str(proc.pid),'/F'],timeout=10,stdout=subprocess.DEVNULL)
            proc.wait(timeout=10)

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='eg-qa-') as folder,sync_playwright() as pw:
        os.environ['LOCALAPPDATA']=folder
        browser=pw.chromium.launch(channel='chrome',headless=True)
        if 'studio' not in sys.argv:guest(browser)
        if 'guest' not in sys.argv:studio(browser,folder)
        browser.close()
