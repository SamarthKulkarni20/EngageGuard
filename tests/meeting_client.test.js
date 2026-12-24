// Exercise the shipped guest event handlers with a local SDK and DOM double.
// No network, media devices, credentials, or participant records are used.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname,'../meet/meet.js'),'utf8');
const flag = 'eg_observation_consent_v2';

function guest(options = {}) {
    const elements = new Map(), rooms = [], attributes = [], media = [], requests = [], intervals = [], winListeners = {}, revoked = [];
    let nowMs = 10000;
    let audioSamples = () => 0;
    let audioCtxs = [];
    let failAudioResume = !!options.failAudioResume;
    let micTrack = {readyState: 'live'};
    let camTrack = {readyState: 'live'};
    let pubMic = null;
    class Element {
        constructor(){this.value='';this.handlers={};this.children=[];this.hidden=false;this.textContent='';}
        addEventListener(name, cb){this.handlers[name]=cb;}
        append(...nodes){this.children.push(...nodes);}
        replaceChildren(){this.children=[];}
        remove(){}
        removeAttribute(){}
        load(){}
        insertBefore(){}
        querySelector(){return new Element();}
    }
    const el = id => {
        if (!elements.has(id)) elements.set(id,new Element());
        return elements.get(id);
    };
    el('meeting').hidden=true;
    el('connection').textContent='Offline';
    el('guard-threshold').value='-30';
    const document={getElementById:el,createElement:()=>new Element(),body:new Element(),hidden:false};
    class Room {
        constructor(){
            rooms.push(this);
            this.events={};
            this.remoteParticipants=new Map();
            this.name='local-test';
            this.localParticipant={
                identity:options.identity || 'P01', attributes:{},
                getTrackPublication:src=>src==='microphone'?pubMic:src==='camera'&&this.localParticipant.isCameraEnabled?{track:{mediaStreamTrack:camTrack,attach(){},detach(){}}}:null,
                setScreenShareEnabled:async on=>{media.push(['screen',on]);this.localParticipant.isScreenShareEnabled=on;},
                setAttributes:async fields=>{
                    attributes.push(fields[flag]);
                    if (options.failGrant && fields[flag]==='granted') throw Error('offline');
                    this.localParticipant.attributes=fields;
                },
                setCameraEnabled:async on=>{media.push(['camera',on]);this.localParticipant.isCameraEnabled=on;},
                setMicrophoneEnabled:async on=>{
                    media.push(['mic',on]);this.localParticipant.isMicrophoneEnabled=on;
                    pubMic = on ? {isMuted:false,track:{mediaStreamTrack:micTrack,attach(){},detach(){}}} : null;
                }
            };
        }
        on(k,cb){this.events[k]=cb;}
        async connect(){this.connected=true;}
        async disconnect(){this.connected=false;this.events.disconnected?.();}
    }
    class AudioContext {
        constructor(){this.state='running';this.closed=false;audioCtxs.push(this);}
        createAnalyser(){return {fftSize:64,getFloatTimeDomainData(buf){for(let i=0;i<buf.length;i++)buf[i]=audioSamples(i);}};}
        createMediaStreamSource(){return {connect(){}};}
        async resume(){if(options.resumeGate)await options.resumeGate;if(failAudioResume)throw Error('blocked');}
        async close(){this.closed=true;this.state='closed';}
    }
    const sdk={Room,RoomEvent:{Disconnected:'disconnected',Reconnecting:'reconnecting'},
        Track:{Source:{Camera:'camera', Microphone:'microphone'}}};
    let scrubbed=false;
    const context={document,window:{isSecureContext:true,LivekitClient:sdk,addEventListener(n,cb){winListeners[n]=cb;}},
        LivekitClient:sdk,history:{replaceState(){scrubbed=true;}},
        location:{hash:'#code=ABCD-EFGH-JKLM-NPQR',pathname:'/',search:''},
        AudioContext,MediaStream:class{constructor(t){this.t=t;}},Float32Array,
        performance:{now:()=>nowMs},
        URL:Object.assign(class extends URL{},{revokeObjectURL:u=>revoked.push(u),createObjectURL:()=>'blob:test'}),
        URLSearchParams,AbortSignal,AbortController,Date,setTimeout,clearTimeout,queueMicrotask,
        crypto:require('node:crypto').webcrypto,KeyboardEvent:class{},InputEvent:class{},
        setInterval:cb=>{intervals.push(cb);return intervals.length;},clearInterval(){},
        fetch:async (url,init)=>{
            requests.push({url,init});
            const data=JSON.parse(init.body);
            if(url==='./guard' && options.onGuard)return options.onGuard(data,init);
            const ok = url==='./guard' ? !options.guardFail : !options.noCode;
            return {ok,status:ok?(url==='./guard'?204:200):(options.httpStatus || 403),
                headers:{get:k=>k==='X-Guard-Session'?(options.noGuardKey?'':'guard-key-1'):k==='X-Guard-Ack'?data.id:k==='X-Guard-Revision'?String(data.revision):null},
                json:async()=>({url:'wss://demo.livekit.cloud',token:'local-test-token'})};
        }};
    if(options.noSensors){
        delete context.AudioContext;delete context.KeyboardEvent;delete context.InputEvent;
    }
    vm.runInNewContext(source,context);
    return {el,rooms,media,attributes,requests,scrubbed,document,winListeners,audioCtxs,revoked,
        setNow:v=>{nowMs=v;},setSamples:fn=>{audioSamples=fn;},
        muteTrack:v=>{micTrack.muted=v;},setMicTrack:t=>{micTrack=t;if(pubMic)pubMic.track.mediaStreamTrack=t;},
        tick:()=>{for(const cb of intervals)cb();},
        join:async()=>el('join-form').handlers.submit({preventDefault(){}})};
}

test('link scrubbed, no exchange before agreement, explicit grant and withdrawal',async()=>{
    const g=guest();
    assert.equal(g.scrubbed,true);
    await g.join();
    assert.equal(g.requests.length,0);
    g.el('adult').checked=true;
    await g.join();
    assert.equal(g.requests[0].url,'./join');
    assert.equal(g.el('connection').textContent,'Connected');
    assert.deepEqual(g.attributes,['denied']);
    assert.deepEqual(g.media,[]);
    await g.el('cam').onclick();
    assert.deepEqual(g.attributes,['denied']);
    await g.el('allow').onclick();
    assert.deepEqual(g.attributes,['denied','granted']);
    await g.el('withdraw').onclick();
    assert.deepEqual(g.attributes,['denied','granted','denied']);
    assert.deepEqual(g.media,[['camera',true],['camera',false]]);
    await g.rooms[0].disconnect();
    assert.equal(g.el('connection').textContent,'Offline');
    assert.equal(g.el('adult').checked,false);
    assert.equal(g.el('meeting').hidden,true);
});

test('invalid code cannot create a room or show a connection',async()=>{
    const g=guest({noCode:true});
    g.el('adult').checked=true;
    await g.join();
    assert.equal(g.rooms.length,0);
    assert.match(g.el('status').textContent,/invalid or already used/);
    assert.equal(g.el('join').disabled,false);
});

test('unconfirmed grant disconnects instead of claiming authorization',async()=>{
    const g=guest({failGrant:true});
    g.el('adult').checked=true;
    await g.join();
    await g.el('allow').onclick();
    assert.equal(g.rooms[0].connected,false);
    assert.equal(g.el('connection').textContent,'Offline');
    assert.equal(g.attributes.at(-1),'denied');
});

test('student can spotlight signed instructor, change feed and return to grid',async()=>{
    const g=guest();g.el('adult').checked=true;await g.join();
    const teacher={identity:'instructor',getTrackPublication:()=>null};
    g.rooms[0].remoteParticipants.set('instructor',teacher);
    g.el('focus').onclick();
    assert.equal(g.el('tiles').hidden,true);
    assert.equal(g.el('focus-message').textContent,'Instructor camera is off or unavailable');
    const track={attach(){},detach(){}};
    teacher.getTrackPublication=source=>source==='camera'?{track}:null;
    g.el('feed').value='camera';g.el('feed').onchange();
    assert.equal(g.el('focus-message').textContent,'Instructor camera');
    g.rooms[0].remoteParticipants.clear();
    g.el('feed').onchange();
    assert.equal(g.el('focus-message').textContent,'Waiting for the instructor');
    g.el('focus').onclick();
    assert.equal(g.el('tiles').hidden,false);
    await g.el('share').onclick();
    assert.equal(g.media.length,0);
});

test('instructor screen publishing toggles independently of observation',async()=>{
    const g=guest({identity:'instructor'});g.el('adult').checked=true;await g.join();
    await g.el('share').onclick();await g.el('share').onclick();
    assert.deepEqual(g.media,[['screen',true],['screen',false]]);
    assert.deepEqual(g.attributes,['denied']);
});

for (const [httpStatus, message] of [[409,/All student seats are assigned/],[410,/meeting has ended/]]) {
    test(`join failure ${httpStatus} is shown without connecting`,async()=>{
        const g=guest({noCode:true,httpStatus});
        g.el('adult').checked=true;
        await g.join();
        assert.match(g.el('status').textContent,message);
        assert.equal(g.rooms.length,0);
        assert.equal(g.el('join').disabled,false);
    });
}

test('guard keyboard counts require consent, opt-in, visible tab, non-repeat and omit content',async()=>{
    const g=guest();g.el('adult').checked=true;await g.join();
    // Before consent, key presses are ignored.
    g.el('guard-keys').checked=true;await g.el('guard-keys').onchange();
    g.winListeners.keydown({key:'a',repeat:false});
    g.setNow(16000);g.tick();
    assert.equal(g.requests.filter(r=>r.url==='./guard' && JSON.parse(r.init.body).id).length,0);
    // Grant consent and opt in.
    await g.el('allow').onclick();
    g.el('guard-keys').checked=true;await g.el('guard-keys').onchange();
    g.winListeners.keydown({key:'s',repeat:false});
    g.winListeners.keydown({key:'s',repeat:true}); // repeated ignored
    g.document.hidden=true;g.winListeners.keydown({key:'e',repeat:false}); // hidden ignored
    g.document.hidden=false;g.winListeners.keydown({key:'c',repeat:false});
    g.setNow(21000);g.tick();
    const sent=g.requests.filter(r=>r.url==='./guard' && JSON.parse(r.init.body).id);
    assert.equal(sent.length,1);
    const body=JSON.parse(sent[0].init.body);
    assert.match(body.id,/^[0-9a-f]{32}$/);
    assert.match(body.grant,/^[0-9a-f]{32}$/);
    assert.deepEqual(Object.keys(body).sort(),['grant','id','kind','revision','threshold','value']);
    assert.deepEqual([body.kind,body.value,body.threshold],['keyboard_count',2,0]);
    assert.ok(sent[0].init.signal);
});

test('guard sustained sound enforces 5s, resets on silence/NaN/gap/threshold change, and closes ended mic',async()=>{
    const g=guest();g.el('adult').checked=true;await g.join();
    await g.el('allow').onclick();
    await g.el('mic').onclick();
    g.el('guard-sound').checked=true;
    await g.el('guard-sound').onchange();
    const guardReqs=()=>g.requests.filter(r=>r.url==='./guard' && JSON.parse(r.init.body).id);
    // First tick initializes previousTick.
    g.setNow(10000);g.setSamples(()=>0.5);g.tick();
    // 4.75s sustained is still brief -> no warning.
    for(let t=10250;t<=14750;t+=250){g.setNow(t);g.tick();}
    assert.equal(guardReqs().length,0);
    // Silence resets interval.
    g.setSamples(()=>0);g.setNow(15000);g.tick();
    // NaN resets interval too.
    g.setSamples(()=>NaN);g.setNow(15250);g.tick();
    // Restart loud audio; suspension gap (>500ms) resets interval.
    g.setSamples(()=>0.5);
    for(let t=15500;t<=19000;t+=250){g.setNow(t);g.tick();}
    g.setNow(20000);g.tick(); // 1000ms gap
    assert.equal(guardReqs().length,0);
    // Full 5s consecutive above threshold sends one warning.
    for(let t=20250;t<=25250;t+=250){g.setNow(t);g.tick();}
    assert.equal(guardReqs().length,1);
    const body=JSON.parse(guardReqs()[0].init.body);
    assert.equal(body.kind,'sustained_sound');
    assert.equal(body.threshold,-30);
    assert.ok(body.value>=-30 && body.value<=0);
    // Ended mic track stops sound monitoring and closes AudioContext.
    g.setMicTrack({readyState:'ended'});
    await g.el('cam').onclick(); // triggers render -> syncGuard
    assert.equal(g.el('guard-sound').checked,false);
    assert.equal(g.audioCtxs[0].closed,true);
});

test('guard sound async resume race closes stale AudioContext cleanly',async()=>{
    let release;
    const gate=new Promise(r=>{release=r;});
    const g=guest({resumeGate:gate});g.el('adult').checked=true;await g.join();
    await g.el('allow').onclick();
    await g.el('mic').onclick();
    g.el('guard-sound').checked=true;
    const starting=g.el('guard-sound').onchange();
    // Withdraw opt-in before resume() completes.
    g.el('guard-sound').checked=false;
    await g.el('guard-sound').onchange();
    release();
    await starting;
    assert.equal(g.audioCtxs[0].closed,true);
    assert.equal(g.el('guard-sound').checked,false);
});

test('guard feedback clears on subsequent success after error',async()=>{
    const g=guest();g.el('adult').checked=true;await g.join();
    await g.el('allow').onclick();
    g.el('guard-feedback').textContent='old error';
    g.el('guard-keys').checked=true;await g.el('guard-keys').onchange();
    g.winListeners.keydown({key:'x',repeat:false});
    g.setNow(16000);g.tick();
    await new Promise(r=>setTimeout(r,10));
    assert.equal(g.el('guard-feedback').textContent,'');
});

const messages=g=>g.requests.filter(r=>r.url==='./guard').map(r=>JSON.parse(r.init.body));
const reports=g=>messages(g).filter(m=>m.id);
async function optedIn(options={}){
    const g=guest(options);
    g.el('adult').checked=true;
    await g.join();await g.el('allow').onclick();
    g.el('guard-keys').checked=true;
    await g.el('guard-keys').onchange();
    return g;
}
async function listening(options={}){
    const g=await optedIn(options);
    await g.el('mic').onclick();
    g.el('guard-sound').checked=true;
    await g.el('guard-sound').onchange();
    return g;
}

test('sensitive fields, local check and mobile input fallback never expose content or double count',async()=>{
    const g=await optedIn();
    const field={closest:()=>true};
    const unsafe={target:field,get key(){throw Error('key read');},get data(){throw Error('text read');}};
    g.winListeners.keydown(unsafe);
    g.winListeners.keydown({target:{isContentEditable:true}});
    const pad=g.el('key-pad').handlers;
    const edit={inputType:'insertText',cancelable:true,preventDefault(){},get data(){throw Error('text read');}};
    g.el('key-check').handlers.beforeinput(edit);
    pad.beforeinput(edit);pad.input(edit);
    await Promise.resolve();
    pad.input(edit); // soft keyboard with input only
    pad.beforeinput({cancelable:true,preventDefault(){},inputType:'insertFromPaste'});
    pad.input({inputType:'insertFromDrop'});
    pad.keydown({repeat:true});pad.beforeinput(edit);pad.keyup({});
    assert.match(g.el('key-total').textContent,/^2 /);
    assert.match(g.el('key-result').textContent,/1 local/);
    g.setNow(15500);g.tick();
    assert.equal(reports(g).length,1);
    assert.equal(reports(g)[0].value,2);
});

test('muted or replaced tracks, suspended context and hidden tab interrupt the level timer',async()=>{
    const g=await listening();
    g.setSamples(()=>.5);
    for(let i=0;i<12;i++){g.setNow(10000+i*250);g.tick();}
    assert.ok(g.el('sound-progress').value>2);
    g.audioCtxs[0].state='suspended';g.tick();
    assert.equal(g.el('sound-progress').value,0);
    assert.match(g.el('sound-status').textContent,/Temporarily unavailable/);
    g.audioCtxs[0].state='running';
    g.document.hidden=true;g.tick();
    g.document.hidden=false;
    for(let i=0;i<12;i++){g.setNow(13000+i*250);g.tick();}
    assert.equal(reports(g).length,0);
    g.muteTrack(true);g.tick();
    assert.match(g.el('sound-status').textContent,/muted/);
    assert.equal(g.el('sound-progress').value,0);
    g.muteTrack(false);g.tick();
    assert.match(g.el('sound-status').textContent,/Active/);
    g.setMicTrack({readyState:'live',muted:true});g.tick();
    assert.equal(g.audioCtxs[0].closed,true);
    assert.equal(g.el('guard-sound').checked,false);
    assert.equal(g.el('sound-progress').value,0);
});

test('silence, intermittent noise, threshold edits and near-boundary RMS',async()=>{
    const g=await listening();
    g.el('guard-threshold').value='-20';
    for(let i=0;i<30;i++){
        g.setSamples(()=>i%6===0?0:.4);
        g.setNow(10000+i*250);g.tick();
    }
    g.setSamples(()=>.09999);
    for(let i=0;i<=20;i++){g.setNow(17500+i*250);g.tick();}
    assert.equal(reports(g).length,0);
    g.setSamples(()=>.1); // Float32 rounds slightly above the -20 dBFS boundary
    for(let i=0;i<=20;i++){g.setNow(22750+i*250);g.tick();}
    assert.equal(reports(g).length,1);
    assert.equal(reports(g)[0].value,-20);
    assert.match(g.el('sound-reading').textContent,/-20.0 dBFS/);
    for(let i=1;i<=15;i++){g.setNow(27750+i*250);g.tick();}
    g.el('guard-threshold').value='-21';g.tick();
    for(let i=1;i<=15;i++){g.setNow(31500+i*250);g.tick();}
    assert.equal(reports(g).length,1);
    await g.el('withdraw').onclick();
    assert.equal(g.audioCtxs[0].closed,true);
    assert.equal(g.el('guard-controls').hidden,true);
});

test('unsupported media and microphone permission errors do not create activity',async()=>{
    const g=await optedIn({failAudioResume:true});
    g.el('guard-sound').checked=true;await g.el('guard-sound').onchange();
    assert.match(g.el('sound-status').textContent,/Awaiting permission/);
    await g.el('mic').onclick();await g.el('sound-resume').onclick();
    assert.match(g.el('sound-status').textContent,/Temporarily unavailable/);
    assert.equal(g.audioCtxs[0].closed,true);
    assert.equal(reports(g).length,0);
});

const received=data=>({ok:true,status:204,headers:{get:name=>name==='X-Guard-Ack'?data.id:String(data.revision)}});
test('missing acknowledgement retries the same id, withdrawal cancels later retries',async()=>{
    let count=0;
    const g=await optedIn({onGuard:data=>{
        if(!data.id || ++count===2)return received(data);
        return received({...data,id:'wrong'});
    }});
    g.winListeners.keydown({});g.setNow(15500);g.tick();
    await new Promise(resolve=>setTimeout(resolve,650));
    assert.equal(reports(g).length,2);
    assert.equal(reports(g)[0].id,reports(g)[1].id);
    assert.match(g.el('key-status').textContent,/Count delivered/);
    g.winListeners.keydown({});g.setNow(21000);g.tick();
    await g.el('withdraw').onclick();
    await new Promise(resolve=>setTimeout(resolve,600));
    assert.equal(reports(g).length,3);
    await g.el('allow').onclick();
    assert.equal(g.el('guard-keys').checked,false);
    assert.notEqual(messages(g).at(-1).grant,reports(g)[0].grant);
});

test('bounded retry exhaustion surfaces delivery failure and never invents activity',async()=>{
    const g=await optedIn({onGuard:data=>data.id?{ok:false,status:503}:received(data)});
    g.winListeners.keydown({});g.setNow(15500);g.tick();
    await new Promise(resolve=>setTimeout(resolve,1800));
    assert.equal(reports(g).length,3);
    assert.equal(new Set(reports(g).map(r=>r.id)).size,1);
    assert.match(g.el('key-status').textContent,/Delivery failed/);
    assert.ok(messages(g).some(m=>m.state==='delivery_failed'));
    await g.el('guard-keys').onchange();
    assert.equal(reports(g).length,3);
});

test('unsupported channels are visible and send only status, no activity',async()=>{
    const g=await listening({noSensors:true});
    assert.equal(g.el('key-status').textContent,'Unsupported');
    assert.match(g.el('sound-status').textContent,/Unsupported/);
    g.winListeners.keydown({});g.setNow(16000);g.tick();
    assert.equal(messages(g).filter(msg=>msg.state==='unsupported').length,2);
    assert.equal(reports(g).length,0);
});

test('a new room needs a new grant and opt-in after network interruption',async()=>{
    const g=await listening();
    g.winListeners.keydown({});
    g.rooms[0].events.reconnecting();
    assert.equal(g.el('guard-controls').hidden,true);
    assert.equal(g.audioCtxs[0].closed,true);
    await new Promise(resolve=>setTimeout(resolve,20));
    assert.equal(g.el('connection').textContent,'Offline');
    g.el('code').value='ABCD-EFGH-JKLM-NPQR';
    g.el('adult').checked=true;
    await g.join();await g.el('allow').onclick();
    assert.equal(g.el('guard-keys').checked,false);
    assert.equal(g.el('guard-sound').checked,false);
    g.setNow(22000);g.tick();
    assert.equal(reports(g).length,0);
});
