"""EngageGuard Meeting Host — local-only Windows desktop control panel."""
import datetime as dt
import json
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
import webbrowser

from host_support import (LOCAL_BASE, CREDENTIAL_NAMES, validate_settings, load_profile,
                          save_profile, forget_profile, parse_analyzer_line)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PYTHON = ROOT / '.venv-livekit' / 'Scripts' / 'python.exe'
BG = '#f1f5fa'; INK = '#17314a'; BLUE = '#205a91'; TEAL = '#087b77'; MUTED = '#51677a'


class HostApp:
    def __init__(self, root):
        self.root = root
        root.title('EngageGuard | Meeting Host')
        root.geometry('1000x750'); root.minsize(880, 710); root.configure(bg=BG)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.proc = None; self.events = queue.Queue(); self.invites = {}; self.room = None
        self.connected = False; self.stop_at = None; self.closing = False; self.error = None
        self.clip = None; self.clip_epoch = 0; self.invite_time = None; self.run_count = 2
        self.fields = []; self.rows = {}; self.profile_error = False
        self.url = tk.StringVar(); self.key = tk.StringVar(); self.secret = tk.StringVar()
        self.base = tk.StringVar(value=LOCAL_BASE); self.remember = tk.BooleanVar(value=False)
        self.participants = tk.StringVar(value='2'); self.interval = tk.StringVar(value='60'); self.minutes = tk.StringVar(value='15')
        self.status = tk.StringVar(value='Ready to configure'); self.detail = tk.StringVar(value='Enter your LiveKit project credentials once.'); self.room_text = tk.StringVar(value='No active room')
        self.live = tk.StringVar(value='Analyzer not running'); self.saved = tk.StringVar(value='Credentials are not saved')
        self.notice = tk.StringVar(value='Invitation links appear here after the analyzer connects.')
        self.build()
        try:
            profile = load_profile()
            if profile:
                for name in ('url','key','secret','base'):
                    getattr(self, name).set(profile[name])
                self.remember.set(True); self.saved.set('Saved for this Windows user')
                self.status.set('Ready to start'); self.detail.set('Saved credentials loaded. Choose meeting settings and start.')
        except Exception:
            self.profile_error = True
            self.saved.set('Saved profile unavailable — re-enter credentials')
        root.after(200, self.tick)

    def build(self):
        style = ttk.Style(self.root); style.theme_use('clam')
        style.configure('.', font=('Segoe UI', 10), foreground=INK, background='white')
        style.configure('Card.TFrame', background='white')
        style.configure('TLabel', background='white', foreground=INK)
        style.configure('Muted.TLabel', background='white', foreground=MUTED, font=('Segoe UI', 9))
        style.configure('Title.TLabel', font=('Segoe UI', 14, 'bold'), foreground=BLUE)
        style.configure('TButton', padding=(10,5), background='#e4edf6', foreground=INK)
        style.map('TButton', background=[('active','#cbdff0')])
        style.configure('Primary.TButton', background=TEAL, foreground='white', font=('Segoe UI',10,'bold'))
        style.map('Primary.TButton', background=[('disabled','#9cb5b5'),('active','#086762')], foreground=[('disabled','#f3f5f5')])
        style.configure('TCheckbutton', background='white')
        style.configure('TEntry', padding=3); style.configure('TCombobox', padding=3)
        header = tk.Frame(self.root, bg=BLUE, padx=24, pady=16); header.pack(fill='x')
        tk.Label(header, text='EngageGuard  /  Meeting Host', bg=BLUE, fg='white', font=('Segoe UI',20,'bold')).pack(anchor='w')
        tk.Label(header, text='Create a private room, invite participants and run live observation.', bg=BLUE, fg='#d7e7f6', font=('Segoe UI',10)).pack(anchor='w')
        main = tk.Frame(self.root, bg=BG, padx=16, pady=14); main.pack(fill='both', expand=True)
        main.columnconfigure(0, weight=1, uniform='cards'); main.columnconfigure(1, weight=1, uniform='cards'); main.rowconfigure(0, weight=1)
        left = ttk.Frame(main, style='Card.TFrame', padding=16); left.grid(row=0,column=0,sticky='nsew',padx=(0,7))
        right = ttk.Frame(main, style='Card.TFrame', padding=16); right.grid(row=0,column=1,sticky='nsew',padx=(7,0))
        ttk.Label(left,text='01  Connection settings',style='Title.TLabel').pack(anchor='w',pady=(0,8))
        for label, var, masked in [('LiveKit WebSocket URL',self.url,False),('API key',self.key,True),('API secret',self.secret,True)]:
            ttk.Label(left,text=label).pack(anchor='w')
            e=ttk.Entry(left,textvariable=var,show='•' if masked else ''); e.pack(fill='x',pady=(1,4)); self.fields.append(e)
        ck=ttk.Checkbutton(left,text='Remember credentials on this Windows account',variable=self.remember); ck.pack(anchor='w'); self.fields.append(ck)
        ttk.Label(left,textvariable=self.saved,style='Muted.TLabel',wraplength=360).pack(anchor='w',pady=(2,5))
        bar=ttk.Frame(left);bar.pack(fill='x')
        save=ttk.Button(bar,text='Save profile',command=self.save);save.pack(side='left');self.fields.append(save)
        forget=ttk.Button(bar,text='Forget saved profile',command=self.forget);forget.pack(side='left',padx=6);self.fields.append(forget)
        ttk.Separator(left).pack(fill='x',pady=6)
        ttk.Label(left,text='02  Meeting setup',style='Title.TLabel').pack(anchor='w',pady=(0,6))
        ttk.Label(left,text='Meeting page (localhost or hosted HTTPS)').pack(anchor='w')
        e=ttk.Entry(left,textvariable=self.base);e.pack(fill='x',pady=(1,4));self.fields.append(e)
        ttk.Label(left,text='Localhost = this computer only. Remote guests require a hosted Meet page.',style='Muted.TLabel',wraplength=360).pack(anchor='w')
        opts=ttk.Frame(left);opts.pack(fill='x',pady=7)
        for i,(label,var,values) in enumerate([('Participants',self.participants,('2','3','4')),('Interval (s)',self.interval,None),('Duration (min)',self.minutes,None)]):
            opts.columnconfigure(i,weight=1);ttk.Label(opts,text=label).grid(row=0,column=i,sticky='w',padx=2)
            e=ttk.Combobox(opts,textvariable=var,values=values,state='readonly',width=7) if values else ttk.Entry(opts,textvariable=var,width=7)
            e.grid(row=1,column=i,sticky='ew',padx=2,pady=3);self.fields.append(e)
        self.start_btn=ttk.Button(left,text='Start live meeting',style='Primary.TButton',command=self.start);self.start_btn.pack(fill='x',pady=(2,4))
        ttk.Label(right,text='03  Room & invitations',style='Title.TLabel').pack(anchor='w')
        tk.Label(right,textvariable=self.status,bg='#e3f2ee',fg='#075c57',font=('Segoe UI',12,'bold'),padx=12,pady=10,anchor='w').pack(fill='x',pady=(10,6))
        ttk.Label(right,textvariable=self.detail,wraplength=355,style='Muted.TLabel').pack(anchor='w',pady=(0,7))
        ttk.Label(right,textvariable=self.room_text,font=('Segoe UI',11,'bold')).pack(anchor='w')
        ttk.Label(right,textvariable=self.live,style='Muted.TLabel',wraplength=355).pack(anchor='w',pady=(3,10))
        for i in range(1,5):
            ident=f'P{i:02d}'; row=ttk.Frame(right,padding=(0,5));row.pack(fill='x')
            ttk.Label(row,text=f'Participant {i}',font=('Segoe UI',10,'bold')).pack(side='left')
            copy=ttk.Button(row,text='Copy invite',command=lambda x=ident:self.copy_invite(x),state='disabled');copy.pack(side='right')
            self.rows[ident]=copy
        ttk.Label(right,textvariable=self.notice,style='Muted.TLabel',wraplength=355).pack(anchor='w',pady=(10,8))
        ttk.Label(right,text='Each private link pre-fills its own participant token. Guests do not need your API key or secret. Share each link with one consenting adult only.',style='Muted.TLabel',wraplength=355).pack(anchor='w')
        self.stop_btn=ttk.Button(right,text='Stop analyzer',command=self.stop,state='disabled');self.stop_btn.pack(fill='x',side='bottom',pady=(5,0))
        ttk.Button(right,text='Open Studio (if running)',command=lambda:webbrowser.open('http://127.0.0.1:8541/')).pack(fill='x',side='bottom')
        tk.Label(self.root,text='Private host utility  •  Observation permission remains optional  •  Stopping analysis does not disconnect guests',bg=BG,fg=MUTED,font=('Segoe UI',9),pady=6).pack(fill='x')

    def settings(self):
        profile={k:getattr(self,k).get().strip() for k in ('url','key','secret','base')}
        try:
            count,interval,minutes=map(int,(self.participants.get(),self.interval.get(),self.minutes.get()))
            validate_settings(profile['url'],profile['key'],profile['secret'],profile['base'],count,interval,minutes)
        except (ValueError,TypeError):
            # Avoid displaying invalid URL strings or other raw inputs in errors.
            raise ValueError('Check the LiveKit Cloud URL, key, secret, meeting page, participant count, interval (15–300s) and duration (1–30 min).') from None
        return profile,count,interval,minutes

    def save(self):
        try:
            profile,*_=self.settings();save_profile(profile)
        except Exception:
            messagebox.showerror('Profile not saved','Check the connection settings. Windows encryption and the local profile folder must be available.');return
        self.remember.set(True); self.saved.set('Saved for this Windows user')

    def forget(self):
        try: forget_profile()
        except Exception: messagebox.showerror('Unable to forget','Could not remove the encrypted local profile.');return
        self.remember.set(False); self.saved.set('Credentials are not saved')
        for v in (self.url,self.key,self.secret):v.set('')

    def lock(self, active):
        for w in self.fields:
            if isinstance(w,ttk.Combobox):w.configure(state='disabled' if active else 'readonly')
            else:w.configure(state='disabled' if active else 'normal')
        self.start_btn.configure(state='disabled' if active else 'normal');self.stop_btn.configure(state='normal' if active else 'disabled')

    def start(self):
        if self.proc is not None:return
        try:profile,count,interval,minutes=self.settings()
        except ValueError as e:messagebox.showerror('Check meeting setup',str(e));return
        required=[PYTHON,ROOT/'livekit_analyzer.py',ROOT/'meet_invites.py',ROOT/'.venv'/'Scripts'/'python.exe',ROOT/'.venv-geometry'/'Scripts'/'python.exe']
        if profile['base']==LOCAL_BASE:required.append(ROOT/'meet'/'index.html')
        if any(not p.is_file() for p in required):messagebox.showerror('Missing project files','The existing analyzer, meeting files or one of the three Python environments is missing. Extract this folder into the EngageGuard project root.');return
        try:
            if self.remember.get():save_profile(profile);self.saved.set('Saved for this Windows user')
            else:forget_profile();self.saved.set('Credentials are not saved')
        except Exception:messagebox.showerror('Credential storage','Could not update the encrypted profile. Check the Windows user profile and try again.');return
        self.clear_invites();self.room=None;self.connected=False;self.error=None;self.stop_at=None;self.run_count=count
        self.room_text.set('Creating room…');self.status.set('Starting analyzer');self.detail.set('Checking the frozen checkpoint and connecting to LiveKit.');self.live.set('Waiting for connection')
        env={k:v for k,v in os.environ.items() if not k.startswith('LIVEKIT_')}
        env.update(dict(zip(CREDENTIAL_NAMES,(profile['url'],profile['key'],profile['secret']))));env['PYTHONUNBUFFERED']='1'
        command=[str(PYTHON),'-u',str(HERE/'analyzer_bridge.py'),'--participants',str(count),'--interval',str(interval),'--minutes',str(minutes),'--base',profile['base']]
        try:
            self.proc=subprocess.Popen(command,cwd=ROOT,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except OSError:self.status.set('Could not start');self.detail.set('Check the existing LiveKit virtual environment.');return
        finally:env.clear()
        self.lock(True);proc=self.proc
        def read():
            try:
                for line in proc.stdout:
                    event=parse_analyzer_line(line,profile['base'],profile['url'])
                    if event:self.events.put((proc,*event))
            finally:
                proc.stdout.close();self.events.put((proc,'exit',proc.wait()))
        threading.Thread(target=read,daemon=True).start()

    def clear_clipboard(self):
        if self.clip is not None:
            try:
                if self.root.clipboard_get()==self.clip:self.root.clipboard_clear()
            except tk.TclError:pass
        self.clip=None;self.clip_epoch+=1

    def clear_invites(self):
        self.clear_clipboard();self.invites.clear();self.invite_time=None
        for b in self.rows.values():b.configure(state='disabled')

    def copy_invite(self,identity):
        if self.proc is None or self.proc.poll() is not None or not self.connected or identity not in self.invites or self.stop_at is not None:return
        if self.invite_time is None or time.monotonic()-self.invite_time>=29*60:
            self.notice.set('Invitations may be expired. Start a new room for fresh links.');return
        self.clear_clipboard();self.clip=self.invites[identity];self.root.clipboard_clear();self.root.clipboard_append(self.clip);self.root.update_idletasks()
        self.notice.set(f'{identity} copied. Share privately; clipboard clears after 60 seconds if unchanged.')
        epoch=self.clip_epoch
        self.root.after(60000,lambda:self.clear_clipboard() if epoch==self.clip_epoch else None)

    def stop(self):
        if self.proc is None or self.stop_at is not None:return
        self.stop_at=time.monotonic();self.clear_invites();self.stop_btn.configure(state='disabled');self.status.set('Stopping analyzer');self.detail.set('Finishing cleanup. Guests may remain connected to LiveKit.')
        try:self.proc.stdin.write('STOP\n');self.proc.stdin.flush();self.proc.stdin.close()
        except (OSError,ValueError):pass

    def close(self):
        if self.proc is not None:
            if not messagebox.askyesno('Close Meeting Host?','Stop the analyzer and close the host? Participants may remain in the room.'):return
            self.closing=True;self.stop()
        else:self.clear_invites();self.root.destroy()

    def snapshot(self):
        if not self.room or not self.connected:return
        try:
            p=ROOT/'outputs'/'live_meetings'/(self.room+'.json');d=json.loads(p.read_text(encoding='utf-8'))
            age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(d['updated_at'])).total_seconds()
            if d.get('room')!=self.room or not d.get('active') or not 0<=age<8:
                self.live.set('Snapshot stale or analyzer stopped');return
            ps=d['participants'];self.live.set(f'{len(ps)} present · {sum(v.get("permission") is True for v in ps.values())} authorized · {len(d["records"])} completed observations')
        except (OSError,ValueError,KeyError,TypeError,AttributeError):self.live.set('Awaiting analyzer snapshot')

    def tick(self):
        while True:
            try:proc,kind,value=self.events.get_nowait()
            except queue.Empty:break
            if proc is not self.proc:continue
            if kind=='room':self.room=value;self.room_text.set('Room: '+value)
            elif kind=='invite' and self.stop_at is None:
                ident,link=value
                if int(ident[1:])<=self.run_count:self.invites[ident]=link
            elif kind=='connected' and self.stop_at is None:
                self.connected=True;self.invite_time=time.monotonic();self.status.set('Analyzer connected');self.detail.set('Share the individual invitation links below.');self.notice.set('Invitations are private and expire for joining after 30 minutes from creation.');
            elif kind=='error':self.error=value
            elif kind=='exit':
                self.clear_invites();self.connected=False;self.proc=None;self.lock(False);self.live.set('Analyzer not running')
                if self.error or value!=0:
                    self.status.set('Analyzer stopped with an error');self.detail.set('Error: '+(self.error or f'exit code {value}')+'. Verify credentials, port 8765, network and frozen checkpoint.');
                else:self.status.set('Analyzer stopped');self.detail.set('Start a new room to generate fresh invitations. Existing guests may remain connected.')
                self.notice.set('No active invitations in this host. Previously shared links may still be valid until expiry.')
                try:proc.stdin.close()
                except (OSError,ValueError):pass
                if self.closing:self.root.destroy();return
        if self.proc is not None:
            if self.connected and self.stop_at is None:
                for ident,b in self.rows.items():b.configure(state='normal' if ident in self.invites and self.proc.poll() is None and time.monotonic()-self.invite_time<29*60 else 'disabled')
                self.snapshot()
            if self.stop_at is not None and time.monotonic()-self.stop_at>20 and self.proc.poll() is None:
                self.stop_at=time.monotonic()
                if messagebox.askyesno('Analyzer still stopping','Force-stop the analyzer? Its last saved snapshot may be stale.'):
                    try:self.proc.terminate()
                    except OSError:pass
        self.root.after(400,self.tick)


if __name__=='__main__':
    root=tk.Tk();HostApp(root);root.mainloop()
