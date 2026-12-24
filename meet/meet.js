'use strict';
const $=id=>document.getElementById(id), flag='eg_observation_consent_v2';
let guardKey="", keyCount=0, audioContext=null, meter=null, soundTrack=null, loudSince=null, lastCount=0, lastSound=-5000;
let room=null,busy=false,ending=false,pending=null,refreshTimer=null; const tiles=new Map(), attachments=new Map();
const status=text=>{$('status').textContent=text;};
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

function showLobby() {
    const manual = $('manual').open;
    $('code-label').hidden = manual || !!direct;
    $('code').required = !manual && !direct;
    $('url').required = $('token').required = manual;
    $('manual').hidden = !!direct || !!$('code').value;
    $('join-hint').textContent = direct ? 'Your private invitation is ready.' :
        manual ? 'Use only the participant token supplied by your host.' :
        $('code').value ? 'Confirm the agreement below to join.' :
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
function resetVideo() {
    if (focusTrack) focusTrack.detach($('focus-video'));
    focusTrack = null;
    $('focus-video').hidden = true;
}
function renderView() {
    const host = participants().find(p => p.identity === 'instructor');
    const mine = room?.localParticipant?.identity === 'instructor';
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
    const screen = host?.getTrackPublication(src.ScreenShare);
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
function participants(){return room?[room.localParticipant,...room.remoteParticipants.values()]:[];}
function tileFor(p){let t=tiles.get(p.identity);if(t)return t;const el=document.createElement('div');el.className='tile';const avatar=document.createElement('div');avatar.className='avatar';avatar.textContent=p.identity.slice(0,3).toUpperCase();const video=document.createElement('video');video.autoplay=true;video.playsInline=true;video.muted=true;video.hidden=true;const tag=document.createElement('span');tag.className='tag';const state=document.createElement('span');state.className='state';el.append(avatar,video,tag,state);$('tiles').append(el);t={el,video,tag,state,track:null};tiles.set(p.identity,t);return t;}
function detachVideo(t){if(t.track){t.track.detach(t.video);t.track=null;}t.video.hidden=true;}
function permissionOf(p){return p?.attributes?.[flag]==='granted';}
function permissionText(p){return permissionOf(p)?'Permission granted':'No permission';}
function renderPermission(){
    if(!room)return;
    const granted=permissionOf(room.localParticipant);
    const label=pending==='granted'?'Granting permission — awaiting confirmation…':pending==='denied'?'Withdrawing permission — awaiting confirmation…':granted?'Permission granted — local analysis permitted':'Not granted — no analysis permitted';
    const presenter=room.localParticipant.identity==='instructor';
    $('allow').hidden=$('withdraw').hidden=presenter;
    $('consent-status').textContent=presenter?'Instructor media is excluded from observation.':label;
    $('allow').disabled=busy||ending||granted;
    $('withdraw').disabled=busy||ending||!granted;
    $('cam').disabled=busy||ending;$('mic').disabled=busy||ending;
    const camFeedback=$('camera-feedback');
    if(camFeedback){
        if(presenter){camFeedback.textContent='';}
        else if(!room.localParticipant.isCameraEnabled){
            camFeedback.textContent=granted?'Camera is off — turn on your camera to begin observation.':'';
        }else{
            const settings=room.localParticipant.getTrackPublication(LivekitClient.Track.Source.Camera)?.track?.mediaStreamTrack?.getSettings?.();
            if(settings?.width && settings?.height){
                const fps=settings.frameRate?`, ${Math.round(settings.frameRate)} fps`:'';
                const low=(settings.frameRate && settings.frameRate<8)?' Low frame rate — check lighting or connection.':' Keep one face centred and well lit.';
                camFeedback.textContent=`Camera active (${settings.width}×${settings.height}${fps}).${low}`;
            }else{
                camFeedback.textContent='Camera active. Keep one face centred and well lit.';
            }
        }
    }
}
function deadline(promise,ms=8000){let timer;return Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('Update timed out')),ms);})]).finally(()=>clearTimeout(timer));}
async function confirmPermission(r,value){
    const p=r.localParticipant;
    guardGrant=value==='granted'?newId():'';
    await deadline(p.setAttributes({[flag]:value,[generation]:guardGrant}));
    const until=Date.now()+6000;
    while(room===r&&!ending&&p.attributes?.[flag]!==value&&Date.now()<until){await new Promise(resolve=>setTimeout(resolve,100));}
    if(room!==r||ending||p.attributes?.[flag]!==value)throw new Error('Permission not confirmed');
}
function render(){if(!room)return;const people=participants(), ids=new Set(people.map(p=>p.identity));for(const [id,t] of tiles)if(!ids.has(id)){detachVideo(t);t.el.remove();tiles.delete(id);}const wantedAudio=new Map();$('roster').replaceChildren();for(const p of people){const local=p===room.localParticipant,t=tileFor(p);const camera=p.getTrackPublication(LivekitClient.Track.Source.Camera);const mic=p.getTrackPublication(LivekitClient.Track.Source.Microphone);const cameraTrack=camera&&!camera.isMuted?camera.track:null;if(t.track!==cameraTrack){detachVideo(t);if(cameraTrack){cameraTrack.attach(t.video);t.track=cameraTrack;t.video.hidden=false;}}t.tag.textContent=(p.name || p.identity)+(p.identity==='instructor'?' · Instructor':'')+(local?' · You':'');t.state.textContent=cameraTrack?'Camera on':'Camera unavailable';if(!local&&mic?.track&&!mic.isMuted)wantedAudio.set(mic.trackSid,mic.track);const line=document.createElement('div');line.className='roster-item';const a=document.createElement('span'),b=document.createElement('span');a.textContent=(p.identity==='engageguard-observer'?'EngageGuard observer':(p.name || p.identity))+(local?' (you)':'');b.textContent=p.identity==='engageguard-observer'?'Local analysis service':permissionText(p);line.append(a,b);$('roster').append(line);}for(const [sid,a] of attachments)if(!wantedAudio.has(sid)){a.track.detach(a.el);a.el.remove();attachments.delete(sid);}for(const [sid,track] of wantedAudio)if(!attachments.has(sid)){const el=track.attach();el.autoplay=true;document.body.append(el);attachments.set(sid,{track,el});}$('count').textContent=`${people.length} connection${people.length===1?'':'s'}`;$('meeting-meta').textContent='Private invitation room · Live video transport';$('cam').textContent=room.localParticipant.isCameraEnabled?'Camera on':'Camera off';$('mic').textContent=room.localParticipant.isMicrophoneEnabled?'Microphone on':'Microphone off';renderPermission();renderView();syncGuard();}
function cleanup(){resetGuard();guardKey="";focused=false;resetVideo();$('spotlight').hidden=true;$('tiles').hidden=false;$('meeting').classList?.remove('focused');$('feed').value='auto';for(const t of tiles.values()){detachVideo(t);t.el.remove();}tiles.clear();for(const a of attachments.values()){a.track.detach(a.el);a.el.remove();}attachments.clear();if(refreshTimer!==null)clearInterval(refreshTimer);refreshTimer=null;room=null;pending=null;busy=false;ending=false;$('meeting').hidden=true;$('lobby').hidden=false;$('connection').textContent='Offline';$('join').disabled=false;$('adult').checked=false;showLobby();}
async function leave(message){
    if(!room||ending)return;
    const r=room;ending=true;pending='denied';resetGuard();renderPermission();
    // Stop local camera and disconnect without waiting indefinitely for attribute propagation.
    try{await deadline(Promise.allSettled([r.localParticipant.setCameraEnabled(false),r.localParticipant.setAttributes({[flag]:'denied',[generation]:''})]),1500);}catch{}
    try{await deadline(r.disconnect(),5000);}catch{}
    if(room===r)cleanup();status(message||'You left the meeting. A new invite may be needed to rejoin.');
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
        $('token').value = $('code').value = '';
        status('Connecting with camera and microphone off…');
        r = new LivekitClient.Room({adaptiveStream:true, dynacast:true});
        room = r;
        const ev=LivekitClient.RoomEvent;for(const n of ['ParticipantConnected','ParticipantDisconnected','TrackSubscribed','TrackUnsubscribed','TrackMuted','TrackUnmuted','LocalTrackPublished','LocalTrackUnpublished','ParticipantAttributesChanged'])if(ev[n])r.on(ev[n],()=>{if(room===r)render();});r.on(ev.Disconnected,()=>{if(room===r){cleanup();status('Disconnected from the room.');}});r.on(ev.Reconnecting,()=>{if(room!==r)return;status('Connection interrupted; leaving to prevent silent resumption.');void leave('Connection interrupted. Rejoin using a valid invitation.');});
        await deadline(r.connect(url,token), 30000);
        await confirmPermission(r,'denied');
        if (room !== r || ending) throw new Error('Disconnected');
        $('lobby').hidden = true;
        $('meeting').hidden = false;
        $('meeting').insertBefore($('status'), $('meeting').querySelector('.workspace'));
        $('room-title').textContent = r.name || 'Meeting room';
        $('connection').textContent = 'Connected';
        busy = false;
        refreshTimer = setInterval(()=>{if(room===r&&!ending)render();},1500);
        render();
        status('Connected. Camera, microphone and observation permission are off.');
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
async function action(fn,error){if(!room||busy||ending)return;const r=room;busy=true;render();try{await fn(r.localParticipant,r);}catch{if(room===r&&!ending)status(error);}finally{if(room===r){busy=false;pending=null;render();}}}
$('cam').onclick=()=>action(async p=>{await p.setCameraEnabled(!p.isCameraEnabled,{resolution:{width:640,height:360,frameRate:15},facingMode:'user'});status('Camera setting updated.');},'Camera unavailable or permission denied.');
$('mic').onclick=()=>action(async p=>{await p.setMicrophoneEnabled(!p.isMicrophoneEnabled);status('Microphone setting updated.');},'Microphone unavailable or permission denied.');
$('allow').onclick=()=>action(async(p,r)=>{
    pending='granted';renderPermission();
    try{await confirmPermission(r,'granted');status('Observation permission confirmed by LiveKit. Studio may take a few seconds to refresh.');}
    catch{if(room===r&&!ending)await leave('Permission could not be confirmed. Disconnected to prevent uncertain analysis; rejoin to try again.');}
},'Permission update failed.');
$('withdraw').onclick=()=>action(async(p,r)=>{
    resetGuard();pending='denied';renderPermission();
    try{await deadline(Promise.all([confirmPermission(r,'denied'),p.setCameraEnabled(false)]));if(room===r&&!ending)status('Permission withdrawn and camera turned off.');}
    catch{if(room===r&&!ending)await leave('Withdrawal could not be confirmed. Disconnected instead.');}
},'Meeting disconnected.');
$('audio').onclick=()=>action(async()=>{await room.startAudio();status('Remote audio enabled.');},'Browser blocked audio. Try again.');
$('leave').onclick=()=>void leave();
window.addEventListener('pagehide',()=>{resetGuard();if(room)void room.disconnect();});

$('permission-shortcut').onclick=()=>$('permission-panel').focus();

// Each permission grant and channel revision scopes both heartbeats and retries.
const generation='eg_observation_generation';
const newId=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('');
const keys={kind:'keyboard_count',label:'key-status',revision:0};
const sound={kind:'sustained_sound',label:'sound-status',revision:0};
const states={disabled:'Disabled',awaiting_permission:'Awaiting permission',active:'Active',
    temporarily_unavailable:'Temporarily unavailable',unsupported:'Unsupported',
    delivery_failed:'Delivery failed',disconnected:'Disconnected'};
let keyTotal=0, localTotal=0, sourceNode=null, samples=null, previousTick=0, previousThreshold=null;
let guardGrant='', audioReady=false;
function guardAllowed(){
    const p=room?.localParticipant;
    return !!(guardKey && p && p.identity!=='instructor' && !ending && pending!=='denied' &&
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
                body:JSON.stringify(body),redirect:'error',signal:request.signal});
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
async function reportGuard(channel,value,threshold){
    if(!guardAllowed() || !['active','delivery_failed'].includes(channel.state))return;
    const {kind,revision}=channel;
    const body={kind,value,threshold,id:newId(),revision,grant:guardGrant};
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
    for(const channel of [keys,sound]){
        channel.abort?.abort();
        channel.state=null;channel.revision++;channel.sync=null;
        $(channel.label).textContent=ending || !room?'Disconnected':'Disabled';
    }
    clearClip();
    $('clip-controls').hidden=true;
    $('guard-keys').checked=$('guard-sound').checked=false;
    $('key-tools').hidden=$('sound-tools').hidden=true;
    $('key-check').value=$('key-pad').value='';
    $('key-result').textContent='Waiting for an edit';
    $('guard-feedback').textContent='';
    keyTotal=keyCount=localTotal=lastCount=0;lastSound=-5000;
    resetSound();$('guard-controls').hidden=true;
}
function syncGuard(){
    if(!guardAllowed()){
        if(pending!=='granted')resetGuard();
        return;
    }
    $('guard-controls').hidden=false;
    $('clip-controls').hidden=typeof MediaRecorder==='undefined';
    $('clip-record').disabled=!!recorder || !room.localParticipant.isCameraEnabled;
    if(!room.localParticipant.isCameraEnabled || (recorder && recorder.stream?.getVideoTracks?.()[0]?.readyState==='ended'))clearClip();
    if(!keys.state)transition(keys,'disabled');
    if(!sound.state)transition(sound,'disabled');
    if(soundTrack)checkSound();
}
function countActivity(){
    if(!guardAllowed() || document.hidden || !$('guard-keys').checked || keyCount>=1000)return;
    if(!['active','delivery_failed'].includes(keys.state))return;
    keyCount++;keyTotal++;
    $('key-total').textContent=keyTotal+' activities since enabling';
}
window.addEventListener('keydown',event=>{
    // Editable fields are excluded. The two empty pads have dedicated edit listeners.
    const t=event.target;
    if(event.repeat || event.isComposing || t?.isContentEditable ||
        t?.closest?.('textarea,select,[contenteditable],[data-private],input:not([type=checkbox]):not([type=button])'))return;
    countActivity();
});
for(const id of ['key-pad','key-check']){
    const pad=$(id);
    let repeat=false,seenBefore=false;
    pad.addEventListener('keydown',event=>{repeat=event.repeat;});
    for(const ev of ['keyup','blur'])pad.addEventListener(ev,()=>{repeat=seenBefore=false;pad.value='';});
    for(const ev of ['paste','cut','drop'])pad.addEventListener(ev,e=>e.preventDefault());
    function edit(event){
        if(!guardAllowed() || document.hidden || repeat || event.isComposing ||
            !['insertText','deleteContentBackward','deleteContentForward'].includes(event.inputType))return;
        if(id==='key-pad')countActivity();
        else $('key-result').textContent='Supported · '+(++localTotal)+' local edits';
    }
    pad.addEventListener('beforeinput',event=>{
        // Never read event.data, key, clipboard or the field value.
        if(event.cancelable){event.preventDefault();edit(event);seenBefore=true;queueMicrotask(()=>{seenBefore=false;});}
        else seenBefore=false;
    });
    pad.addEventListener('input',event=>{
        pad.value='';
        if(!seenBefore)edit(event);
        seenBefore=false;
    });
    pad.addEventListener('focus',()=>{
        if(id==='key-check' && !localTotal)$('key-result').textContent='No edit detected yet. If unchanged after typing, this keyboard may be unsupported.';
    });
}
$('guard-keys').onchange=()=>{
    keyCount=keyTotal=0;lastCount=performance.now();
    $('key-total').textContent='0 activities since enabling';
    const enabled=$('guard-keys').checked && guardAllowed();
    $('key-tools').hidden=!enabled;
    if(!guardAllowed())return;
    const supported=typeof KeyboardEvent!=='undefined' || typeof InputEvent!=='undefined';
    return transition(keys,enabled?(supported?'active':'unsupported'):'disabled');
};
function microphone(){
    return room?.localParticipant.getTrackPublication(LivekitClient.Track.Source.Microphone);
}
function checkSound(){
    if(!soundTrack || !guardAllowed())return false;
    const pub=microphone();
    if(!pub || pub.isMuted || pub.track?.mediaStreamTrack!==soundTrack ||
        !room.localParticipant.isMicrophoneEnabled || soundTrack.readyState!=='live' || soundTrack.enabled===false){
        resetSound();$('guard-sound').checked=false;$('sound-tools').hidden=true;
        transition(sound,'temporarily_unavailable','Enable the microphone and opt in again');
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
    $('sound-tools').hidden=!$('guard-sound').checked;
    if(!guardAllowed())return;
    if(!$('guard-sound').checked)return transition(sound,'disabled');
    const Context=globalThis.AudioContext || window.webkitAudioContext;
    if(!Context || typeof MediaStream==='undefined')return transition(sound,'unsupported','Web Audio is unavailable');
    const pub=microphone(),track=pub?.track?.mediaStreamTrack;
    if(!track || pub.isMuted || track.readyState!=='live' || !room.localParticipant.isMicrophoneEnabled){
        $('sound-resume').hidden=false;
        return transition(sound,'awaiting_permission','Enable your meeting microphone, then tap Resume monitoring');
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
        if(audioContext!==ctx || !$('guard-sound').checked || !guardAllowed())return;
        audioReady=true;checkSound();
        return sound.sync;
    }catch{
        if(!ctx || audioContext===ctx){
            resetSound();$('sound-resume').hidden=false;
            return transition(sound,'temporarily_unavailable','Check microphone permission, then tap Resume monitoring');
        }
    }
}
$('guard-sound').onchange=startSound;
$('sound-resume').onclick=startSound;
$('guard-threshold').addEventListener('input',()=>{clearLevel();checkSound();});
document.addEventListener?.('visibilitychange',()=>{clearLevel();checkSound();});
setInterval(()=>{
    if(!guardAllowed())return;
    const now=performance.now();
    for(const channel of [keys,sound]){
        if(channel.state && now-channel.heartbeat>=15000)channel.sync=announce(channel);
    }
    if(now-lastCount>=5000){
        if($('guard-keys').checked && keyCount)void reportGuard(keys,keyCount,0);
        keyCount=0;lastCount=now;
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
