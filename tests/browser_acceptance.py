"""Opt-in real browser acceptance, using only isolated profiles and Chrome test media."""
import os
from pathlib import Path
import sys
import re
import json
import tempfile
import socket
import subprocess
import time
import urllib.request
import wave
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from EngageGuard_Host.access import issue
from playwright.sync_api import sync_playwright

BASE="http://127.0.0.1:8541"
GUEST="http://127.0.0.1:8765/"
TIMEOUT=140000


def run():
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        tone = Path(directory)/"tone.wav"
        with wave.open(str(tone),"wb") as wav:
            wav.setparams((1,2,48000,0,"NONE",""))
            wav.writeframes((8000*np.sin(2*np.pi*440*np.arange(48000)/48000)).astype("<i2").tobytes())
        browser=pw.chromium.launch(channel="chrome",headless=True,args=[
            f"--use-file-for-fake-audio-capture={tone}", "--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream",
            "--autoplay-policy=no-user-gesture-required"])
        host=browser.new_page(viewport={"width":1400,"height":900})
        link=BASE+"/Meetings?entry="+issue()
        host.goto(link)
        host.get_by_role("button",name="Start meeting",exact=True).wait_for()
        locked=browser.new_page()
        locked.goto(link)
        locked.get_by_role("heading",name="Instructor workspace",exact=True).wait_for()
        locked.close()
        # Verify the isolated history and both analytical navigation routes.
        for link,title in (("Observed sessions","Saved sessions"),("Live analytics","Live analytics"),
                           ("Session analytics","Session analytics"),("Meetings","Meetings")):
            host.get_by_role("link",name=link,exact=True).click()
            host.get_by_role("heading",name=title,exact=True).first.wait_for()
            print("Page:",link,flush=True)
        host.get_by_role("button",name="Start meeting",exact=True).click()
        try:
            teacher=host.get_by_role("link",name="Enter as instructor")
            teacher.wait_for(timeout=TIMEOUT)
            pupil=host.get_by_role("link",name="Join on this computer").first
            room_id=re.search(r"eg-meet-[0-9a-f]{12}",host.get_by_text(re.compile("eg-meet-[0-9a-f]{12}")).first.inner_text()).group()
            urls=[teacher.get_attribute("href"),pupil.get_attribute("href"),pupil.get_attribute("href")]
            clients=[]
            for url,name,width in zip(urls,("Presenter test","Guest test","Guest two"),(1280,390,1000)):
                ctx=browser.new_context(viewport={"width":width,"height":850},
                                        permissions=["camera","microphone"])
                # Never request or transmit the actual instructor desktop.
                ctx.add_init_script("""navigator.mediaDevices.getDisplayMedia=async()=>{
                    const c=document.createElement('canvas');c.width=640;c.height=360;
                    const g=c.getContext('2d');g.fillStyle='#406650';
                    setInterval(()=>g.fillRect(0,0,640,360),100);
                    return c.captureStream(10);
                };""")
                tab=ctx.new_page()
                tab.goto(url)
                tab.get_by_label("Display name").fill(name)
                tab.locator("#adult").check()
                tab.locator("#join").click()
                tab.locator("#meeting").wait_for(timeout=45000)
                assert tab.locator("#connection").inner_text()=="Connected"
                clients.append(tab)
                print("Browser joined",name,flush=True)
            teacher,student,student2=clients
            assert not student.locator("#share").is_visible()
            assert not student2.locator("#share").is_visible()
            assert student2.locator("#guard-controls").is_hidden()
            assert student2.request.get(GUEST+"outputs/",timeout=3000).status==404
            assert student.request.get(GUEST+"app_final.py",timeout=3000).status==404
            teacher.locator("#cam").click()
            student.locator("#focus").click()
            student.locator("#focus-message").filter(has_text=re.compile("^Instructor camera$")).wait_for(timeout=25000)
            student.locator("#egr-fullscreen").click()
            student.get_by_role("button",name="Exit fullscreen").wait_for()
            student.locator("#egr-fullscreen").click()
            print("Camera spotlight and fullscreen toggle passed",flush=True)
            teacher.locator("#share").click()
            student.locator("#focus-message").filter(has_text="Instructor presentation").wait_for(timeout=25000)
            student.locator("#feed").select_option("camera")
            teacher.locator("#share").click()
            student.locator("#focus").click()
            student.locator("#tiles").wait_for()
            print("Screen share, camera selection and grid restore passed",flush=True)
            student.locator("#cam").click()
            student.locator("#mic").click()
            student.locator("#allow").click()
            student.get_by_text("Permission granted — local analysis permitted",exact=True).wait_for()
            student.locator("#guard-keys").check()
            student.keyboard.press("Shift")
            student.locator("#key-pad").focus()
            student.keyboard.insert_text("x")
            assert student.locator("#key-pad").input_value()==""
            assert "2 activities" in student.locator("#key-total").inner_text()
            student2.keyboard.press("Shift")
            student.locator("#guard-threshold").fill("-80")
            student.locator("#guard-sound").check()
            student.locator("#clip-record").click()
            student.wait_for_timeout(12500)
            student.locator("#key-status").filter(has_text="Count delivered").wait_for(timeout=7000)
            student.locator("#sound-status").filter(has_text="Warning delivered").wait_for(timeout=9000)
            student.locator("#clip-stop").click()
            student.locator("#clip-preview").wait_for()
            assert student.locator("#clip-preview").evaluate("(v) => v.readyState >= 1 || new Promise(resolve => v.onloadedmetadata = () => resolve(true))")
            host.get_by_role("link",name="View live analytics").click()
            host.get_by_role("heading",name="Live behavioural observations").wait_for()
            host.get_by_role("button",name="Acknowledge",exact=True).click()
            host.get_by_role("button",name="Mark activity reviewed",exact=True).click()
            host.wait_for_timeout(1200)
            host.get_by_role("link",name="Meetings",exact=True).click()
            host.get_by_role("button",name="End meeting",exact=True).wait_for()
            student.locator("#withdraw").click()
            assert not student.locator("#clip-preview").is_visible()
            student.get_by_text("Not granted — no analysis permitted",exact=True).wait_for()
            student.locator("#leave").click()
            student.locator("#lobby").wait_for()
            student2.locator("#leave").click()
            student2.locator("#lobby").wait_for()
            print("Guest media, grant, withdrawal, leave passed",flush=True)
        finally:
            end=host.get_by_role("button",name="End meeting",exact=True)
            if not end.is_visible() and host.get_by_role("link",name="Meetings",exact=True).count():
                host.get_by_role("link",name="Meetings",exact=True).click()
                try:end.wait_for(timeout=6000)
                except Exception:pass
            if end.is_visible():
                end.click()
                host.get_by_role("button",name="End for everyone").click()
                host.get_by_text(re.compile(r"^Meeting ended\.|^The room closed, but token revocation")).first.wait_for(timeout=45000)
                print("Browser meeting ended",flush=True)
                if sys.exc_info()[0] is not None:
                    browser.close()
                    raise
                host.get_by_role("link",name="Observed sessions",exact=True).click()
                host.get_by_role("heading",name="Saved sessions").wait_for()
                with host.expect_download() as download:
                    host.get_by_text("Export session JSON",exact=True).click()
                report=json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
                assert report["room"]==room_id and report["lifecycle"]["state"] in {"ended","revocation_error"}
                assert {"keyboard_count","sustained_sound"} <= {e["kind"] for e in report["guard_events"]}
                events=report["guard_events"]
                assert {e["participant"] for e in events}=={"P01"}
                assert all(e["session_id"]==room_id and e["participant_instance"]=="P01-01" for e in events)
                assert len({e["id"] for e in events})==len(events)
                assert any(e["review_status"]=="Reviewed" for e in events)
                assert any(e["kind"]=="keyboard_count" and e["value"]==2 for e in events)
                print("Confirmed", len(events), "reports, reviewed export and clean isolation",report["lifecycle"]["state"],flush=True)
                print("History export matched finalized cloud room",flush=True)
            browser.close()


def isolated():
    global BASE
    with tempfile.TemporaryDirectory(prefix="eg-qa-") as directory:
        env=dict(os.environ,ENGAGEGUARD_TEST_OUTPUT=directory)
        with socket.socket() as s:
            s.bind(("127.0.0.1",0))
            port=s.getsockname()[1]
        BASE="http://127.0.0.1:"+str(port)
        proc=subprocess.Popen([sys.executable,"-m","streamlit","run","app_final.py",
            "--server.headless=true","--server.address=127.0.0.1","--server.fileWatcherType=none",
            "--server.port="+str(port)],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(60):
                try:
                    with urllib.request.urlopen(BASE+"/_stcore/health",timeout=1) as r:
                        if r.status==200:break
                except OSError:time.sleep(.5)
            else:raise TimeoutError("Studio health")
            run()
            doc,=(Path(directory)/"live_meetings").glob("*.json")
            subprocess.run([sys.executable,"tests/guard_history_acceptance.py",doc.stem],cwd=ROOT,env=env,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=50,check=True)
            print("Fresh Studio process reopened the same isolated reports",flush=True)
        finally:
            if proc.poll() is None:
                # Terminate the dedicated test server and its Windows venv child only.
                subprocess.run(["taskkill","/T","/PID",str(proc.pid),"/F"],timeout=10,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
                proc.wait(timeout=10)


if __name__=="__main__":
    try: isolated()
    except Exception as exc:
        # Browser exceptions can contain a private invitation URL.
        print("Browser acceptance stopped:",type(exc).__name__,
              "at lines",[f.lineno for f in __import__("traceback").extract_tb(exc.__traceback__) if f.filename==__file__],flush=True)
        raise SystemExit(1)
