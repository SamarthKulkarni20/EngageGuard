"""Real Chromium sensors with generated tracks and a simulated room/HTTP receiver."""
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]/"meet"
SDK = """
class Room {
    constructor(){
        this.remoteParticipants=new Map();this.events={};
        const canvas=document.createElement('canvas');
        canvas.width=160;canvas.height=120;
        const ctx=canvas.getContext('2d');
        setInterval(()=>ctx.fillRect(0,0,160,120),60);
        const video=canvas.captureStream(15).getVideoTracks()[0];
        const audio=new AudioContext();
        const dest=audio.createMediaStreamDestination();
        const oscillator=audio.createOscillator(),gain=audio.createGain();gain.gain.value=0;
        oscillator.connect(gain).connect(dest);oscillator.start();
        window.tone=level=>gain.gain.value=level;
        const wrap=mediaStreamTrack=>({mediaStreamTrack,attach(){},detach(){}});
        this.localParticipant={identity:'P01',attributes:{},isCameraEnabled:true,isMicrophoneEnabled:true,
            getTrackPublication:s=>({track:wrap(s==='camera'?video:dest.stream.getAudioTracks()[0])}),
            setAttributes:async function(fields){Object.assign(this.attributes,fields);await audio.resume();},
            setCameraEnabled:async function(on){this.isCameraEnabled=on;}};
    }
    on(event,cb){this.events[event]=cb;} async connect(){} async disconnect(){this.events.disconnected?.();}
}
window.LivekitClient={Room,RoomEvent:{SignalReconnecting:'interrupted',Reconnected:'resumed',Disconnected:'disconnected'},Track:{Source:{Camera:'camera',Microphone:'microphone'}}};
"""
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="chrome",headless=True,args=["--autoplay-policy=no-user-gesture-required"])
    page=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
    page.set_default_timeout(12000)
    events=[]
    def route(req):
        name=urlsplit(req.request.url).path.split("/")[-1]
        if "cdn.jsdelivr" in req.request.url:
            req.fulfill(body=SDK,content_type="application/javascript")
        elif name=="join":
            req.fulfill(json={"url":"wss://example.livekit.cloud","token":"fixture"},headers={"X-Guard-Session":"test"})
        elif name=="guard":
            data=req.request.post_data_json
            if "id" in data:
                events.append(data)
            req.fulfill(status=204,headers={"X-Guard-Ack":data.get("id",""),"X-Guard-Revision":str(data["revision"])})
        else:
            req.fulfill(path=str(ROOT/(name or "index.html")))
    page.route("**/*",route)
    page.goto("http://127.0.0.1:8765/#code=ABCD-EFGH-JKLM-NPQR")
    page.locator("#adult").check()
    page.locator("#join").click()
    page.locator("#meeting").wait_for()
    assert page.locator("#guard-controls").is_hidden()
    page.locator("#permission-shortcut").click()
    page.locator("#allow").click()
    page.locator("#guard-controls summary").click()
    page.locator("#key-check").focus()
    page.keyboard.insert_text("a")
    assert "1 local" in page.locator("#key-result").inner_text()
    assert page.locator("#guard-keys,#guard-sound").count()==0
    assert page.locator("#absence-threshold").input_value()=="30"
    page.locator("#permission-shortcut").focus()
    page.keyboard.press("Shift")
    pad=page.locator("#key-pad")
    pad.tap()
    def total():
        return int(page.locator("#key-total").inner_text().split()[0])-1
    # Synthetic test input only. Check that native browser editing survives
    # timer-driven render calls. Observe focus and emptiness without reading text.
    page.keyboard.type("abcdef",delay=20)
    assert total()==6
    page.wait_for_timeout(1650)
    assert pad.evaluate("p=>document.activeElement===p && !p.matches(':placeholder-shown')")
    page.keyboard.type("12345")
    assert total()==11
    page.keyboard.type("abc123"*5)
    assert total()==41
    page.keyboard.press("Backspace")
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("Delete")
    page.keyboard.press("Enter")
    assert total()==43 and page.locator("#meeting").is_visible()
    # Chromium IME keeps a composition open across multiple updates.
    cdp=page.context.new_cdp_session(page)
    for i,value in enumerate(("a","ab","abc"),1):
        cdp.send("Input.imeSetComposition",dict(text=value,selectionStart=len(value),selectionEnd=len(value)))
        assert total()==43+i, total()
    cdp.send("Input.insertText",dict(text="abc"))
    after_commit=total()
    assert after_commit in (46,47), after_commit
    pad.evaluate("""p=>{
        for(const type of ['beforeinput','input']){
            p.dispatchEvent(new InputEvent(type,{inputType:'insertReplacementText',data:'fixture',bubbles:true}));
        }
    }""")
    assert total()==after_commit+1
    page.keyboard.insert_text("fixture")
    assert total()==after_commit+2
    edits=total()
    assert "Keydowns 1" in page.locator("#key-total").inner_text()
    assert pad.evaluate("p=>document.activeElement===p && !p.matches(':placeholder-shown')")
    page.locator("#guard-threshold").focus()
    assert pad.evaluate("p=>p.matches(':placeholder-shown')")
    page.evaluate("document.body.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true}))")
    page.locator("#guard-threshold").fill("-30")
    page.locator("#sound-status").filter(has_text="Active").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#clip-record").click()
    page.wait_for_timeout(600)
    assert page.locator("#sound-progress").evaluate("p=>p.value")==0
    page.evaluate("tone(.3)")
    page.wait_for_timeout(1650)
    assert page.locator("#sound-progress").evaluate("p=>p.value")>0
    page.evaluate("tone(0)")
    page.wait_for_timeout(900)
    assert page.locator("#sound-progress").evaluate("p=>p.value")==0
    assert not any(e["kind"]=="sustained_sound" for e in events)
    page.evaluate("tone(.3)")
    page.wait_for_timeout(6600)
    assert "Warning delivered" in page.locator("#sound-status").inner_text()
    page.locator("#clip-stop").click()
    page.locator("#clip-preview").wait_for()
    page.locator("#clip-preview").evaluate("(v)=>v.play()")
    page.wait_for_function("document.querySelector('#clip-preview').currentTime>0")
    counts=[e for e in events if e["kind"]=="keyboard_count"]
    assert sum(e["value"] for e in counts)==edits+1 and sum(e["edit_count"] for e in counts)==edits
    assert all(set(e)=={"kind","value","threshold","id","revision","grant","edit_count"} for e in counts)
    assert "fixture" not in str(events)
    assert sum(e["kind"]=="sustained_sound" for e in events)==1
    # Headless Chromium does not hide background tabs consistently. Drive the
    # browser visibility property and event while testing real timers and fetch.
    page.locator("#absence-threshold").fill("1")
    page.locator("#absence-threshold").blur()
    page.evaluate("""() => {
        window.changeVisibility = hidden => {
            Object.defineProperty(document,'hidden',{value:hidden,configurable:true});
            document.dispatchEvent(new Event('visibilitychange'));
        };
        changeVisibility(true);
    }""")
    page.wait_for_timeout(1500)
    page.evaluate("changeVisibility(false)")
    page.wait_for_timeout(500)
    visibility=[e for e in events if e['kind']=='page_visibility']
    assert [e['action'] for e in visibility]==['hidden','sustained_absence','returned']
    assert len({e['absence_id'] for e in visibility})==1 and visibility[-1]['duration_ms']>=1000
    if "--stability" in sys.argv:
        start=time.monotonic()
        page.evaluate("tone(0)")
        page.locator("#absence-threshold").fill("30")
        page.locator("#absence-threshold").blur()
        page.evaluate("changeVisibility(true)")
        cdp.send("Page.setWebLifecycleState",{"state":"frozen"})
        time.sleep(42)
        cdp.send("Page.setWebLifecycleState",{"state":"active"})
        page.evaluate("changeVisibility(false)")
        page.wait_for_timeout(1500)
        returned=[e for e in events if e.get('action')=='returned']
        assert len(returned)==2 and returned[-1]['duration_ms']>=40000
        print("Frozen Chromium returned after",returned[-1]["duration_ms"],"ms",flush=True)
        for target in range(60,601,60):
            remaining=start+target-time.monotonic()
            if remaining>0:page.wait_for_timeout(int(remaining*1000)+100)
            assert page.locator("#meeting").is_visible()
            assert page.evaluate("!!guardAllowed()")
            if target in (60,300):
                page.context.set_offline(True)
                page.evaluate("room.events.interrupted()")
                assert page.locator("#connection").inner_text().startswith("Reconnecting")
                page.wait_for_timeout(5500)
                page.context.set_offline(False)
                page.evaluate("room.events.resumed()")
                assert page.locator("#connection").inner_text()=="Connected"
            print("Isolated Chromium elapsed seconds",round(time.monotonic()-start,1),flush=True)
        assert time.monotonic()-start>=600
        page.evaluate("room.events.interrupted()")
    page.locator("#withdraw").click()
    if "--stability" in sys.argv:
        page.evaluate("room.events.resumed()")
        assert page.evaluate("!guardAllowed() && !permissionOf(room.localParticipant)")
    page.locator("#clip-preview").wait_for(state="hidden")
    before=len(events)
    page.evaluate("changeVisibility(true);changeVisibility(false)")
    page.keyboard.press("Shift")
    page.wait_for_timeout(5500)
    assert len(events)==before
    browser.close()
    print("Browser camera replay, sound, edit count",edits,"one keydown, simulated visibility and withdrawal passed.")
