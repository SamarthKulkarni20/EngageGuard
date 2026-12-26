'use strict';
const $=id=>document.getElementById(id), flag='eg_observation_consent_v2';
let guardKey="", keyCount=0, audioContext=null, meter=null, soundTrack=null, loudSince=null, lastCount=0, lastSound=-5000;
let room=null,busy=false,ending=false,pending=null,refreshTimer=null; const tiles=new Map(), attachments=new Map();
let messageTimer;
function status(text){
    clearTimeout(messageTimer);
    $('status').textContent=text;
    if (room && text && !reconnecting()) messageTimer=setTimeout(()=>{$('status').textContent='';},6000);
}
function validUrl(s){try{const u=new URL(s);return u.protocol==='wss:'&&u.hostname.endsWith('.livekit.cloud')&&!u.username&&!u.password&&!u.search&&!u.hash&&(u.pathname==='/'||u.pathname==='');}catch{return false;}}
// Remove private invitation material before the first network action.
const invite = new URLSearchParams(location.hash.slice(1));
let direct = null;
if (invite.has('code') || invite.has('url') || invite.has('token')) {
    history.replaceState(null, '', location.pathname + location.search);
    if (invite.has('code')) {
        $('code').value = invite.get('code');
    } else {
        direct = {url: invite.get('url'), token: invite.get('token')};
    }
    invite.delete('code'); invite.delete('url'); invite.delete('token');
}

let linked = !!$('code').value;
$('change-code').onclick = () => {
    linked = false;
    $('code').value = '';
    direct = null;
    showLobby();
    $('code').focus();
};
function showLobby() {
    const manual = $('manual').open;
    $('code-label').hidden = manual || !!direct || linked;
    $('change-code').hidden = !(linked || direct);
    $('code').required = !manual && !direct;
    $('url').required = $('token').required = manual;
    $('manual').hidden = !!direct || !!$('code').value || linked;
    $('join-hint').textContent = direct ? 'Your private invitation is ready.' :
        manual ? 'Use only the participant token supplied by your host.' :
        linked ? 'Invitation received.' : $('code').value ? 'Check your meeting code before joining.' :
        'Enter the meeting code or open the shared student invitation.';
    $('join-form').append($('status'));
}
$('manual').addEventListener('toggle', showLobby);
$('code').addEventListener('input', showLobby);
showLobby();

async function getAccess() {
    if (direct) return direct;
    if ($('manual').open) return {url:$('url').value.trim(), token:$('token').value.trim()};
    let code = $('code').value.trim();
    if (/^https?:\/\//i.test(code)) {
        try {
            const link = new URL(code);
            code = new URLSearchParams(link.hash.slice(1)).get('code') || '';
        } catch {
            throw new Error('format');
        }
    }
    if (!/^[A-Z2-9]{16}$/i.test(code.replace(/[- ]/g, ''))) {
        throw new Error('format');
    }
    const response = await fetch('./join', {
        method:'POST', credentials:'omit', cache:'no-store', redirect:'error',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({code,name:($('display-name').value || '').trim()}),
        signal:AbortSignal.timeout(10000)
    });
    if (!response.ok) throw new Error(response.status === 403 ? 'code' : response.status === 409 ? 'full' : response.status === 410 ? 'ended' : 'offline');
    guardKey=response.headers?.get("X-Guard-Session") || "";
    return response.json();
}
let focused = false;
let focusTrack = null;
let sharedTrack = null;
function resetVideo() {
    if (focusTrack) focusTrack.detach($('focus-video'));
    focusTrack = null;
    $('focus-video').hidden = true;
}
function renderView() {
    const host = participants().find(p => p.identity === 'instructor');
    const mine = room?.localParticipant?.identity === 'instructor';
    const publication=host?.getTrackPublication(LivekitClient.Track.Source.ScreenShare);
    const nextShare=publication?.isMuted?null:publication?.track;
    if (nextShare && nextShare!==sharedTrack && !mine && $('feed').value!=='camera') focused=true;
    sharedTrack=nextShare;
    $('share').hidden = !mine;
    $('share').disabled = busy || ending || !globalThis.navigator?.mediaDevices?.getDisplayMedia;
    $('share').textContent = room?.localParticipant?.isScreenShareEnabled ? 'Stop sharing' : 'Share screen';
    $('focus').textContent = focused ? 'Return to grid' : 'Focus on instructor';
    $('focus').setAttribute?.('aria-pressed', String(focused));
    $('meeting').classList?.toggle('focused', focused);
    $('tiles').hidden = focused;
    $('spotlight').hidden = $('feed').hidden = !focused;
    if (!focused) {resetVideo();return;}
    const src = LivekitClient.Track.Source;
    const screen = publication;
    const camera = host?.getTrackPublication(src.Camera);
    const useScreen = $('feed').value !== 'camera' && screen?.track && !screen.isMuted;
    const track = useScreen ? screen.track : camera?.isMuted ? null : camera?.track;
    if (track !== focusTrack) {
        resetVideo();
        if (track) {track.attach($('focus-video'));focusTrack=track;$('focus-video').hidden=false;}
    }
    $('focus-message').textContent = !host ? 'Waiting for the instructor' : track ? (useScreen?'Instructor presentation':'Instructor camera') : 'Instructor camera is off or unavailable';
}
$('focus').onclick = () => {if(room){focused=!focused;renderView();}};
$('feed').onchange = () => {if(room)renderView();};
$('share').onclick = () => action(async p=>{
    if(p.identity !== 'instructor') return;
    await p.setScreenShareEnabled(!p.isScreenShareEnabled,{audio:false});
},'Screen sharing could not start. Check browser support and permission.');
function participants(){return room?[room.localParticipant,...room.remoteParticipants.values()].filter(p=>p.identity!=='engageguard-observer'):[];}
function tileFor(p){let t=tiles.get(p.identity);if(t)return t;const el=document.createElement('div');el.className='tile';const avatar=document.createElement('div');avatar.className='avatar';avatar.textContent=p.name?p.name.trim().split(/\s+/).slice(0,2).map(s=>s[0]).join('').toUpperCase():p.identity==='instructor'?'IN':p.identity.slice(0,3).toUpperCase();const video=document.createElement('video');video.autoplay=true;video.playsInline=true;video.muted=true;video.hidden=true;const tag=document.createElement('span');tag.className='tag';const state=document.createElement('span');state.className='state';el.append(avatar,video,tag,state);$('tiles').append(el);t={el,video,tag,state,track:null};tiles.set(p.identity,t);return t;}
function detachVideo(t){if(t.track){t.track.detach(t.video);t.track=null;}t.video.hidden=true;}
function permissionOf(p){return p?.attributes?.[flag]==='granted';}
function permissionText(p){return permissionOf(p)?'Permission granted':'No permission';}
function renderPermission(){
    if(!room)return;
    const granted=permissionOf(room.localParticipant) || (reconnecting() && !!guardGrant);
    const label=pending==='granted'?'Granting permission — awaiting confirmation…':pending==='denied'?'Withdrawing permission — awaiting confirmation…':granted?'Permission granted — local analysis permitted':'Not granted — no analysis permitted';
    const presenter=room.localParticipant.identity==='instructor';
    $('allow').hidden=presenter || granted;
    $('withdraw').hidden=presenter || !granted;
    $('permission-shortcut').hidden=presenter;
    $('permission-shortcut').textContent=granted && !session?.deny?'Observation on':'Observation off';
    $('permission-shortcut').setAttribute?.('aria-pressed',String(granted && !session?.deny));
    $('disclosure').hidden=granted;
    $('privacy-details').hidden=!granted;
    $('consent-status').textContent=presenter?'Instructor media is excluded from observation.':label;
    $('allow').disabled=busy||ending||granted||reconnecting()||!!session?.replaced||!!pending;
    if(session?.replaced)$('consent-status').textContent='New connection. Rejoin with a recovery invitation for observation.';
    $('withdraw').disabled=ending||pending!==null||!granted;
    for (const [id,enabled] of [['mic',room.localParticipant.isMicrophoneEnabled],['cam',room.localParticipant.isCameraEnabled]]){
        $(id).setAttribute?.('aria-pressed',String(!!enabled));
        $(id).setAttribute?.('data-icon',id+(enabled?'':'Off'));
    }
    $('cam').disabled=$('mic').disabled=busy||ending||reconnecting()||!!pending;
    $('cam').setAttribute?.('data-waiting',String(!presenter && granted && !room.localParticipant.isCameraEnabled));
    const camFeedback=$('camera-feedback');
    if(camFeedback){
        if(presenter){camFeedback.textContent='';}
        else if(!room.localParticipant.isCameraEnabled){
            camFeedback.textContent=granted?'Camera is off — face and movement unavailable. Other monitoring continues.':'';
        }else{
            const settings=room.localParticipant.getTrackPublication(LivekitClient.Track.Source.Camera)?.track?.mediaStreamTrack?.getSettings?.();
            if(settings?.width && settings?.height){
                const low=Math.min(settings.width,settings.height)<360;
                const slow=settings.frameRate && settings.frameRate<10;
                const hint=low?'Low resolution. Move closer and face the light.':
                    slow?'Low frame rate. Check lighting and keep this tab visible.':'Centre your face. Angle light away from your glasses.';
                camFeedback.textContent=`${settings.width} × ${settings.height} · ${hint}`;
            }else{
                camFeedback.textContent='Camera active. Keep one face centred and well lit.';
            }
        }
    }
}
function deadline(promise,ms=8000){let timer;return Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('Update timed out')),ms);})]).finally(()=>clearTimeout(timer));}
async function confirmPermission(r,value){
    const p=r.localParticipant;
    const expected=value==='granted'?newId():'';
    const op={};
    if(session)session.permissionOp=op;
    const matches=()=>p.attributes?.[flag]===value && (p.attributes[generation]||'')===expected;
    await deadline(p.setAttributes({[flag]:value,[generation]:expected}));
    const until=Date.now()+6000;
    while(room===r&&!ending&&!reconnecting()&&!matches()&&Date.now()<until){await new Promise(resolve=>setTimeout(resolve,100));}
    if(room!==r||ending||reconnecting()||!matches()||(session && session.permissionOp!==op)||(session?.deny && expected))throw new Error('Permission not confirmed');
    guardGrant=expected;
}
function render(){
    if(!room)return;
    const people=participants(), ids=new Set(people.map(p=>p.identity));
    for(const [id,t] of tiles){
        if(!ids.has(id)){detachVideo(t);t.el.remove();tiles.delete(id);}
    }
    const wantedAudio=new Map();
    $('roster').replaceChildren();
    for(const p of people){
        const local=p===room.localParticipant,t=tileFor(p);
        const camera=p.getTrackPublication(LivekitClient.Track.Source.Camera);
        const mic=p.getTrackPublication(LivekitClient.Track.Source.Microphone);
        const cameraTrack=camera&&!camera.isMuted?camera.track:null;
        if(t.track!==cameraTrack){
            detachVideo(t);
            if(cameraTrack){cameraTrack.attach(t.video);t.track=cameraTrack;t.video.hidden=false;}
        }
        const teacher=p.identity==='instructor';
        const name=p.name || (teacher?'Instructor':p.identity);
        t.el.setAttribute?.('aria-label',name+(cameraTrack?', camera on':', camera off'));
        t.tag.textContent=name+(teacher && p.name?' · Instructor':'')+(local?' · You':'');
        const micOn=!!mic?.track && !mic.isMuted;
        const speaking=micOn && p.isSpeaking===true;
        t.el.setAttribute?.('data-speaking',String(speaking));
        t.state.textContent=speaking?'Speaking':micOn?'Mic on':'Muted';
        t.el.setAttribute?.('data-role',teacher?'teacher':local?'local':'guest');
        if(!local && mic?.track && !mic.isMuted)wantedAudio.set(mic.trackSid,mic.track);
        const line=document.createElement('div');
        line.className='roster-item';
        const a=document.createElement('span'),b=document.createElement('span');
        a.textContent=name+(local?' (you)':'');
        b.textContent=teacher?'Instructor':permissionText(p);
        line.append(a,b);
        $('roster').append(line);
    }
    for(const [sid,a] of attachments){
        if(!wantedAudio.has(sid)){a.track.detach(a.el);a.el.remove();attachments.delete(sid);}
    }
    for(const [sid,track] of wantedAudio){
        if(!attachments.has(sid)){
            const el=track.attach();el.autoplay=true;document.body.append(el);attachments.set(sid,{track,el});
        }
    }
    $('audio-shortcut').hidden=room.canPlaybackAudio!==false;
    $('count').textContent=String(people.length);
    $('people').setAttribute?.('aria-label','Participants, '+people.length);
    $('cam').textContent=room.localParticipant.isCameraEnabled?'Camera on':'Camera off';
    $('mic').textContent=room.localParticipant.isMicrophoneEnabled?'Mic on':'Mic off';
    renderPermission();
    renderView();
    syncGuard();
}
// Let the authenticated SDK room resume its own signal/media connection.
// Never redeem another invitation, cache a token or create a second Room here.
const recoveryLimit=75000;
const reconnectPolicy={
    nextRetryDelayInMs({retryCount,elapsedMs}){
        const delay=Math.min(5000,250*2**Math.min(retryCount,5));
        return retryCount>=20 || elapsedMs+delay>=recoveryLimit ? null : delay;
    }
};
let session=null;
function reconnecting(){return !!session?.recovery;}
function disconnectedMessage(reason){
    const code=LivekitClient.DisconnectReason?.[reason] ?? reason;
    if(code==='ROOM_DELETED' || code==='ROOM_CLOSED')return 'The meeting has ended.';
    if(code==='PARTICIPANT_REMOVED')return 'The host ended your participation.';
    if(code==='DUPLICATE_IDENTITY')return 'This seat was replaced. Ask the host for a new invitation.';
    return 'Connection ended. Use a valid invitation to rejoin.';
}
function stopCameraNow(p){
    // Local media must stop even while the signalling socket is unavailable.
    try{p.getTrackPublication(LivekitClient.Track.Source.Camera)?.track?.mediaStreamTrack?.stop();}catch{}
}
function beginRecovery(r){
    const s=session;
    if(room!==r || !s || ending || s.recovery)return;
    const attempt={};
    s.recovery=attempt;
    attempt.timer=setTimeout(()=>{
        if(room===r && s.recovery===attempt)void leave('Reconnection timed out. Ask the host for a recovery invitation.');
    },recoveryLimit);
    if(pending){
        // A permission change interrupted before confirmation is never a grant.
        s.permissionOp=null;
        s.deny=true;pending='denied';resetGuard();stopCameraNow(r.localParticipant);
    }
    $('connection').textContent='Reconnecting…';
    status('Reconnecting… Stay on this page.');
    renderPermission();
}
async function finishRecovery(r){
    const s=session;
    if(room!==r || !s?.recovery || ending)return;
    clearTimeout(s.recovery.timer);
    s.recovery=null;
    const p=r.localParticipant;
    if(p.identity!==s.identity || r.name!==s.name){
        await leave('Meeting identity changed. Use a new invitation.');
        return;
    }
    const changed=p.sid!==s.sid;
    const valid=!changed && guardGrant && permissionOf(p) && p.attributes[generation]===guardGrant;
    $('connection').textContent='Connected';
    if(changed){
        // A new LiveKit participant instance cannot inherit the old Guard binding.
        s.replaced=true;
        s.sid=p.sid;
    }
    if(s.deny || (!valid && (guardGrant || permissionOf(p)))){
        await denyObservation(r);
    }else{
        render();
        if(valid)renewChannels();
    }
    if(room===r && !ending && !reconnecting()){
        if(s.replaced)status('Reconnected. This is a new session. Rejoin with a recovery invitation for observation.');
        else status(valid?'Reconnected. Observation remains on.':'Reconnected. Observation is off.');
    }
}
function bindRoom(r){
    const ev=LivekitClient.RoomEvent;
    for(const n of ['ParticipantConnected','ParticipantDisconnected','TrackSubscribed','TrackUnsubscribed',
        'TrackMuted','TrackUnmuted','LocalTrackPublished','LocalTrackUnpublished','ParticipantAttributesChanged']){
        if(ev[n])r.on(ev[n],()=>{if(room===r && !ending)render();});
    }
    for(const name of ['SignalReconnecting','Reconnecting']){
        if(ev[name])r.on(ev[name],()=>beginRecovery(r));
    }
    if(ev.Reconnected)r.on(ev.Reconnected,()=>finishRecovery(r));
    r.on(ev.Disconnected,reason=>{
        if(room!==r || ending)return;
        cleanup();
        status(disconnectedMessage(reason));
    });
}
async function denyObservation(r){
    const s=session,p=r.localParticipant;
    if(!s || room!==r || ending)return;
    s.deny=true;pending='denied';resetGuard();renderPermission();
    if(s.recovery){
        stopCameraNow(p);
        status('Observation off. Confirming withdrawal on reconnection.');
        return;
    }
    const task={};
    s.denial=task;
    try{
        // Device shutdown errors are independent of a confirmed denial. Stop
        // the local track on failure, without treating that as an auth failure.
        let cameraConfirmed=true;
        const disable=async()=>{
            try{await deadline(p.setCameraEnabled(false),5000);}
            catch{cameraConfirmed=false;stopCameraNow(p);}
        };
        await Promise.all([confirmPermission(r,'denied'),disable()]);
        if(room===r && !ending && s.denial===task && !s.recovery){
            s.deny=false;pending=null;render();
            status(cameraConfirmed?'Permission withdrawn and camera turned off.':
                'Observation off. Check the camera control to confirm it stopped.');
        }
    }catch{
        if(room!==r || ending || s.denial!==task)return;
        stopCameraNow(p);
        if(!s.recovery)await leave('Withdrawal could not be confirmed. Disconnected instead.');
    }
}
function cleanup(){clearTimeout(session?.recovery?.timer);session=null;resetGuard();guardKey="";focused=false;sharedTrack=null;resetVideo();$('spotlight').hidden=true;$('tiles').hidden=false;$('meeting').classList?.remove('focused');$('feed').value='auto';for(const t of tiles.values()){detachVideo(t);t.el.remove();}tiles.clear();for(const a of attachments.values()){a.track.detach(a.el);a.el.remove();}attachments.clear();if(refreshTimer!==null)clearInterval(refreshTimer);refreshTimer=null;room=null;pending=null;busy=false;ending=false;$('meeting').hidden=true;$('lobby').hidden=false;$('connection').textContent='Offline';$('join').disabled=false;$('adult').checked=false;showLobby();}
async function leave(message){
    if(!room||ending)return;
    const r=room;ending=true;pending='denied';resetGuard();renderPermission();
    // Stop local camera and disconnect without waiting indefinitely for attribute propagation.
    try{await deadline(Promise.allSettled([r.localParticipant.setCameraEnabled(false),r.localParticipant.setAttributes({[flag]:'denied',[generation]:''})]),1500);}catch{}
    try{await deadline(r.disconnect(),5000);}catch{}
    if(room===r){cleanup();status(message||'You left the meeting. A new invite may be needed to rejoin.');}
}
$('join-form').addEventListener('submit', async e => {
    e.preventDefault();
    if (room || busy || !$('adult').checked) return;
    if (!window.LivekitClient) return status('Meeting software could not load. Check your internet connection and reload.');
    if (!window.isSecureContext) return status('Open the secure invitation link from your host.');
    busy = true;
    $('join').disabled = true;
    $('join').textContent = 'Joining…';
    status('Checking your invitation…');
    let r;
    try {
        const {url, token} = await getAccess();
        if (!validUrl(url) || !token) throw new Error('code');
        direct = null;
        linked = false;
        $('token').value = $('code').value = '';
        status('Connecting with camera and microphone off…');
        r = new LivekitClient.Room({adaptiveStream:true, dynacast:true, reconnectPolicy});
        room = r;
        bindRoom(r);
        await deadline(r.connect(url,token), 30000);
        await confirmPermission(r,'denied');
        if (room !== r || ending) throw new Error('Disconnected');
        session={identity:r.localParticipant.identity,sid:r.localParticipant.sid,name:r.name};
        $('lobby').hidden = true;
        $('meeting').hidden = false;
        $('mic').focus?.();
        $('meeting').insertBefore($('status'), $('meeting').querySelector('.workspace'));

        $('connection').textContent = 'Connected';
        busy = false;
        refreshTimer = setInterval(()=>{if(room===r&&!ending)render();},1500);
        render();
        status('');
    } catch (error) {
        if (r) {
            try { await deadline(r.disconnect(),5000); } catch {}
            if (room === r) cleanup();
            status('Could not join or confirm permissions. Check your network and ask the host for a fresh invitation.');
        } else {
            busy = false;
            $('join').disabled = false;
            if (direct) {direct=null;showLobby();}
            status(error.message === 'format' ? 'Enter all 16 characters of your meeting code.' :
                error.message === 'code' ? 'This invitation is invalid or already used, or has been revoked. Ask the host for a current code.' :
                error.message === 'full' ? 'All student seats are assigned or this seat is occupied. If rejoining, ask the instructor for your private recovery link.' :
                error.message === 'ended' ? 'This meeting has ended.' :
                'The meeting is unavailable. Check the guest address and ask whether the meeting is still open.');
        }
    } finally {
        $('join').textContent = 'Join meeting';
    }
});
async function action(fn,error){if(!room||busy||ending||pending||reconnecting())return;const r=room;busy=true;render();try{await fn(r.localParticipant,r);}catch{if(room===r&&!ending)status(error);}finally{if(room===r&&!ending){busy=false;if(pending!=='denied')pending=null;render();}}}
$('cam').onclick=()=>action(async p=>{
    // Send one bounded student camera layer so small video tiles do not
    // determine observation quality. Presentation and audio are independent.
    const on=!p.isCameraEnabled, generationAtRequest=guardGrant;
    const camera={resolution:{width:640,height:360,frameRate:p.identity==='instructor'?20:15},facingMode:'user'};
    await p.setCameraEnabled(on,camera,p.identity==='instructor'?undefined:{simulcast:false});
    if(on && generationAtRequest && guardGrant!==generationAtRequest){
        await p.setCameraEnabled(false);
        return;
    }
    status(on?'Camera on.':'Camera off.');
},'Camera unavailable or permission denied.');
$('mic').onclick=()=>action(async p=>{await p.setMicrophoneEnabled(!p.isMicrophoneEnabled);status('Microphone setting updated.');},'Microphone unavailable or permission denied.');
$('allow').onclick=()=>action(async(p,r)=>{
    if(session?.replaced || permissionOf(p))return;
    pending='granted';renderPermission();
    try{await confirmPermission(r,'granted');status(p.isCameraEnabled?'Observation on. Withdraw to turn off your camera.':'Permission granted. Turn on your camera to start video observation.');}
    catch{if(room===r&&!ending&&!reconnecting()){
        await denyObservation(r);
        if(room===r&&!ending)status('Observation could not be confirmed. Permission is off.');
    }}
},'Permission update failed.');
$('withdraw').onclick=async()=>{
    if(!room || ending || pending || (!guardGrant && !permissionOf(room.localParticipant)))return;
    await denyObservation(room);
};
$('audio').onclick=()=>action(async()=>{await room.startAudio();status('Remote audio enabled.');},'Browser blocked audio. Try again.');
$('audio-shortcut').onclick=$('audio').onclick;
$('leave').onclick=()=>void leave();
window.addEventListener('pagehide',()=>{resetGuard();if(room)void room.disconnect();});



// Each permission grant and channel revision scopes both heartbeats and retries.
const generation='eg_observation_generation';
const newId=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');
const keys={kind:'keyboard_count',label:'key-status',revision:0};
const visibility={kind:'page_visibility',label:'visibility-status',revision:0};
const sound={kind:'sustained_sound',label:'sound-status',revision:0};
const states={disabled:'Disabled',awaiting_permission:'Awaiting permission',active:'Active',
    temporarily_unavailable:'Temporarily unavailable',unsupported:'Unsupported',
    delivery_failed:'Delivery failed',disconnected:'Disconnected'};
let keyTotal=0, editCount=0, editTotal=0, localTotal=0, sourceNode=null, samples=null, previousTick=0, previousThreshold=null;
let guardGrant='', audioReady=false;
function guardAllowed(){
    const p=room?.localParticipant;
    return !!(guardKey && p && p.identity!=='instructor' && !ending && !pending &&
        permissionOf(p) && guardGrant && p.attributes[generation]===guardGrant);
}
function showChannel(channel){
    const label=$(channel.label);
    label.textContent=[states[channel.state],channel.note,channel.delivery].filter(Boolean).join(' · ');
    label.setAttribute?.('data-error', String(channel.state==='delivery_failed' || channel.failed));
}
function current(channel, revision){
    return guardAllowed() && channel.revision===revision && !channel.abort?.signal.aborted;
}
async function transmit(channel, body, ack, expected){
    const revision=body.revision, signal=channel.abort.signal;
    // The same event ID is reused after an ambiguous timeout or lost response.
    for(let attempt=0;attempt<3 && current(channel,revision);attempt++){
        const request=new AbortController(), cancel=()=>request.abort();
        signal.addEventListener('abort',cancel,{once:true});
        const timer=setTimeout(cancel,3000);
        try{
            const response=await fetch('./guard',{method:'POST',credentials:'omit',cache:'no-store',
                headers:{'Content-Type':'application/json','X-Guard-Session':guardKey},
                body:JSON.stringify(body),keepalive:channel===visibility,redirect:'error',signal:request.signal});
            if(response.ok && response.headers?.get(ack)===String(expected))return true;
            if([400,409,410,413].includes(response.status))break;
        }catch{/* network error or timeout */}
        finally{clearTimeout(timer);signal.removeEventListener('abort',cancel);}
        if(attempt<2 && current(channel,revision))await new Promise(resolve=>setTimeout(resolve,attempt?1000:500));
    }
    return false;
}
async function announce(channel){
    const {kind,state,revision}=channel;
    channel.heartbeat=performance.now();
    const ok=await transmit(channel,{kind,state,revision,grant:guardGrant},'X-Guard-Revision',revision);
    if(!current(channel,revision))return false;
    channel.confirmed=ok;
    channel.failed=!ok;
    if(!ok)channel.delivery='Delivery failed · status unconfirmed';
    else if(channel.delivery==='Delivery failed · status unconfirmed')channel.delivery='';
    showChannel(channel);
    return ok;
}
function transition(channel,state,note=''){
    channel.note=note;
    if(channel.state===state){showChannel(channel);return channel.sync;}
    channel.abort?.abort();
    Object.assign(channel,{state,revision:channel.revision+1,abort:new AbortController(),confirmed:false,
        failed:false,delivery:'',lastResult:0,serial:0});
    showChannel(channel);
    channel.sync=announce(channel);
    return channel.sync;
}
async function reportGuard(channel,value,threshold,edits){
    if(!guardAllowed() || !['active','delivery_failed'].includes(channel.state))return;
    const {kind,revision}=channel;
    const body={kind,value,threshold,id:newId(),revision,grant:guardGrant};
    if(channel===keys)body.edit_count=edits;
    const order=++channel.serial;
    channel.delivery='Sending…';showChannel(channel);
    if(!channel.confirmed)await channel.sync;
    if(!current(channel,revision))return;
    const ok=await transmit(channel,body,'X-Guard-Ack',body.id);
    if(!current(channel,revision) || order<channel.lastResult)return;
    channel.lastResult=order;
    if(!ok && channel.state!=='delivery_failed'){
        transition(channel,'delivery_failed','Last report unconfirmed');
    }else if(ok && channel.state==='delivery_failed'){
        transition(channel,'active');
    }
    channel.delivery=ok?(channel===sound?'Warning delivered':'Count delivered'):'Delivery failed';
    $('guard-feedback').textContent=ok?'':'The instructor did not confirm the last report.';
    showChannel(channel);
}
// Only the visibility of this document is observed. Never infer an interval
// from a missing heartbeat, an old grant or the host's receipt timestamps.
let pageSession=null;
function beginVisibility(){
    if(typeof document.hidden!=='boolean' || !document.addEventListener){
        return transition(visibility,'unsupported','Page visibility unavailable');
    }
    pageSession={hidden:document.hidden,away:null,queue:[],sending:false,missed:false};
    transition(visibility,'active',document.hidden?'Waiting for return':'Visible');
}
function elapsedAway(span){
    const elapsed=performance.now()-span.start, wall=Date.now()-span.wall;
    // Some platforms pause their monotonic clock during sleep. Reject a
    // discontinuity instead of substituting wall time for observed time.
    if(elapsed<0 || wall<0 || Math.abs(elapsed-wall)>1000 || elapsed>86400000)span.uncertain=true;
    return span.uncertain?null:Math.floor(elapsed);
}
async function deliverVisibility(session){
    if(!session || session!==pageSession || !guardAllowed() || session.sending || !session.queue.length)return;
    session.sending=true;
    const rev=visibility.revision;
    try{
        if(performance.now()-visibility.heartbeat>=15000)visibility.sync=announce(visibility);
        await visibility.sync;
        while(current(visibility,rev) && session===pageSession && session.queue.length){
            const event=session.queue[0];
            const ok=await transmit(visibility,event,'X-Guard-Ack',event.id);
            if(session!==pageSession || !current(visibility,rev))return;
            visibility.failed=!ok;
            visibility.delivery=ok?'Delivered':'Delivery failed · retry pending';
            showChannel(visibility);
            if(!ok)return;
            session.queue.shift();
        }
    }finally{session.sending=false;}
}
function pageEvent(session,action,span,duration){
    // Reserve all three places when opening a span. Never enqueue an orphan.
    session.queue.push({kind:visibility.kind,revision:visibility.revision,grant:guardGrant,
        id:action==='hidden'?span.id:newId(),absence_id:span.id,action,
        observed_ms:Date.now(),threshold:span.limit,duration_ms:duration});
    void deliverVisibility(session);
}
function checkAbsence(session){
    const span=session?.away;
    if(!span || span.warned)return;
    const elapsed=elapsedAway(span);
    if(elapsed!==null && elapsed>=span.limit*1000){
        span.warned=true;
        pageEvent(session,'sustained_absence',span,elapsed);
    }
}
function visibilityChanged(){
    const session=pageSession;
    if(!session || !guardAllowed() || document.hidden===session.hidden)return;
    session.hidden=document.hidden;
    if(session.hidden){
        if(session.queue.length<=29){
            const span={id:newId(),limit:absenceLimit,start:performance.now(),wall:Date.now()};
            session.away=span;
            pageEvent(session,'hidden',span,null);
        }else session.missed=true;
    }else if(session.away){
        // A suspended browser may not have run the warning timer until now.
        checkAbsence(session);
        pageEvent(session,'returned',session.away,elapsedAway(session.away));
        session.away=null;
    }
    visibility.note=(session.hidden?'Hidden':'Visible')+(session.missed?' · Some intervals unavailable':'');
    showChannel(visibility);
}
let absenceLimit=30;
$('absence-threshold').addEventListener('change',()=>{
    const value=Number($('absence-threshold').value);
    if(Number.isInteger(value) && value>=1 && value<=3600)absenceLimit=value;
    $('absence-threshold').value=String(absenceLimit);
});
function renewChannels(){
    if(!guardAllowed())return;
    for(const channel of [keys,sound,visibility])if(channel.state)channel.sync=announce(channel);
    void deliverVisibility(pageSession);
}
window.addEventListener('online',renewChannels);

function clearProgress(){
    loudSince=null;
    $('sound-progress').value=0;
    $('sound-duration').textContent='0.0 / 5 s';
}
function clearLevel(){
    clearProgress();
    $('sound-reading').textContent='No measurement';
    $('sound-meter').value=-90;
}
function resetSound(){
    clearLevel();
    if(audioContext){
        audioContext.onstatechange=null;
        try{sourceNode?.disconnect?.();meter?.disconnect?.();}catch{}
        void audioContext.close().catch(()=>{});
    }
    if(soundTrack){
        for(const ev of ['ended','mute','unmute'])soundTrack.removeEventListener?.(ev,checkSound);
    }
    samples?.fill(0);
    audioContext=meter=sourceNode=soundTrack=samples=null;
    previousTick=0;previousThreshold=null;audioReady=false;
    $('sound-resume').hidden=true;
}
function resetGuard(){
    guardGrant='';
    if(pageSession){pageSession.queue.length=0;pageSession.away=null;pageSession=null;}
    absenceLimit=30;$('absence-threshold').value='30';
    failedAudioTrack=null;
    for(const channel of [keys,sound,visibility]){
        channel.abort?.abort();
        channel.state=null;channel.revision++;channel.sync=null;
        $(channel.label).textContent=ending || !room?'Disconnected':'Disabled';
    }
    clearClip();
    $('clip-controls').hidden=true;
    $('key-tools').hidden=$('sound-tools').hidden=true;
    resetPad();resetCheck();
    $('key-total').textContent='0 activities';
    $('key-result').textContent='Waiting for an edit';
    $('guard-feedback').textContent='';
    keyTotal=keyCount=editCount=editTotal=localTotal=lastCount=0;lastSound=-5000;
    resetSound();$('guard-controls').hidden=true;
}
function syncGuard(){
    if(reconnecting())return;
    if(!guardAllowed()){
        if(pending!=='granted')resetGuard();
        return;
    }
    $('guard-controls').hidden=false;
    $('clip-controls').hidden=typeof MediaRecorder==='undefined';
    $('clip-record').disabled=!!recorder || !room.localParticipant.isCameraEnabled;
    if(!room.localParticipant.isCameraEnabled || (recorder && recorder.stream?.getVideoTracks?.()[0]?.readyState==='ended'))clearClip();
    if(!keys.state){
        lastCount=performance.now();
        const supported=typeof KeyboardEvent!=='undefined' || typeof InputEvent!=='undefined';
        $('key-tools').hidden=!supported;
        transition(keys,supported?'active':'unsupported');
        beginVisibility();
    }
    syncMicrophone();
}
function countActivity(edit){
    if(!guardAllowed() || document.hidden || keyCount>=1000)return;
    if(!['active','delivery_failed'].includes(keys.state))return;
    keyCount++;keyTotal++;
    if(edit){editCount++;editTotal++;}
    $('key-total').textContent=keyTotal+' activities · Pad edits '+editTotal+' · Keydowns '+(keyTotal-editTotal);
}
$('meeting').addEventListener('keydown',event=>{
    // Keydowns on meeting controls only. Both pads use the edit path exclusively.
    const t=event.target;
    if(event.repeat || event.isComposing || t?.isContentEditable ||
        t?.closest?.('textarea,select,[contenteditable],[data-private],input:not([type=checkbox]):not([type=button])'))return;
    countActivity(false);
});

function bindPad(pad,local){
    // Use native editing. Never inspect value, selection, key identity, event
    // data or clipboard. The browser needs its text and caret for predictions.
    let pendingType='', composition=null, commitEcho=null;
    const enabled=()=>guardAllowed() && !document.hidden && (local || ['active','delivery_failed'].includes(keys.state));
    function count(){
        if(!enabled())return;
        if(local)$('key-result').textContent='Supported · '+(++localTotal)+' local edits';
        else countActivity(true);
    }
    function clearEcho(){
        clearTimeout(commitEcho);commitEcho=null;
    }
    function reset(){
        clearEcho();
        composition=null;
        pendingType='';
        pad.value='';
    }
    function update(source){
        // Keyboards can keep an entire word in composition. Pair updates
        // and matching inputs by ordinal, in either order, without a debounce.
        const c=composition ??= {updates:0,inputs:0};
        const previous=Math.max(c.updates,c.inputs);
        if(++c[source]>previous)count();
    }
    pad.addEventListener('focus',()=>{
        if(local && !localTotal)$('key-result').textContent='No edit detected yet. If unchanged after typing, this keyboard may be unsupported.';
    });
    pad.addEventListener('blur',reset);
    pad.addEventListener('keydown',()=>{pendingType='';clearEcho();});
    pad.addEventListener('keyup',()=>{pendingType='';});
    for(const ev of ['paste','cut','drop','copy','dragstart'])pad.addEventListener(ev,e=>e.preventDefault());
    pad.addEventListener('compositionstart',()=>{
        clearEcho();pendingType='';
        composition=enabled()?{updates:0,inputs:0}:null;
    });
    pad.addEventListener('compositionupdate',()=>{
        if(enabled())update('updates');
    });
    pad.addEventListener('compositionend',()=>{
        clearEcho();
        if(composition && (composition.inputs || composition.updates)){
            // Only an explicit IME confirmation can be an echo. A normal
            // insertText or replacement immediately afterwards is a new edit.
            commitEcho=setTimeout(clearEcho,0);
        }
        composition=null;pendingType='';
    });
    pad.addEventListener('beforeinput',event=>{
        // Proposals can be cancelled and never increment activity.
        pendingType=event.inputType || '';
        if(event.cancelable && (!enabled() || /Paste|Drop|Cut|Drag/.test(pendingType)))event.preventDefault();
    });
    pad.addEventListener('input',event=>{
        const type=event.inputType || pendingType;
        pendingType='';
        if(!enabled()){reset();return;}
        if(type && !/^(insert(Text|ReplacementText|CompositionText|FromComposition|Transpose)|delete(Content|Word|SoftLine|HardLine)(Backward|Forward)?|deleteByComposition|deleteCompositionText|history(Undo|Redo))$/.test(type))return;
        const echo=commitEcho!==null && type==='insertFromComposition';
        clearEcho();
        if(echo)return;
        if(composition || event.isComposing){
            if(type==='insertFromComposition' && composition && (composition.inputs || composition.updates))return;
            update('inputs');
        }else count();
    });
    return reset;
}
const resetPad=bindPad($('key-pad'),false), resetCheck=bindPad($('key-check'),true);
let failedAudioTrack=null;
function syncMicrophone(){
    if(!guardAllowed())return;
    if(soundTrack && checkSound())return;
    if(soundTrack || sound.state==='unsupported')return;
    const pub=microphone(),track=pub?.track?.mediaStreamTrack;
    if(!track || pub.isMuted || track.readyState!=='live' || track.enabled===false || !room.localParticipant.isMicrophoneEnabled){
        failedAudioTrack=null;
        $('sound-tools').hidden=true;
        transition(sound,'temporarily_unavailable','Meeting microphone off or unavailable');
    }else if(failedAudioTrack!==track)void startSound();
}
function microphone(){
    return room?.localParticipant.getTrackPublication(LivekitClient.Track.Source.Microphone);
}
function checkSound(){
    if(!soundTrack || !guardAllowed())return false;
    const pub=microphone();
    if(!pub || pub.isMuted || pub.track?.mediaStreamTrack!==soundTrack ||
        !room.localParticipant.isMicrophoneEnabled || soundTrack.readyState!=='live' || soundTrack.enabled===false){
        resetSound();$('sound-tools').hidden=true;
        transition(sound,'temporarily_unavailable','Meeting microphone off or unavailable');
        return false;
    }
    const blocked=audioContext.state!=='running';
    $('sound-resume').hidden=!blocked || !audioReady;
    const threshold=Number($('guard-threshold').value);
    const invalid=!Number.isInteger(threshold) || threshold < -80 || threshold > -5;
    if(!audioReady || blocked || soundTrack.muted || document.hidden || invalid){
        clearLevel();
        transition(sound,!audioReady?'awaiting_permission':'temporarily_unavailable',
            invalid?'Set a threshold from −80 to −5 dBFS':blocked?'Tap Resume monitoring':soundTrack.muted?'Microphone muted':'');
        return false;
    }
    if(!['active','delivery_failed'].includes(sound.state))transition(sound,'active');
    return true;
}
async function startSound(){
    resetSound();
    if(!guardAllowed())return;
    $('sound-tools').hidden=false;
    failedAudioTrack=null;
    const Context=globalThis.AudioContext || window.webkitAudioContext;
    if(!Context || typeof MediaStream==='undefined')return transition(sound,'unsupported','Web Audio is unavailable');
    const pub=microphone(),track=pub?.track?.mediaStreamTrack;
    if(!track || pub.isMuted || track.readyState!=='live' || track.enabled===false || !room.localParticipant.isMicrophoneEnabled){
        $('sound-tools').hidden=true;
        return transition(sound,'temporarily_unavailable','Meeting microphone off or unavailable');
    }
    transition(sound,'awaiting_permission');
    let ctx;
    try{
        ctx=audioContext=new Context();
        soundTrack=track;
        meter=ctx.createAnalyser();
        if(typeof meter.getFloatTimeDomainData!=='function'){
            resetSound();return transition(sound,'unsupported','Time-domain samples unavailable');
        }
        samples=new Float32Array(meter.fftSize);
        sourceNode=ctx.createMediaStreamSource(new MediaStream([track]));
        sourceNode.connect(meter);
        for(const ev of ['ended','mute','unmute'])track.addEventListener?.(ev,checkSound);
        ctx.onstatechange=checkSound;
        await deadline(ctx.resume(),3500);
        if(audioContext!==ctx || !guardAllowed())return;
        audioReady=true;checkSound();
        return sound.sync;
    }catch{
        if(!ctx || audioContext===ctx){
            failedAudioTrack=track;
            resetSound();$('sound-resume').hidden=false;
            return transition(sound,'temporarily_unavailable','Check microphone permission, then tap Resume monitoring');
        }
    }
}
$('sound-resume').onclick=startSound;
$('guard-threshold').addEventListener('input',()=>{clearLevel();checkSound();});
document.addEventListener?.('visibilitychange',()=>{
    if(document.hidden){resetPad();resetCheck();}
    visibilityChanged();
    clearLevel();checkSound();
});
setInterval(()=>{
    if(!guardAllowed())return;
    const now=performance.now();
    for(const channel of [keys,sound,visibility]){
        if(channel.state && now-channel.heartbeat>=15000){
            channel.sync=announce(channel);
            if(channel===visibility)void deliverVisibility(pageSession);
        }
    }
    if(document.hidden)checkAbsence(pageSession);
    if(now-lastCount>=5000){
        if(keyCount)void reportGuard(keys,keyCount,0,editCount);
        keyCount=editCount=0;lastCount=now;
    }
    if(!meter || !checkSound())return;
    const threshold=Number($('guard-threshold').value);
    if(now-previousTick>500 || threshold!==previousThreshold)clearProgress();
    previousTick=now;previousThreshold=threshold;
    let db;
    try{
        meter.getFloatTimeDomainData(samples);
        db=10*Math.log10(samples.reduce((sum,x)=>sum+x*x,0)/samples.length);
    }catch{
        failedAudioTrack=soundTrack;
        resetSound();$('sound-resume').hidden=false;
        transition(sound,'temporarily_unavailable','Tap Resume monitoring');return;
    }finally{samples?.fill(0);}
    if(Number.isNaN(db) || db===Infinity){clearLevel();return;}
    $('sound-meter').value=Math.max(-90,Math.min(0,db));
    $('sound-reading').textContent=(db===-Infinity?'Silence':db.toFixed(1)+' dBFS')+' · threshold '+threshold+' dBFS';
    if(db<threshold){clearProgress();return;}
    loudSince ??= now;
    const seconds=(now-loudSince)/1000;
    $('sound-progress').value=Math.min(5,seconds);
    $('sound-duration').textContent=Math.min(5,seconds).toFixed(1)+' / 5 s';
    if(seconds>=5 && now-lastSound>=5000){
        void reportGuard(sound,Math.min(0,Math.round(db)),threshold);
        lastSound=now;loudSince=now;
    }
},250);

let recorder=null, clipURL=null, clipTimer=null;
function clearClip(){
    const old=recorder;recorder=null;
    if(old && old.state!=='inactive'){try{old.stop();}catch{}}
    if(clipTimer!==null)clearTimeout(clipTimer);
    clipTimer=null;
    if(clipURL){URL.revokeObjectURL(clipURL);clipURL=null;$('clip-preview').removeAttribute('src');$('clip-preview').load();}
    $('clip-preview').hidden=true;$('clip-stop').disabled=true;
}
$('clip-record').onclick=()=>{
    if(!guardAllowed() || recorder)return;
    clearClip();
    try{
        const track=room.localParticipant.getTrackPublication(LivekitClient.Track.Source.Camera)?.track?.mediaStreamTrack;
        if(!track || track.readyState!=='live')throw Error();
        const capture=new MediaRecorder(new MediaStream([track]));
        const chunks=[];recorder=capture;
        capture.ondataavailable=e=>{if(recorder===capture && guardAllowed() && e.data.size)chunks.push(e.data);};
        capture.onerror=()=>{clearClip();status('Camera recording failed.');};
        capture.onstop=()=>{
            if(recorder!==capture || !guardAllowed())return;
            recorder=null;clearTimeout(clipTimer);clipTimer=null;
            $('clip-stop').disabled=true;
            if(chunks.length){
                const mime=capture.mimeType || chunks[0]?.type || '';
                clipURL=URL.createObjectURL(new Blob(chunks,mime?{type:mime}:undefined));
                $('clip-preview').src=clipURL;$('clip-preview').hidden=false;
            }
            else status('The camera returned an empty recording.');
            syncGuard();
        };
        capture.start(1000);$('clip-stop').disabled=false;$('clip-record').disabled=true;
        clipTimer=setTimeout(()=>{if(capture.state==='recording')capture.stop();},30000);
    }catch{clearClip();status('This browser could not record your camera.');}
};
$('clip-stop').onclick=()=>{if(recorder?.state==='recording')recorder.stop();};
