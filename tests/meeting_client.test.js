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
    let nowMs = 10000, wallOffset=0;
    const docEvents={};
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
    const document={getElementById:el,createElement:()=>new Element(),body:new Element(),hidden:false,addEventListener:(name,fn)=>{docEvents[name]=fn;}};
    class Room {
        constructor(config){
            this.config=config;
            rooms.push(this);
            this.events={};
            this.remoteParticipants=new Map();
            this.name='local-test';
            this.localParticipant={
                identity:options.identity || 'P01', sid:'original',attributes:{},
                getTrackPublication:src=>src==='microphone'?pubMic:src==='camera'&&this.localParticipant.isCameraEnabled?{track:{mediaStreamTrack:camTrack,attach(){},detach(){}}}:null,
                setScreenShareEnabled:async on=>{media.push(['screen',on]);this.localParticipant.isScreenShareEnabled=on;},
                setAttributes:async fields=>{
                    attributes.push(fields[flag]);
                    if (options.failGrant && fields[flag]==='granted') throw Error('offline');
                    this.localParticipant.attributes=fields;
                },
                setCameraEnabled:async (on,capture,publish)=>{
                    this.cameraOptions={capture,publish};
                    media.push(['camera',on]);this.localParticipant.isCameraEnabled=on;
                },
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
    const sdk={Room,RoomEvent:{Disconnected:'disconnected',Reconnecting:'reconnecting',SignalReconnecting:'signal',Reconnected:'reconnected'},
        Track:{Source:{Camera:'camera', Microphone:'microphone', ScreenShare:'screen'}}};
    let scrubbed=false;
    const context={document,window:{isSecureContext:true,LivekitClient:sdk,addEventListener(n,cb){winListeners[n]=cb;}},
        LivekitClient:sdk,history:{replaceState(){scrubbed=true;}},
        location:{hash:'#code=ABCD-EFGH-JKLM-NPQR',pathname:'/',search:''},
        AudioContext,MediaStream:class{constructor(t){this.t=t;}},Float32Array,
        performance:{now:()=>nowMs},
        URL:Object.assign(class extends URL{},{revokeObjectURL:u=>revoked.push(u),createObjectURL:()=>'blob:test'}),
        URLSearchParams,AbortSignal,AbortController,Date:class extends Date{static now(){return 1700000000000+nowMs+wallOffset;}},setTimeout,clearTimeout,queueMicrotask,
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
        visibility:hidden=>{document.hidden=hidden;docEvents.visibilitychange();},
        changeWall:v=>{wallOffset+=v;},setNow:v=>{nowMs=v;},setSamples:fn=>{audioSamples=fn;},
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
    await g.el('allow').onclick();await settle();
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

test('unconfirmed grant rolls back to denied without dropping a valid call',async()=>{
    const g=guest({failGrant:true});
    g.el('adult').checked=true;
    await g.join();
    await g.el('allow').onclick();await settle();
    assert.equal(g.rooms[0].connected,true);
    assert.equal(g.el('connection').textContent,'Connected');
    assert.equal(g.el('guard-controls').hidden,true);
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

test('guard keyboard counts require consent, visible tab, non-repeat and omit content',async()=>{
    const g=guest();g.el('adult').checked=true;await g.join();
    // Before consent, key presses are ignored.
    g.el('meeting').handlers.keydown({key:'a',repeat:false});
    g.setNow(16000);g.tick();
    assert.equal(g.requests.filter(r=>r.url==='./guard' && JSON.parse(r.init.body).id).length,0);
    // Grant unified permission.
    await g.el('allow').onclick();await settle();
    g.el('meeting').handlers.keydown({key:'s',repeat:false});
    g.el('meeting').handlers.keydown({key:'s',repeat:true}); // repeated ignored
    g.document.hidden=true;g.el('meeting').handlers.keydown({key:'e',repeat:false}); // hidden ignored
    g.document.hidden=false;g.el('meeting').handlers.keydown({key:'c',repeat:false});
    g.setNow(21000);g.tick();
    const sent=g.requests.filter(r=>r.url==='./guard' && JSON.parse(r.init.body).id);
    assert.equal(sent.length,1);
    const body=JSON.parse(sent[0].init.body);
    assert.match(body.id,/^[0-9a-f]{32}$/);
    assert.match(body.grant,/^[0-9a-f]{32}$/);
    assert.deepEqual(Object.keys(body).sort(),['edit_count','grant','id','kind','revision','threshold','value']);
    assert.equal(body.edit_count,0);
    assert.deepEqual([body.kind,body.value,body.threshold],['keyboard_count',2,0]);
    assert.ok(sent[0].init.signal);
});

test('guard sustained sound enforces 5s, resets on silence/NaN/gap/threshold change, and closes ended mic',async()=>{
    const g=guest();g.el('adult').checked=true;await g.join();
    await g.el('allow').onclick();await settle();
    await g.el('mic').onclick();await settle();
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
    assert.match(g.el('sound-status').textContent,/unavailable/);
    assert.equal(g.audioCtxs[0].closed,true);
});

test('guard sound async resume race closes stale AudioContext cleanly',async()=>{
    let release;
    const gate=new Promise(r=>{release=r;});
    const g=guest({resumeGate:gate});g.el('adult').checked=true;await g.join();
    await g.el('allow').onclick();await settle();
    await g.el('mic').onclick();await settle();
    await g.el('withdraw').onclick();
    release();
    await new Promise(r=>setImmediate(r));
    assert.equal(g.audioCtxs[0].closed,true);
    assert.equal(g.el('guard-controls').hidden,true);
});

test('guard feedback clears on subsequent success after error',async()=>{
    const g=guest();g.el('adult').checked=true;await g.join();
    await g.el('allow').onclick();await settle();
    g.el('guard-feedback').textContent='old error';
    g.el('meeting').handlers.keydown({key:'x',repeat:false});
    g.setNow(16000);g.tick();
    await new Promise(r=>setTimeout(r,10));
    assert.equal(g.el('guard-feedback').textContent,'');
});

const messages=g=>g.requests.filter(r=>r.url==='./guard').map(r=>JSON.parse(r.init.body));
const reports=g=>messages(g).filter(m=>m.id);
async function observing(options={}){
    const g=guest(options);
    g.el('adult').checked=true;
    await g.join();await g.el('allow').onclick();await settle();
    return g;
}
async function listening(options={}){
    const g=await observing(options);
    await g.el('mic').onclick();await settle();
    return g;
}

test('sensitive fields, local check and mobile input fallback never expose content or double count',async()=>{
    const g=await observing();
    const field={closest:()=>true};
    const unsafe={target:field,get key(){throw Error('key read');},get data(){throw Error('text read');}};
    g.el('meeting').handlers.keydown(unsafe);
    g.el('meeting').handlers.keydown({target:{isContentEditable:true}});
    const pad=g.el('key-pad').handlers;
    const edit={inputType:'insertText',cancelable:true,preventDefault(){},get data(){throw Error('text read');}};
    g.el('key-check').handlers.beforeinput(edit);g.el('key-check').handlers.input(edit);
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

test('pad pairs composing inputs and updates, with no access to text or clipboard',async()=>{
    const g=await observing();
    assert.equal(g.winListeners.keydown,undefined);
    const field=g.el('key-pad'), pad=field.handlers;
    Object.defineProperty(field,'value',{get(){throw Error('value read');},set(){}});
    const event=(inputType,isComposing=false)=>({inputType,isComposing,
        get key(){throw Error('key read');},get code(){throw Error('code read');},
        get data(){throw Error('text read');},get clipboardData(){throw Error('clipboard read');}});
    const edit=event('insertText');
    pad.keydown(edit);
    pad.beforeinput(edit);pad.input(edit);pad.keyup(edit);
    pad.beforeinput(edit); // proposal cancelled by another listener
    pad.input(event('insertReplacementText')); // direct autocorrection
    pad.beforeinput(event('deleteWordBackward'));pad.input({});
    pad.input(event('deleteContentForward'));
    pad.compositionstart(edit);
    for(let i=0;i<3;i++){
        const provisional=event('insertCompositionText',true);
        pad.beforeinput(provisional);pad.compositionupdate(provisional);pad.input(provisional);pad.keyup(edit);
    }
    assert.match(g.el('key-total').textContent,/^7 /);
    pad.compositionend(edit);
    pad.input(event('insertFromComposition'));
    pad.compositionstart(edit);
    pad.input(event('insertCompositionText',true));
    pad.input(event('insertText'));
    pad.compositionend(edit);
    pad.keydown(edit);pad.input(edit);pad.keyup(edit);
    pad.keydown({repeat:true});pad.input(edit);pad.keyup(edit);
    pad.input(event('insertFromPaste'));
    pad.input(event('deleteByCut'));
    let blocked=0;
    for(const action of ['paste','cut','drop','copy'])pad[action]({preventDefault(){blocked++;},
        get clipboardData(){throw Error('clipboard read');}});
    assert.equal(blocked,4);
    g.el('meeting').handlers.keydown(event());
    g.setNow(16000);g.tick();
    assert.equal(reports(g).length,1);
    assert.equal(reports(g)[0].value,12);
    assert.equal(reports(g)[0].edit_count,11);
});

test('withdrawal and regrant cannot carry over pending input or composition state',async()=>{
    const g=await observing(),pad=g.el('key-pad').handlers;
    const start=()=>{pad.compositionstart({});pad.input({isComposing:true,inputType:'insertCompositionText'});};
    start();pad.blur();pad.compositionend({});
    g.document.hidden=true;pad.input({inputType:'insertText'});g.document.hidden=false;
    pad.input({inputType:'insertText'});
    start();
    await g.el('withdraw').onclick();
    pad.compositionend({});pad.input({inputType:'insertReplacementText'});
    await g.el('allow').onclick();await settle();
    pad.compositionend({});g.setNow(16000);g.tick();
    assert.equal(reports(g).length,0);
    start();await g.el('withdraw').onclick();pad.compositionend({});
    assert.equal(g.el('key-pad').value,'');
    g.setNow(22000);g.tick();
    assert.equal(reports(g).length,0);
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
    g.setMicTrack({readyState:'live',muted:true});g.tick();await settle();
    assert.equal(g.audioCtxs[0].closed,true);
    assert.match(g.el('sound-status').textContent,/unavailable/);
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
    const g=await observing({failAudioResume:true});
    assert.match(g.el('sound-status').textContent,/microphone off/);
    await g.el('mic').onclick();await settle();await new Promise(r=>setImmediate(r));
    assert.match(g.el('sound-status').textContent,/Temporarily unavailable/);
    assert.equal(g.audioCtxs[0].closed,true);
    assert.equal(reports(g).length,0);
});

const received=data=>({ok:true,status:204,headers:{get:name=>name==='X-Guard-Ack'?data.id:String(data.revision)}});
test('missing acknowledgement retries the same id, withdrawal cancels later retries',async()=>{
    let count=0;
    const g=await observing({onGuard:data=>{
        if(!data.id || ++count===2)return received(data);
        return received({...data,id:'wrong'});
    }});
    g.el('meeting').handlers.keydown({});g.setNow(15500);g.tick();
    await new Promise(resolve=>setTimeout(resolve,650));
    assert.equal(reports(g).length,2);
    assert.equal(reports(g)[0].id,reports(g)[1].id);
    assert.match(g.el('key-status').textContent,/Count delivered/);
    g.el('meeting').handlers.keydown({});g.setNow(21000);g.tick();
    await g.el('withdraw').onclick();
    await new Promise(resolve=>setTimeout(resolve,600));
    assert.equal(reports(g).length,3);
    await g.el('allow').onclick();await settle();
    assert.match(g.el('key-status').textContent,/Active/);
    assert.notEqual(messages(g).at(-1).grant,reports(g)[0].grant);
});

test('bounded retry exhaustion surfaces delivery failure and never invents activity',async()=>{
    const g=await observing({onGuard:data=>data.id?{ok:false,status:503}:received(data)});
    g.el('meeting').handlers.keydown({});g.setNow(15500);g.tick();
    await new Promise(resolve=>setTimeout(resolve,1800));
    assert.equal(reports(g).length,3);
    assert.equal(new Set(reports(g).map(r=>r.id)).size,1);
    assert.match(g.el('key-status').textContent,/Delivery failed/);
    assert.ok(messages(g).some(m=>m.state==='delivery_failed'));
    g.tick();
    assert.equal(reports(g).length,3);
});

test('unsupported channels are visible and send only status, no activity',async()=>{
    const g=await listening({noSensors:true});
    assert.equal(g.el('key-status').textContent,'Unsupported');
    assert.match(g.el('sound-status').textContent,/Unsupported/);
    g.el('meeting').handlers.keydown({});g.setNow(16000);g.tick();
    assert.equal(messages(g).filter(msg=>msg.state==='unsupported').length,2);
    assert.equal(reports(g).length,0);
});

test('continuous composition reports before commit and never erases the focused pad',async()=>{
    const g=await observing(), field=g.el('key-pad'), pad=field.handlers;
    let writes=0;
    Object.defineProperty(field,'value',{get(){throw Error('text read');},set(){writes++;}});
    const e={inputType:'insertCompositionText',isComposing:true,get data(){throw Error('read');}};
    pad.focus();pad.compositionstart(e);
    for(let i=0;i<35;i++){
        pad.keydown({repeat:false});pad.beforeinput(e);
        if(i%2){pad.input(e);pad.compositionupdate(e);}
        else{pad.compositionupdate(e);pad.input(e);}
        pad.keyup({});
    }
    g.setNow(15100);g.tick();await settle();
    assert.equal(reports(g)[0].edit_count,35);
    pad.compositionupdate(e);pad.compositionupdate(e);
    pad.compositionend(e);
    pad.input({inputType:'insertFromComposition'});
    // Rapid plain insertions, corrections and repeated deletions must survive.
    for(let i=0;i<50;i++)pad.input({inputType:'insertText'});
    pad.input({inputType:'insertReplacementText'});
    pad.keydown({repeat:true});pad.input({inputType:'deleteContentBackward'});
    g.setNow(20200);g.tick();await settle();
    assert.equal(reports(g)[1].edit_count,54);
    assert.equal(writes,0);
    pad.blur();assert.equal(writes,1);
});

test('signal and media recovery share a bounded retry budget and preserve the current grant',async()=>{
    const g=await listening(),r=g.rooms[0],grant=messages(g)[0].grant;
    const retry=r.config.reconnectPolicy.nextRetryDelayInMs;
    assert.equal(retry({retryCount:0,elapsedMs:0}),250);
    assert.equal(retry({retryCount:20,elapsedMs:4000}),null);
    assert.equal(retry({retryCount:10,elapsedMs:74000}),null);
    r.events.signal();r.events.reconnecting();
    assert.equal(g.el('connection').textContent,'Reconnecting…');
    assert.equal(g.el('meeting').hidden,false);
    g.tick();await r.events.reconnected();
    assert.equal(g.el('connection').textContent,'Connected');
    assert.equal(g.rooms.length,1);
    assert.equal(g.requests.filter(a=>a.url==='./join').length,1);
    assert.equal(messages(g).at(-1).grant,grant);
    assert.deepEqual(g.attributes,['denied','granted']);
    assert.equal(g.audioCtxs[0].closed,false);
});

test('withdrawal during a signal outage stops immediately and is reconciled before any reporting',async()=>{
    const g=await listening(),r=g.rooms[0];
    await g.el('cam').onclick();
    g.el('key-pad').handlers.input({inputType:'insertText'});
    r.events.signal();await g.el('withdraw').onclick();
    assert.equal(g.el('guard-controls').hidden,true);
    assert.equal(g.audioCtxs[0].closed,true);
    g.setNow(57000);g.tick();
    await r.events.reconnected();g.tick();
    assert.equal(g.el('connection').textContent,'Connected');
    assert.equal(r.localParticipant.attributes[flag],'denied');
    assert.equal(r.localParticipant.isCameraEnabled,false);
    assert.equal(reports(g).length,0);
    r.events.reconnecting();await r.events.reconnected();
    assert.equal(g.el('guard-controls').hidden,true);
    assert.equal(g.attributes.filter(a=>a==='granted').length,1);
});

test('a replacement participant or changed generation cannot silently resume observation',async()=>{
    for(const replaced of [false,true]){
        const g=await observing(), r=g.rooms[0];
        r.events.reconnecting();
        if(replaced)r.localParticipant.sid='another';
        else r.localParticipant.attributes.eg_observation_generation='changed';
        await r.events.reconnected();
        assert.equal(g.el('meeting').hidden,false);
        assert.equal(g.el('guard-controls').hidden,true);
        assert.equal(r.localParticipant.attributes[flag],'denied');
    }
});

test('a camera shutdown error cannot undo a confirmed denial or log the participant out',async()=>{
    const g=await observing(),r=g.rooms[0];
    await g.el('cam').onclick();
    let stopped=0;
    r.localParticipant.getTrackPublication('camera').track.mediaStreamTrack.stop=()=>stopped++;
    r.localParticipant.setCameraEnabled=async()=>{throw Error('device gone');};
    await g.el('withdraw').onclick();
    assert.equal(stopped,1);
    assert.equal(r.localParticipant.attributes[flag],'denied');
    assert.equal(g.el('guard-controls').hidden,true);
    assert.equal(g.el('connection').textContent,'Connected');
    assert.match(g.el('status').textContent,/Check the camera/);
});

test('an interrupted grant cannot become permission after the denial was confirmed',async()=>{
    const g=guest();g.el('adult').checked=true;await g.join();
    const r=g.rooms[0],p=r.localParticipant,update=p.setAttributes;
    let unblock;
    p.setAttributes=async fields=>{
        if(fields[flag]==='granted')await new Promise(resolve=>{unblock=resolve;});
        await update(fields);
    };
    const action=g.el('allow').onclick();
    r.events.signal();await r.events.reconnected();
    unblock();await action;
    assert.equal(g.el('connection').textContent,'Connected');
    assert.equal(g.el('guard-controls').hidden,true);
    assert.equal(p.attributes[flag],'denied');
    assert.equal(reports(g).length,0);
});

test('unconfirmed denial still fails closed',async()=>{
    const g=await observing(),r=g.rooms[0];
    r.localParticipant.setAttributes=async()=>{throw Error('failed denial');};
    await g.el('withdraw').onclick();
    assert.equal(g.el('connection').textContent,'Offline');
    assert.equal(g.el('guard-controls').hidden,true);
    assert.equal(r.connected,false);
});

test('leave, termination and stale room callbacks cannot trigger a rejoin or disrupt another call',async()=>{
    const g=await observing(),r=g.rooms[0];
    r.events.reconnecting();g.el('leave').onclick();await settle();
    assert.equal(g.el('meeting').hidden,true);
    assert.match(g.el('status').textContent,/You left/);
    g.el('code').value='ABCD-EFGH-JKLM-NPQR';
    g.el('adult').checked=true;
    await g.join();
    await r.events.reconnected();r.events.disconnected();
    assert.equal(g.el('connection').textContent,'Connected');
    assert.equal(g.el('guard-controls').hidden,true);
    g.rooms[1].events.signal();g.rooms[1].events.disconnected('ROOM_DELETED');
    await g.rooms[1].events.reconnected();
    assert.equal(g.el('meeting').hidden,true);
    assert.match(g.el('status').textContent,/meeting has ended/);
    assert.equal(g.rooms.length,2);
});

test('auto view follows a new instructor presentation and respects manual grid and camera choices',async()=>{
    const g=guest();
    g.el('adult').checked=true;
    await g.join();
    const video=()=>({attach(){},detach(){}});
    const camera=video();
    let share=video();
    const instructor={identity:'instructor',getTrackPublication:src=>
        src==='screen'?{track:share}:src==='camera'?{track:camera}:null};
    g.rooms[0].remoteParticipants.set('instructor',instructor);
    g.el('feed').value='auto';
    g.el('feed').onchange();
    assert.equal(g.el('focus-message').textContent,'Instructor presentation');
    assert.equal(g.el('tiles').hidden,true);
    g.el('focus').onclick();
    g.el('feed').onchange();
    assert.equal(g.el('tiles').hidden,false);
    g.el('focus').onclick();
    g.el('feed').value='camera';
    share=video();
    g.el('feed').onchange();
    assert.equal(g.el('focus-message').textContent,'Instructor camera');
    assert.equal(g.el('share').hidden,true);
});

test('granted observation waits for camera and requests a single student video layer',async()=>{
    const g=guest();
    g.el('adult').checked=true;
    await g.join();
    await g.el('allow').onclick();await settle();
    assert.match(g.el('status').textContent,/Turn on your camera/);
    assert.deepEqual(g.media,[]);
    await g.el('cam').onclick();
    const {capture,publish}=g.rooms[0].cameraOptions;
    assert.equal(capture.resolution.width,640);
    assert.equal(capture.resolution.height,360);
    assert.equal(capture.resolution.frameRate,15);
    assert.equal(publish.simulcast,false);
    await g.el('withdraw').onclick();
    assert.deepEqual(g.media,[['camera',true],['camera',false]]);
});

const settle=()=>new Promise(resolve=>setImmediate(resolve));
const changes=g=>reports(g).filter(e=>e.kind==='page_visibility');

test('single permission enables every available channel and never enables devices',async()=>{
    const g=await observing();
    assert.deepEqual(g.media,[]);
    assert.match(g.el('key-status').textContent,/Active/);
    assert.match(g.el('visibility-status').textContent,/Active/);
    assert.match(g.el('sound-status').textContent,/unavailable/);
    await g.el('mic').onclick();await settle();
    assert.match(g.el('sound-status').textContent,/Active/);
    g.setMicTrack({readyState:'live'});await g.el('cam').onclick();await settle();
    assert.equal(g.audioCtxs[0].closed,true);
    assert.equal(g.audioCtxs.length,2);
    assert.match(g.el('sound-status').textContent,/Active/);
    await g.el('withdraw').onclick();
    assert.equal(g.audioCtxs[1].closed,true);
    assert.equal(g.el('guard-controls').hidden,true);
});

test('page transitions pair correctly, sustain once, exclude timer duplicates and preserve clock gaps',async()=>{
    const g=await observing();
    g.visibility(true);g.visibility(true);
    g.setNow(39999);g.tick();await settle();
    assert.deepEqual(changes(g).map(e=>e.action),['hidden']);
    g.setNow(40000);g.tick();g.tick();await settle();
    g.setNow(44800);g.visibility(false);g.visibility(false);await settle();
    const [hide,warn,back]=changes(g);
    assert.deepEqual(changes(g).map(e=>e.action),['hidden','sustained_absence','returned']);
    assert.equal(warn.threshold,30);assert.equal(warn.duration_ms,30000);
    assert.equal(back.duration_ms,34800);assert.equal(back.absence_id,hide.id);
    assert.equal(warn.absence_id,hide.id);
    assert.deepEqual(Object.keys(back).sort(),['absence_id','action','duration_ms','grant','id','kind','observed_ms','revision','threshold']);
    g.visibility(true);g.changeWall(60000);g.setNow(44900);g.visibility(false);await settle();
    assert.equal(changes(g).at(-1).duration_ms,null);
    assert.equal(changes(g).length,5);
});

test('suspended timer checks threshold at return, never spans permission changes',async()=>{
    const g=await observing();
    const setting=g.el('absence-threshold');
    setting.value='2';setting.handlers.change();
    g.visibility(true);g.setNow(12600);g.visibility(false);await settle();
    assert.deepEqual(changes(g).map(e=>e.duration_ms),[null,2600,2600]);
    assert.equal(changes(g)[1].threshold,2);
    g.visibility(true);await settle();
    await g.el('withdraw').onclick();
    g.setNow(60000);g.tick();g.visibility(false);
    await g.el('allow').onclick();await settle();
    assert.equal(changes(g).length,4);
    assert.equal(setting.value,'30');
});

test('visibility delivery retains order and identity across failed receipts and drops pending work at withdrawal',async()=>{
    let offline=true;
    const g=await observing({onGuard:e=>offline && e.id?{ok:false,status:409}:received(e)});
    g.visibility(true);await settle();g.setNow(10600);g.visibility(false);await settle();
    assert.ok(changes(g).every(e=>e.action==='hidden'));
    offline=false;g.winListeners.online();await settle();
    assert.equal(changes(g).at(-1).action,'returned');
    assert.equal(new Set(changes(g).map(e=>e.id)).size,2);
    offline=true;g.visibility(true);await settle();
    const count=reports(g).length;
    await g.el('withdraw').onclick();g.visibility(false);
    offline=false;g.winListeners.online();g.tick();await settle();
    assert.equal(reports(g).length,count);
});
