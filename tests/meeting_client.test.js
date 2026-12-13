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
    const elements = new Map(), rooms = [], attributes = [], media = [], requests = [];
    class Element {
        constructor(){this.value='';this.handlers={};this.children=[];this.hidden=false;}
        addEventListener(name, cb){this.handlers[name]=cb;}
        append(...nodes){this.children.push(...nodes);}
        replaceChildren(){this.children=[];}
        remove(){}
        insertBefore(){}
        querySelector(){return new Element();}
    }
    const el = id => {
        if (!elements.has(id)) elements.set(id,new Element());
        return elements.get(id);
    };
    el('meeting').hidden=true;
    el('connection').textContent='Offline';
    const document={getElementById:el,createElement:()=>new Element(),body:new Element()};
    class Room {
        constructor(){
            rooms.push(this);
            this.events={};
            this.remoteParticipants=new Map();
            this.name='local-test';
            this.localParticipant={
                identity:options.identity || 'P01', attributes:{}, getTrackPublication(){},
                setScreenShareEnabled:async on=>{media.push(['screen',on]);this.localParticipant.isScreenShareEnabled=on;},
                setAttributes:async fields=>{
                    attributes.push(fields[flag]);
                    if (options.failGrant && fields[flag]==='granted') throw Error('offline');
                    this.localParticipant.attributes=fields;
                },
                setCameraEnabled:async on=>{media.push(['camera',on]);this.localParticipant.isCameraEnabled=on;},
                setMicrophoneEnabled:async on=>{media.push(['mic',on]);this.localParticipant.isMicrophoneEnabled=on;}
            };
        }
        on(k,cb){this.events[k]=cb;}
        async connect(){this.connected=true;}
        async disconnect(){this.connected=false;this.events.disconnected?.();}
    }
    const sdk={Room,RoomEvent:{Disconnected:'disconnected',Reconnecting:'reconnecting'},
        Track:{Source:{Camera:'camera', Microphone:'microphone'}}};
    let scrubbed=false;
    const context={document,window:{isSecureContext:true,LivekitClient:sdk,addEventListener(){}},
        LivekitClient:sdk,history:{replaceState(){scrubbed=true;}},
        location:{hash:'#code=ABCD-EFGH-JKLM-NPQR',pathname:'/',search:''},
        URL,URLSearchParams,AbortSignal,Date,setTimeout,clearTimeout,setInterval:()=>1,clearInterval(){},
        fetch:async (url,init)=>{ requests.push({url,init});return {ok:!options.noCode,status:options.httpStatus || 403,
            json:async()=>({url:'wss://demo.livekit.cloud',token:'local-test-token'})}; }};
    vm.runInNewContext(source,context);
    return {el,rooms,media,attributes,requests,scrubbed,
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
