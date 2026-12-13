'use strict';
const $=id=>document.getElementById(id), flag='eg_observation_consent_v2';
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
}
function deadline(promise,ms=8000){let timer;return Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('Update timed out')),ms);})]).finally(()=>clearTimeout(timer));}
async function confirmPermission(r,value){
    const p=r.localParticipant;
    await deadline(p.setAttributes({[flag]:value}));
    const until=Date.now()+6000;
    while(room===r&&!ending&&p.attributes?.[flag]!==value&&Date.now()<until){await new Promise(resolve=>setTimeout(resolve,100));}
    if(room!==r||ending||p.attributes?.[flag]!==value)throw new Error('Permission not confirmed');
}
function render(){if(!room)return;const people=participants(), ids=new Set(people.map(p=>p.identity));for(const [id,t] of tiles)if(!ids.has(id)){detachVideo(t);t.el.remove();tiles.delete(id);}const wantedAudio=new Map();$('roster').replaceChildren();for(const p of people){const local=p===room.localParticipant,t=tileFor(p);const camera=p.getTrackPublication(LivekitClient.Track.Source.Camera);const mic=p.getTrackPublication(LivekitClient.Track.Source.Microphone);const cameraTrack=camera&&!camera.isMuted?camera.track:null;if(t.track!==cameraTrack){detachVideo(t);if(cameraTrack){cameraTrack.attach(t.video);t.track=cameraTrack;t.video.hidden=false;}}t.tag.textContent=(p.name || p.identity)+(p.identity==='instructor'?' · Instructor':'')+(local?' · You':'');t.state.textContent=cameraTrack?'Camera on':'Camera unavailable';if(!local&&mic?.track&&!mic.isMuted)wantedAudio.set(mic.trackSid,mic.track);const line=document.createElement('div');line.className='roster-item';const a=document.createElement('span'),b=document.createElement('span');a.textContent=(p.identity==='engageguard-observer'?'EngageGuard observer':(p.name || p.identity))+(local?' (you)':'');b.textContent=p.identity==='engageguard-observer'?'Local analysis service':permissionText(p);line.append(a,b);$('roster').append(line);}for(const [sid,a] of attachments)if(!wantedAudio.has(sid)){a.track.detach(a.el);a.el.remove();attachments.delete(sid);}for(const [sid,track] of wantedAudio)if(!attachments.has(sid)){const el=track.attach();el.autoplay=true;document.body.append(el);attachments.set(sid,{track,el});}$('count').textContent=`${people.length} connection${people.length===1?'':'s'}`;$('meeting-meta').textContent='Private invitation room · Live video transport';$('cam').textContent=room.localParticipant.isCameraEnabled?'Camera on':'Camera off';$('mic').textContent=room.localParticipant.isMicrophoneEnabled?'Microphone on':'Microphone off';renderPermission();renderView();}
function cleanup(){focused=false;resetVideo();$('spotlight').hidden=true;$('tiles').hidden=false;$('meeting').classList?.remove('focused');$('feed').value='auto';for(const t of tiles.values()){detachVideo(t);t.el.remove();}tiles.clear();for(const a of attachments.values()){a.track.detach(a.el);a.el.remove();}attachments.clear();if(refreshTimer!==null)clearInterval(refreshTimer);refreshTimer=null;room=null;pending=null;busy=false;ending=false;$('meeting').hidden=true;$('lobby').hidden=false;$('connection').textContent='Offline';$('join').disabled=false;$('adult').checked=false;showLobby();}
async function leave(message){
    if(!room||ending)return;
    const r=room;ending=true;pending='denied';renderPermission();
    // Stop local camera and disconnect without waiting indefinitely for attribute propagation.
    try{await deadline(Promise.allSettled([r.localParticipant.setCameraEnabled(false),r.localParticipant.setAttributes({[flag]:'denied'})]),1500);}catch{}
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
$('cam').onclick=()=>action(async p=>{await p.setCameraEnabled(!p.isCameraEnabled,{resolution:{width:640,height:360,frameRate:15}});status('Camera setting updated.');},'Camera unavailable or permission denied.');
$('mic').onclick=()=>action(async p=>{await p.setMicrophoneEnabled(!p.isMicrophoneEnabled);status('Microphone setting updated.');},'Microphone unavailable or permission denied.');
$('allow').onclick=()=>action(async(p,r)=>{
    pending='granted';renderPermission();
    try{await confirmPermission(r,'granted');status('Observation permission confirmed by LiveKit. Studio may take a few seconds to refresh.');}
    catch{if(room===r&&!ending)await leave('Permission could not be confirmed. Disconnected to prevent uncertain analysis; rejoin to try again.');}
},'Permission update failed.');
$('withdraw').onclick=()=>action(async(p,r)=>{
    pending='denied';renderPermission();
    try{await deadline(Promise.all([confirmPermission(r,'denied'),p.setCameraEnabled(false)]));if(room===r&&!ending)status('Permission withdrawn and camera turned off.');}
    catch{if(room===r&&!ending)await leave('Withdrawal could not be confirmed. Disconnected instead.');}
},'Meeting disconnected.');
$('audio').onclick=()=>action(async()=>{await room.startAudio();status('Remote audio enabled.');},'Browser blocked audio. Try again.');
$('leave').onclick=()=>void leave();
window.addEventListener('pagehide',()=>{if(room)void room.disconnect();});

$('permission-shortcut').onclick=()=>$('permission-panel').focus();
