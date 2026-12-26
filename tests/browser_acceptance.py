"""Opt-in real browser acceptance, using only isolated profiles and Chrome test media."""
import csv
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
from EngageGuard_Host.tunnel_config import load_config
from playwright.sync_api import sync_playwright

BASE="http://127.0.0.1:8541"
GUEST="http://127.0.0.1:8765/"
TIMEOUT=140000


def stability(teacher,student,second):
    """Opt-in ten-minute room with generated audio and a real socket interruption."""
    started=time.monotonic()
    teacher.locator("#mic").click()
    teacher.locator('#mic[aria-pressed="true"]').wait_for(timeout=15000)
    student.locator('#permission-shortcut').click()
    student.locator('#allow').click()
    student.locator("#key-pad").wait_for()
    student.evaluate("""() => {
        const original=room, initial=room.localParticipant.sid, grant=guardGrant;
        window.sameParticipant=()=>room===original && room.localParticipant.sid===initial;
        window.samePermission=()=>sameParticipant() && grant && grant===guardGrant && guardAllowed();
        window.restorePage=hidden=>{
            Object.defineProperty(document,'hidden',{value:hidden,configurable:true});
            document.dispatchEvent(new Event('visibilitychange'));
        };
    }""")
    student.locator("#key-pad").focus()
    student.keyboard.type("abc123",delay=30)
    assert "Pad edits 6" in student.locator("#key-total").inner_text()
    # Measure continuity independently of a lost or delayed HTTP receipt.
    # Require delivery in the final archive even if a receipt is lost.
    student.wait_for_timeout(7000)
    print("Stability room active, generated presenter audio. Early edit receipt",
          "Count delivered" in student.locator("#key-status").inner_text(),flush=True)
    def check():
        for p in (teacher,student,second):
            assert p.locator("#meeting").is_visible()
        assert student.evaluate("!!sameParticipant()")
    def interrupt(withdraw):
        student.context.set_offline(True)
        try:
            student.evaluate("dropTestSignal()")
            student.locator("#connection").filter(has_text="Reconnecting").wait_for(timeout=16000)
            if withdraw:
                student.locator('#withdraw').click()
                assert student.locator("#guard-controls").is_hidden()
            student.wait_for_timeout(4000)
            check()
        finally:
            student.context.set_offline(False)
        student.locator("#connection").filter(has_text="Connected").wait_for(timeout=76000)
        check()
        if withdraw:
            student.locator("#consent-status").filter(has_text="Not granted").wait_for(state="attached",timeout=15000)
            assert student.evaluate("() => !pending && !guardGrant && !permissionOf(room.localParticipant)")
        else:
            assert student.evaluate("!!samePermission()")
        print("Signal returned, same participant. Withdrawal during interruption",withdraw,flush=True)
    student.evaluate("restorePage(true)")
    student.wait_for_timeout(42000)
    student.evaluate("restorePage(false)")
    student.wait_for_timeout(3500)
    check()
    print("42 s simulated hidden interval completed",flush=True)
    # Cross the original admission TTL before disrupting the signal.
    withdrawn=False
    resumed=False
    for target in range(60,601,60):
        remaining=started+target-time.monotonic()
        if remaining>0:student.wait_for_timeout(int(remaining*1000)+50)
        check()
        assert student.evaluate("!!samePermission()") != withdrawn
        assert teacher.locator('#mic[aria-pressed="true"]').is_visible()
        print("Stability elapsed seconds",round(time.monotonic()-started,1),flush=True)
        if target==120:
            interrupt(False)
            resumed=True
        if target==240:
            interrupt(True)
            withdrawn=True
    assert resumed and withdrawn and time.monotonic()-started>=600
    second.locator("#leave").click()
    second.locator("#lobby").wait_for(timeout=12000)
    assert student.locator("#meeting").is_visible()
    print("Deliberate participant departure passed",flush=True)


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
        for link,title in (("Session history","Saved sessions"),("Live analytics","Live analytics"),
                           ("Local analysis","Local analysis"),("Meetings","Meetings")):
            host.get_by_role("link",name=link,exact=True).click()
            host.get_by_role("heading",name=title,exact=True).first.wait_for()
            print("Page:",link,flush=True)
        interval=host.get_by_role("spinbutton",name="Observation interval (seconds)")
        interval.fill("15")
        interval.press("Enter")
        host.get_by_text("5s between windows",exact=True).wait_for(timeout=12000)
        host.get_by_role("button",name="Start meeting",exact=True).click()
        try:
            teacher=host.get_by_role("link",name="Enter as instructor")
            teacher.or_(host.locator('[data-testid="stAlertContentError"]')).first.wait_for(timeout=TIMEOUT)
            if not teacher.is_visible():
                # Only emit the predefined stage label, never connection details.
                alert=host.locator('[data-testid="stAlertContentError"]').first.inner_text()
                for label in ("guest tunnel", "observer", "model", "guest page", "settings"):
                    if label in alert:
                        print("Startup failed at",label,flush=True)
                        break
                raise RuntimeError("Meeting could not start")
            pupil=host.get_by_role("link",name="Join on this computer").first
            host.get_by_text("Connection diagnostics",exact=True).click()
            room_id=re.search(r"eg-meet-[0-9a-f]{12}",host.get_by_text(re.compile("eg-meet-[0-9a-f]{12}")).first.inner_text()).group()
            local=pupil.get_attribute("href")
            urls=[teacher.get_attribute("href"),local,local]
            if "--ngrok" in sys.argv:
                # Exercise the configured guest gateway with synthetic clients only.
                # Keep all invitation and profile values out of test logs.
                config=load_config()
                public=config["domain"]
                assert config["provider"]=="ngrok" and public.startswith("https://")
                urls[1]=host.locator(".st-key-invite code").first.text_content(timeout=6000).strip()
                assert urls[1]==public+"#"+local.split("#",1)[1]
                print("Shared invitation matches the saved guest domain",flush=True)
                # The host probes /health. Check that the public gateway also
                # serves the shipped application, independent of browser routing.
                opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                req=urllib.request.Request(public+"meet.js?v=18",headers={
                    "User-Agent":"EngageGuard-HealthCheck/1.0","ngrok-skip-browser-warning":"1",
                    "Cache-Control":"no-cache"})
                asset_verified=False
                for _ in range(3):
                    try:
                        with opener.open(req,timeout=7) as response:
                            assert response.read(100000)==(ROOT/"meet/meet.js").read_bytes()
                        asset_verified=True
                        break
                    except OSError as exc:
                        print("Public script request",type(exc).__name__,flush=True)
                print("Public guest JavaScript matched release:",asset_verified,flush=True)
            clients=[]
            for url,name,width in zip(urls,("Presenter test","Guest test","Guest two"),(1280,390,1000)):
                ctx=browser.new_context(viewport={"width":width,"height":850},
                                        permissions=["camera","microphone"])
                if "--stability" in sys.argv and name=="Guest test":
                    # Interrupt only this test guest's WebSocket. Do not read URLs or messages.
                    ctx.add_init_script("""{
                        let signal;
                        window.WebSocket=class extends WebSocket {
                            constructor(...args){super(...args);signal=this;}
                        };
                        window.dropTestSignal=()=>signal.close(4000);
                    }""")
                # Never request or transmit the actual instructor desktop.
                ctx.add_init_script("""navigator.mediaDevices.getDisplayMedia=async()=>{
                    const c=document.createElement('canvas');c.width=640;c.height=360;
                    const g=c.getContext('2d');g.fillStyle='#406650';
                    setInterval(()=>g.fillRect(0,0,640,360),100);
                    return c.captureStream(10);
                };""")
                via_tunnel=name=="Guest test" and url!=local
                # Retry a failed page load once in a new tab, before any POST.
                for attempt in range(2):
                    tab=ctx.new_page()
                    try:
                        tab.goto(url,wait_until="domcontentloaded",timeout=25000)
                        if via_tunnel:
                            # The provider can render its first-visit notice asynchronously.
                            # Wait for either destination before choosing the next action.
                            notice=tab.get_by_text(re.compile("^Visit Site$",re.I))
                            notice.or_(tab.locator("#adult")).first.wait_for(timeout=15000)
                            if notice.is_visible():
                                notice.click(timeout=10000)
                            tab.locator("#adult").wait_for(timeout=15000)
                            tab.wait_for_load_state("domcontentloaded",timeout=18000)
                            tab.wait_for_function("""() => !!window.LivekitClient &&
                                !!document.querySelector('#code')?.value && !location.hash""",timeout=12000)
                        break
                    except Exception as exc:
                        if not via_tunnel:raise
                        code=re.search(r"net::ERR_[A-Z_]+",str(exc))
                        print("Public navigation failed",code.group() if code else type(exc).__name__,flush=True)
                        if attempt==0:
                            tab.close()
                            continue
                        print("Continuing media tests over loopback",flush=True)
                        # A failed public navigation may still commit Chrome's
                        # network error page. Isolate the media check from it.
                        tab.close()
                        tab=ctx.new_page()
                        try:
                            tab.goto(local,wait_until="domcontentloaded",timeout=25000)
                        except Exception as failure:
                            reason=re.search(r"net::ERR_[A-Z_]+",str(failure))
                            print("Local fallback failed",reason.group() if reason else type(failure).__name__,flush=True)
                            raise
                # Finish navigation before redeeming any short-lived seat tokens.
                clients.append(tab)
            for tab,name in zip(clients,("Presenter test","Guest test","Guest two")):
                tab.get_by_label("Display name").fill(name)
                tab.locator("#adult").check()
                tab.on("response",lambda resp: print("Admission HTTP",resp.status,flush=True)
                       if resp.url.endswith("/join") else None)
                tab.locator("#join").click()
                try:
                    tab.locator("#meeting").wait_for(timeout=45000)
                except Exception:
                    phase=tab.evaluate("""() => {
                        const message=document.querySelector('#status').textContent;
                        return ['Could not join','The meeting is unavailable','All student seats','This invitation','Connecting','Checking']
                            .find(label=>message.startsWith(label)) || 'unknown';
                    }""")
                    print("Join failed",name,phase,"SDK available", tab.evaluate("!!window.LivekitClient"),
                          "browser online", tab.evaluate("navigator.onLine"), flush=True)
                    raise
                assert tab.locator("#connection").inner_text()=="Connected"
                print("Browser joined",name,flush=True)
            teacher,student,student2=clients
            if "--ngrok" in sys.argv:
                public_joined=student.url.startswith(public)
                print("First guest transport:", "saved ngrok" if public_joined else "loopback",flush=True)
            assert not student.locator("#share").is_visible()
            assert not student2.locator("#share").is_visible()
            assert student2.locator("#guard-controls").is_hidden()
            if "--stability" in sys.argv:
                stability(*clients)
                return
            assert student2.request.get(GUEST+"outputs/",timeout=3000).status==404
            assert student.request.get(GUEST+"app_final.py",timeout=3000).status==404
            teacher.locator("#cam").click()
            teacher.locator('#cam[aria-pressed="true"]').wait_for(timeout=20000)
            student.locator("#focus").click()
            student.wait_for_function("""() => document.getElementById('focus-message').textContent==='Instructor camera'
                && document.getElementById('focus-video').videoWidth>0""",timeout=30000)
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
            teacher.locator("#cam").click()
            teacher.locator('#cam[aria-pressed="false"]').wait_for(timeout=15000)
            student.locator("#cam").click()
            student.locator("#mic").click()
            student.locator("#permission-shortcut").click()
            student.locator("#allow").click()
            student.get_by_text("Permission granted — local analysis permitted",exact=True).wait_for()
            assert student.locator("#guard-keys,#guard-sound").count()==0
            student.locator("#permission-shortcut").focus()
            student.keyboard.press("Shift")
            student.locator("#key-pad").focus()
            student.keyboard.insert_text("x")
            student.keyboard.press("Backspace")
            student.locator("#guard-threshold").focus()
            assert student.locator("#key-pad").input_value()==""
            assert "3 activities · Pad edits 2 · Keydowns 1" in student.locator("#key-total").inner_text()
            student2.keyboard.press("Shift")
            student.locator("#guard-threshold").fill("-80")
            student.locator("#sound-status").filter(has_text="Active").wait_for(timeout=7000)
            student.locator("#clip-record").click()
            student.wait_for_timeout(12500)
            student.locator("#key-status").filter(has_text="Count delivered").wait_for(timeout=7000)
            student.locator("#sound-status").filter(has_text="Warning delivered").wait_for(timeout=9000)
            student.locator("#clip-stop").click()
            student.locator("#clip-preview").wait_for()
            assert student.locator("#clip-preview").evaluate("(v) => v.readyState >= 1 || new Promise(resolve => v.onloadedmetadata = () => resolve(true))")
            host.get_by_role("link",name="View live analytics").click()
            host.get_by_role("heading",name="Guard activity").wait_for()
            # A permission change invalidates an in-flight window. Allow time
            # for first-frame acquisition and scoring before withdrawal.
            # Coverage can appear before a window completes. Wait for two
            # actual results instead of sleeping through one nominal interval.
            host.locator(".eg-share").get_by_text(re.compile(r"^(?:[2-9]|[1-9]\d+)$")).first.wait_for(timeout=60000)
            # Simulated Page Visibility API events, real managed receiver and archive.
            student.locator("#absence-threshold").fill("1")
            student.locator("#absence-threshold").blur()
            student.evaluate("""() => {
                window.changeVisibility = hidden => {
                    Object.defineProperty(document,'hidden',{value:hidden,configurable:true});
                    document.dispatchEvent(new Event('visibilitychange'));
                };
                changeVisibility(true);
            }""")
            student.wait_for_timeout(1650)
            student.evaluate("changeVisibility(false)")
            host.get_by_text("Page visible again",exact=True).first.wait_for(timeout=15000)
            # Select a visibility event which is still in the live eight-row view.
            picker=host.locator('[data-testid="stSelectbox"]:visible').filter(
                has=host.locator('input[aria-label^="Activity to review"]'))
            picker.scroll_into_view_if_needed()
            picker.locator('input').click()
            host.get_by_role("option",name=re.compile("Page visible")).first.click()
            host.get_by_role("button",name="Acknowledge",exact=True).click()
            host.get_by_text("Acknowledged",exact=True).first.wait_for(timeout=10000)
            host.get_by_role("button",name="Mark activity reviewed",exact=True).click()
            host.get_by_text("Reviewed",exact=True).first.wait_for(timeout=10000)
            host.get_by_role("link",name="Meetings",exact=True).click()
            host.get_by_role("button",name="End meeting",exact=True).wait_for()
            student.locator("#withdraw").click()
            assert not student.locator("#clip-preview").is_visible()
            student.locator("#withdraw").wait_for(state="hidden")
            student.locator("#permission-shortcut").click()
            student.get_by_text("Not granted — no analysis permitted",exact=True).wait_for()
            print("Guest media, grant and withdrawal passed",flush=True)
            # Default to testing host termination with all participants connected.
            if "--leave-first" in sys.argv:
                for client in (student,student2):
                    client.locator("#leave").click()
                    client.locator("#lobby").wait_for()
        finally:
            if sys.exc_info()[0] is not None:
                for client in locals().get("clients",[]):
                    if not client.is_closed():
                        print("Connection, camera, focus video width",client.evaluate("""() => [
                            document.querySelector('#connection')?.textContent==='Connected',
                            document.querySelector('#cam')?.getAttribute('aria-pressed'),
                            document.querySelector('#focus-video')?.videoWidth]"""),flush=True)
                print("Check interrupted",sys.exc_info()[0].__name__,
                      "at lines",[f.lineno for f in __import__("traceback").extract_tb(sys.exc_info()[2])
                                  if f.filename==__file__],flush=True)
            end=host.get_by_role("button",name="End meeting",exact=True)
            if not end.is_visible() and host.get_by_role("link",name="Meetings",exact=True).count():
                host.get_by_role("link",name="Meetings",exact=True).click()
                try:end.wait_for(timeout=6000)
                except Exception:pass
            if end.is_visible():
                confirm=host.get_by_role("button",name="End for everyone")
                for _ in range(3):
                    end.click(timeout=5000)
                    try:
                        confirm.wait_for(timeout=4000)
                        break
                    except Exception:
                        if not end.is_visible():raise
                # Allow for a Studio fragment refresh while the confirmation is visible.
                confirm.click(timeout=20000)
                terminal=host.get_by_text(re.compile(r"^Meeting ended\.|^The room closed, but token revocation"))
                failure=host.get_by_text(re.compile(r"^The local analyzer stopped|^The observer lost|^The meeting service exited"))
                terminal.or_(failure).first.wait_for(timeout=75000)
                if failure.first.is_visible():
                    raise RuntimeError("Cloud closure unconfirmed or interrupted")
                print("Browser meeting ended",flush=True)
                if sys.exc_info()[0] is not None:
                    browser.close()
                    raise
                for client in clients:
                    client.locator("#lobby").wait_for(timeout=15000)
                print("All clients returned to the lobby",flush=True)
                host.get_by_role("link",name="Session history",exact=True).click()
                host.get_by_role("heading",name="Saved sessions").wait_for()
                with host.expect_download() as download:
                    host.get_by_text("Export session JSON",exact=True).click()
                report=json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
                assert report["room"]==room_id and report["lifecycle"]["state"] in {"ended","revocation_error"}
                if "--stability" in sys.argv:
                    print("Final lifecycle",report["lifecycle"]["state"],"accepted event types",
                          sorted({e["kind"] for e in report["guard_events"]}),flush=True)
                    summary=report["guard_summary"]["P01-01"]
                    assert summary["pad_edits"]==6 and summary["visibility_transitions"]==2
                    assert summary["absence_warnings"]==1 and summary["observed_away_seconds"]>=40
                    print("Archived activity verified. Final lifecycle",report["lifecycle"]["state"],flush=True)
                    browser.close()
                    return True, report["lifecycle"]["state"]
                assert {"keyboard_count","sustained_sound"} <= {e["kind"] for e in report["guard_events"]}
                # Chrome's fake video has no face. Verify the network path and
                # abstention independently from the consent-scoped Guard checks.
                video = report["records"]
                assert video and all(r["participant_instance"] == "P01-01" for r in video)
                sample = video[-1]
                print("Generated camera", sample.get("source_resolution"),
                      "frames", sample.get("received_samples"), "behaviour Hz", sample.get("behaviour_effective_hz"),
                      "dropped", sample.get("behaviour_overload_drops"), flush=True)
                print("Window evidence (scheduled, inspected, occupied, longest gap)",
                      [(r.get("scheduled_start_sec"),r.get("inspected_frames"),
                        r.get("received_samples"),r.get("longest_arrival_gap_sec")) for r in video],flush=True)
                assert sample["valid_samples"] == 0 and sample["sampled_blink_events"] is None
                assert sample["risk_score"] is None
                events=report["guard_events"]
                assert {e["participant"] for e in events}=={"P01"}
                summary=report["guard_summary"]["P01-01"]
                assert summary["visibility_transitions"]==2 and summary["absence_warnings"]==1
                assert summary["observed_away_seconds"]==summary["longest_absence_seconds"]>=1
                assert all(e["session_id"]==room_id and e["participant_instance"]=="P01-01" for e in events)
                assert len({e["id"] for e in events})==len(events)
                assert any(e["review_status"]=="Reviewed" and e.get("action")=="returned" for e in events)
                assert any(e["kind"]=="keyboard_count" and e["value"]==3 and
                           e["edit_count"]==2 and e["keydown_count"]==1 for e in events)
                for label in ("Guard CSV","Observation CSV"):
                    with host.expect_download(timeout=10000) as download:
                        host.get_by_text(label,exact=True).click()
                    with Path(download.value.path()).open(encoding="utf-8-sig",newline="") as source:
                        rows=list(csv.DictReader(source))
                    if label=="Guard CSV":
                        assert {r["id"] for r in rows}=={e["id"] for e in events}
                        assert any(r["review_status"]=="Reviewed" for r in rows)
                        assert all(int(r["connection_visibility_transitions"])==2 for r in rows)
                        assert any(r["kind"]=="keyboard_count" and float(r["edit_count"])==2 and
                                   float(r["keydown_count"])==1 for r in rows)
                    else:
                        assert len(rows)==len(video) and int(rows[-1]["valid_samples"])==0
                print("Both archived CSV downloads matched JSON",flush=True)
                print("Confirmed", len(events), "reports, reviewed export and clean isolation",report["lifecycle"]["state"],flush=True)
                print("History export matched finalized cloud room",flush=True)
                public_ok="--ngrok" not in sys.argv or (public_joined and asset_verified)
                if not public_ok:
                    print("Public acceptance incomplete. Loopback is a separate result.",flush=True)
            browser.close()
        return public_ok, report["lifecycle"]["state"]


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
            try:
                public_ok, final_state=run()
            except Exception:
                for file in (Path(directory)/"live_meetings").glob("*.json"):
                    saved = json.loads(file.read_text(encoding="utf-8"))
                    print("Observation stages", [e['event'] for e in saved.get("events", [])][-18:],
                          "windows", len(saved.get("records", [])), flush=True)
                raise
            if "--stability" in sys.argv:
                assert final_state=="ended"
                return
            doc,=(Path(directory)/"live_meetings").glob("*.json")
            subprocess.run([sys.executable,"tests/guard_history_acceptance.py",doc.stem],cwd=ROOT,env=env,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=50,check=True)
            print("Fresh Studio process reopened the same isolated reports",flush=True)
            # Evaluate network delivery separately after the archive checks.
            report=json.loads(doc.read_text(encoding="utf-8"))
            video=report["records"]
            assert report["interval_seconds"]==15 and len(video)>=2
            assert all(v["received_samples"]>=24 and v["behaviour_samples"]>0 for v in video)
            # Keep the exports available for verification even if an upstream
            # revocation failed. Never call an unconfirmed shutdown a full pass.
            assert final_state=="ended"
            assert public_ok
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
