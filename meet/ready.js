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

    // Inline paths keep the guest page self-contained under its existing CSP.
    const paths = {
        "mic": "M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM5 10v1a7 7 0 0 0 14 0v-1M12 18v4",
        "micOff": "M3 3l18 18M9 5a3 3 0 0 1 6 0v6M5 10v1a7 7 0 0 0 12 5M12 18v4M19 11v-1",
        "cam": "M3 5h12v14H3zM15 10l6-4v12l-6-4",
        "camOff": "M2 2l20 20M5 5H3v14h12v-4M10 5h5v5l6-4v11",
        "people": "M3 20v-2a5 5 0 0 1 5-5h2a5 5 0 0 1 5 5v2M9 10a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7M16 4a3.5 3.5 0 0 1 0 6M17 13q4 1 4 6",
        "shield": "M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM9 11l2 2 4-4",
        "focus": "M3 8V3h5M16 3h5v5M3 16v5h5M16 21h5v-5M12 12a3 3 0 1 0 0-6 3 3 0 0 0 0 6M7 17q5-7 10 0",
        "expand": "M3 9V3h6M15 3h6v6M3 15v6h6M15 21h6v-6",
        "leave": "M2 14q10-9 20 0v4l-6-1v-4q-4-2-8 0v4l-6 1z",
        "stop": "M5 5h14v14H5z",
        "screen": "M3 4h18v13H3zM7 21h10M12 14V7M9 10l3-3 3 3",
        "sound": "M3 9h4l5-4v14l-5-4H3zM16 9q3 3 0 6M19 6q6 6 0 12",
        "close": "M5 5l14 14M5 19L19 5"
};
    function icon(control) {
        if (control.querySelector('.icon')?.dataset.name === control.dataset.icon) return;
        control.querySelector('.icon')?.remove();
        const ns='http://www.w3.org/2000/svg';
        const svg=document.createElementNS(ns,'svg');
        svg.setAttribute('viewBox','0 0 24 24');
        svg.setAttribute('aria-hidden','true');
        svg.setAttribute('class','icon');
        svg.dataset.name=control.dataset.icon;
        const path=document.createElementNS(ns,'path');
        path.setAttribute('d',paths[control.dataset.icon]);
        svg.append(path);
        control.prepend(svg);
    }
    for(const control of document.querySelectorAll('[data-icon]')){
        icon(control);
        new MutationObserver(()=>icon(control)).observe(control,{childList:true,attributes:true,attributeFilter:['data-icon']});
    }
    for(const paragraph of document.querySelectorAll('#disclosure p')){
        document.getElementById('privacy-details').append(paragraph.cloneNode(true));
    }
    const panels = [['people','people-panel'],['permission-shortcut','permission-panel']];
    function closePanels(restore=false) {
        for (const [toggle, panel] of panels) {
            const drawer=document.getElementById(panel);
            if (!drawer.hidden && restore) document.getElementById(toggle).focus();
            drawer.hidden=true;
            document.getElementById(toggle).setAttribute('aria-expanded','false');
        }
    }
    for (const [toggle,panel] of panels) {
        const trigger=document.getElementById(toggle);
        const drawer=document.getElementById(panel);
        trigger.addEventListener('click',()=>{
            const open=drawer.hidden;
            closePanels();
            if (open) {
                trigger.setAttribute('aria-expanded','true');
                drawer.hidden=false;
                drawer.scrollTop=0;
                drawer.focus();
            }
        });
        drawer.querySelector('[data-close]').onclick=()=>closePanels(true);
    }
    document.getElementById('withdraw').addEventListener('click',()=>closePanels(true));
    for (const id of ['focus','share','egr-fullscreen']) {
        const control=document.getElementById(id);
        const label=()=>{control.title=control.textContent;control.setAttribute('aria-label',control.textContent);};
        label();
        new MutationObserver(label).observe(control,{childList:true});
    }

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
        if (event.key !== 'Escape') return;
        if (panels.some(([,id])=>!document.getElementById(id).hidden)) closePanels(true);
        else if (expanded()) void exit();
    });
    new MutationObserver(() => {if (meeting.hidden) {closePanels();if(expanded()) void exit();}})
        .observe(meeting,{attributes:true,attributeFilter:['hidden']});
})();
