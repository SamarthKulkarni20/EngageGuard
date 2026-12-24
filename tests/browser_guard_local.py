"""Real Chromium sensors with generated tracks and a simulated room/HTTP receiver."""
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]/"meet"
SDK = """
class Room {
    constructor(){
        this.remoteParticipants=new Map();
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
    on(){} async connect(){} async disconnect(){}
}
window.LivekitClient={Room,RoomEvent:{},Track:{Source:{Camera:'camera',Microphone:'microphone'}}};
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
    page.locator("#allow").click()
    page.locator("#guard-controls summary").click()
    page.locator("#key-check").focus()
    page.keyboard.insert_text("a")
    assert "1 local" in page.locator("#key-result").inner_text()
    page.locator("#guard-keys").check()
    page.keyboard.press("Shift")
    page.locator("#key-pad").focus()
    page.keyboard.insert_text("z")
    assert not page.locator("#key-pad").input_value()
    page.locator("#guard-threshold").fill("-30")
    page.locator("#guard-sound").check()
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
    assert [e["value"] for e in events if e["kind"]=="keyboard_count"]==[2]
    assert sum(e["kind"]=="sustained_sound" for e in events)==1
    page.locator("#withdraw").click()
    page.locator("#clip-preview").wait_for(state="hidden")
    before=len(events)
    page.keyboard.press("Shift")
    page.wait_for_timeout(5500)
    assert len(events)==before
    browser.close()
    print("Synthetic browser camera replay, sound warning, keyboard count and withdrawal passed.")
