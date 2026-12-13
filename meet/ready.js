'use strict';
(() => {
    const meeting = document.getElementById('meeting');
    const button = document.getElementById('egr-fullscreen');
    const warning = document.getElementById('egr-browser-warning');

    function capabilities() {
        const issues = [];
        if (!window.isSecureContext) issues.push('Open the secure invitation from your host.');
        if (!navigator.mediaDevices?.getUserMedia) issues.push('Camera and microphone unavailable.');
        if (!window.LivekitClient) issues.push('Meeting software could not load.');
        if (!navigator.onLine) issues.push('Browser offline.');
        warning.textContent = issues.join(' ');
        warning.hidden = !issues.length;
    }
    capabilities();
    for (const event of ['online','offline','load']) window.addEventListener(event, capabilities);

    function expanded() {
        return document.fullscreenElement === meeting || meeting.classList.contains('expanded');
    }
    function update() {
        button.textContent = expanded() ? 'Exit fullscreen' : 'Fullscreen';
        button.setAttribute('aria-pressed', String(expanded()));
    }
    async function exit() {
        meeting.classList.remove('expanded');
        if (document.fullscreenElement === meeting) await document.exitFullscreen();
        update();
    }
    button.addEventListener('click', async () => {
        if (expanded()) { await exit(); return; }
        try {
            if (!meeting.requestFullscreen) throw Error();
            await meeting.requestFullscreen();
        } catch {
            meeting.classList.add('expanded');
        }
        update();
    });
    document.addEventListener('fullscreenchange', update);
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && expanded()) void exit();
    });
    new MutationObserver(() => {if (meeting.hidden && expanded()) void exit();})
        .observe(meeting,{attributes:true,attributeFilter:['hidden']});
})();
