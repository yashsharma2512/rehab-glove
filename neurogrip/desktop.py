"""Native desktop controls for the Flask glove service."""
import json
import logging
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog

from desktop_service import DesktopService, ROOT, read_config, join_wifi


class GloveWindow:
    def __init__(self,root,db_path=None):
        self.root=root
        self.closed=False
        self.busy=False
        self.events=queue.Queue()
        self.record_cancel=threading.Event()
        self.profile_id=None
        self.cal_step=None
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        self.service=DesktopService(db_path)
        root.title('Rehab Glove · Control Centre')
        root.geometry('1120x790')
        root.minsize(920,700)
        root.configure(bg='#eef3f9')
        style=ttk.Style(root)
        style.theme_use('clam')
        style.configure('.',font=('Segoe UI',11))
        style.configure('TFrame',background='#eef3f9')
        style.configure('TLabel',background='#eef3f9',foreground='#192b47')
        style.configure('Title.TLabel',font=('Segoe UI',24,'bold'))
        style.configure('TButton',padding=(14,9))
        style.configure('Accent.TButton',background='#1765cc',foreground='white')
        style.configure('Stop.TButton',background='#ae2034',foreground='white')
        style.configure('TNotebook.Tab',padding=(14,10))
        outer=ttk.Frame(root,padding=24)
        outer.pack(fill='both',expand=True)
        header=ttk.Frame(outer); header.pack(fill='x')
        ttk.Label(header,text='Rehab Glove',style='Title.TLabel').pack(side='left')
        self.status=tk.StringVar(value='Choose your connection and press Connect.')
        ttk.Button(header,text='STOP assistance',style='Stop.TButton',command=self.stop).pack(side='right')
        ttk.Label(outer,textvariable=self.status,wraplength=1030).pack(anchor='w',pady=(12,16))
        userbar=ttk.Frame(outer); userbar.pack(fill='x',pady=(0,14))
        ttk.Label(userbar,text='Current user').pack(side='left',padx=(0,12))
        self.profile_combo=ttk.Combobox(userbar,state='readonly',width=30)
        self.profile_combo.pack(side='left')
        self.profile_combo.bind('<<ComboboxSelected>>',self.select_profile)
        ttk.Button(userbar,text='New user',command=self.new_profile).pack(side='left',padx=10)
        self.connection_state=tk.StringVar(value='Disconnected')
        ttk.Label(userbar,textvariable=self.connection_state).pack(side='right')
        self.tabs=ttk.Notebook(outer); self.tabs.pack(fill='both',expand=True)
        self.pages={}
        for name in ('Connection','Live hand','Calibration','Sessions','User settings'):
            page=ttk.Frame(self.tabs,padding=22)
            self.tabs.add(page,text=name)
            self.pages[name]=page
        self.build_connection()
        self.build_live()
        self.build_calibration()
        self.build_sessions()
        self.build_profiles()
        ttk.Label(outer,text='Assistance is never armed by this app. The stop button stops PWM; use a physical release for tendon tension.',
                  wraplength=1030).pack(anchor='w',pady=(14,0))
        self.refresh_profiles()
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(100,self.tick)

    def run(self,task,done=None):
        if self.busy:
            messagebox.showinfo('Please wait','An operation is in progress. Use STOP to cancel a recording.',parent=self.root)
            return
        self.busy=True
        self.profile_combo.configure(state='disabled')
        def work():
            try: self.events.put(('done',done,task()))
            except Exception as exc: self.events.put(('error',None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def require_profile(self):
        if self.profile_id is None:
            raise ValueError('Create or choose a user first.')
        return self.profile_id

    def build_connection(self):
        page=self.pages['Connection']
        ttk.Label(page,text='Connect once. Keep everything in this window.',font=('Segoe UI',17,'bold')).pack(anchor='w',pady=(0,12))
        try: settings=json.loads((ROOT/'.connection.json').read_text())
        except (OSError,ValueError): settings={}
        if not isinstance(settings,dict): settings={}
        config=read_config()
        self.mode=tk.StringVar(value='Wi-Fi')
        modes=ttk.Frame(page); modes.pack(anchor='w',pady=8)
        for mode in ('Wi-Fi','USB','Demo'):
            ttk.Radiobutton(modes,text=mode,variable=self.mode,value=mode,command=self.change_mode).pack(side='left',padx=(0,25))
        form=ttk.Frame(page); form.pack(fill='x',pady=10)
        self.connection_form=form
        self.address=tk.StringVar(value=settings.get('address','192.168.4.1'))
        config_key=config.get('DEVICE_KEY','')
        self.key=tk.StringVar(value=(config_key if not config_key.startswith('change-') else '') or settings.get('key') or config_key)
        self.ssid=tk.StringVar(value=settings.get('ssid',config.get('AP_SSID','RehabGlove')))
        self.password=tk.StringVar(value=settings.get('password',config.get('AP_PASSWORD','')))
        for row,(label,var,secret) in enumerate((('Glove address',self.address,False),('Device key',self.key,True),
                                               ('Glove Wi-Fi name',self.ssid,False),('Wi-Fi password',self.password,True))):
            ttk.Label(form,text=label).grid(row=row,column=0,sticky='w',padx=(0,20),pady=7)
            ttk.Entry(form,textvariable=var,show='•' if secret else '',width=45).grid(row=row,column=1,sticky='ew',pady=7)
        form.columnconfigure(1,weight=1)
        form.pack_forget()
        ttk.Button(modes,text='Connection settings',command=self.toggle_connection_settings).pack(side='left')
        self.autojoin=tk.BooleanVar(value=settings.get('autojoin',True))
        self.join_option=ttk.Checkbutton(page,text='Join glove Wi-Fi automatically',variable=self.autojoin)
        self.join_option.pack(anchor='w',pady=6)
        ports=ttk.Frame(page); ports.pack(fill='x',pady=12)
        self.port_frame=ports
        ttk.Label(ports,text='USB port').pack(side='left',padx=(0,20))
        self.port=ttk.Combobox(ports,state='readonly',width=40); self.port.pack(side='left')
        ttk.Button(ports,text='Find USB glove',command=self.refresh_ports).pack(side='left',padx=10)
        self.refresh_ports()
        ports.pack_forget()
        buttons=ttk.Frame(page); buttons.pack(anchor='w',pady=8)
        self.connection_buttons=buttons
        ttk.Button(buttons,text='Connect',style='Accent.TButton',command=self.connect).pack(side='left')
        ttk.Button(buttons,text='Disconnect',command=self.disconnect).pack(side='left',padx=10)
        ttk.Label(page,text='Wi-Fi details are read from your firmware configuration and remembered locally. Demo works without a glove. '
                  'Connecting directly to glove Wi-Fi may disconnect this computer from the internet.',wraplength=950).pack(anchor='w',pady=12)

    def change_mode(self):
        self.port_frame.pack_forget()
        self.join_option.pack_forget()
        if self.mode.get()=='USB': self.port_frame.pack(fill='x',pady=12,before=self.connection_buttons)
        elif self.mode.get()=='Wi-Fi': self.join_option.pack(anchor='w',pady=6,before=self.connection_buttons)

    def toggle_connection_settings(self):
        if self.connection_form.winfo_manager(): self.connection_form.pack_forget()
        else: self.connection_form.pack(fill='x',pady=10,before=self.connection_buttons)

    def refresh_ports(self):
        from serial.tools import list_ports
        self.ports=list(list_ports.comports())
        self.port['values']=[f'{p.device} — {p.description}' for p in self.ports]
        candidates=[i for i,p in enumerate(self.ports) if p.vid in {0x10c4,0x1a86,0x0403,0x303a} or 'esp32' in p.description.lower()]
        if len(candidates)==1: self.port.current(candidates[0])
        else: self.port.set('Select the ESP32 port')

    def connect(self):
        mode=self.mode.get()
        settings={'address':self.address.get().strip(),'key':self.key.get(),'ssid':self.ssid.get().strip(),
                  'password':self.password.get(),'autojoin':self.autojoin.get()}
        port=self.ports[self.port.current()].device if self.port.current()>=0 else ''
        self.status.set('Connecting…')
        def task():
            if mode=='Wi-Fi':
                if len(settings['key'])<16: raise ValueError('Enter the device key used in your firmware (at least 16 characters).')
                if settings['autojoin'] and settings['address']=='192.168.4.1':
                    join_wifi(settings['ssid'],settings['password'])
                (ROOT/'.connection.json').write_text(json.dumps(settings,indent=2))
            self.service.connect(mode,settings['address'],settings['key'],port)
        self.run(task,lambda _:self.reset_calibration('Waiting for glove readings…' if mode!='Demo' else 'Demo connected — synthetic readings.'))

    def disconnect(self):
        self.record_cancel.set()
        if self.busy:
            self.status.set('Stopping current operation. Try Disconnect when it finishes.')
            return
        self.run(self.service.disconnect,lambda _:self.reset_calibration('Disconnected.'))

    def build_live(self):
        page=self.pages['Live hand']
        ttk.Label(page,text='Your movement, live',font=('Segoe UI',17,'bold')).pack(anchor='w')
        self.canvas=tk.Canvas(page,bg='#e1ebf7',height=290,highlightthickness=0)
        self.canvas.pack(fill='both',expand=True,pady=12)
        self.readings=ttk.Treeview(page,columns=('finger','raw','curl','angle'),show='headings',height=4)
        for column,label in zip(('finger','raw','curl','angle'),('Finger','Sensor reading','Calibrated curl','Estimated bend')):
            self.readings.heading(column,text=label); self.readings.column(column,width=180,anchor='center')
        for i,name in enumerate(('Index','Middle','Ring','Pinky')): self.readings.insert('', 'end',iid=str(i),values=(name,'—','—','—'))
        self.readings.pack(fill='x')
        ttk.Label(page,text='The hand is a schematic of overall finger curl. Individual joint angles and the thumb are not measured.',wraplength=950).pack(anchor='w',pady=10)

    def draw_hand(self,curls):
        import math
        canvas=self.canvas
        canvas.delete('all')
        center=max(canvas.winfo_width(),700)/2
        canvas.create_rectangle(center-130,170,center+130,280,fill='#234f88',outline='')
        canvas.create_line(center-125,235,center-200,185,fill='#6889b0',width=28,capstyle='round')
        canvas.create_text(center-225,160,text='Thumb\nunmeasured',fill='#40546c',font=('Segoe UI',10))
        for i,(name,length) in enumerate(zip(('Index','Middle','Ring','Pinky'),(125,145,130,100))):
            x=center-95+i*63
            curl=curls[i] if curls and curls[i] is not None else 0
            y=170-length*(1-.70*curl/100)
            canvas.create_line(x,170,x,y,fill='#2676cc',width=32,capstyle='round')
            canvas.create_oval(x-9,y-9,x+9,y+9,fill='#61b5f5',outline='')
            canvas.create_text(x,15,text=name,fill='#192b47',font=('Segoe UI',11,'bold'))
        canvas.create_text(center,255,text='CALIBRATED CURL' if curls else 'CALIBRATE TO ANIMATE',fill='white',font=('Segoe UI',11,'bold'))

    def build_calibration(self):
        page=self.pages['Calibration']
        ttk.Label(page,text='Straight hand → comfortable curl',font=('Segoe UI',17,'bold')).pack(anchor='w',pady=(0,18))
        self.cal_prompt=tk.StringVar(value='Choose a user, connect the glove, then press Start calibration.')
        ttk.Label(page,textvariable=self.cal_prompt,wraplength=930,font=('Segoe UI',13)).pack(anchor='w',pady=14)
        ttk.Button(page,text='Start calibration',style='Accent.TButton',command=self.start_calibration).pack(anchor='w',pady=10)
        self.baseline_button=ttk.Button(page,text='Capture straight hand',state='disabled',command=self.capture_baseline)
        self.baseline_button.pack(anchor='w',pady=10)
        ttk.Label(page,text='Optional measured curl angles: index, middle, ring, pinky').pack(anchor='w',pady=(20,6))
        self.measured=tk.StringVar()
        ttk.Entry(page,textvariable=self.measured,width=45).pack(anchor='w')
        ttk.Label(page,text='Leave blank for percent curl only. Enter measured values such as 70, 80, 65, 50 to estimate degrees.',wraplength=930).pack(anchor='w',pady=8)
        self.curl_button=ttk.Button(page,text='Capture curl and save',state='disabled',command=self.capture_curl)
        self.curl_button.pack(anchor='w',pady=10)
        ttk.Button(page,text='Cancel calibration',command=self.cancel_calibration).pack(anchor='w',pady=10)

    def start_calibration(self):
        try: pid=self.require_profile()
        except ValueError as exc: return messagebox.showinfo('Choose a user',str(exc),parent=self.root)
        self.run(lambda:self.service.call(f'profiles/{pid}/calibration/start',{}),lambda _:self.calibration_straight())

    def calibration_straight(self):
        self.cal_step='straight'
        self.service.demo_pose='straight'
        self.profile_combo.configure(state='disabled')
        self.cal_prompt.set('Keep your hand straight, or at your comfortable starting pose. Hold still for two seconds, then capture.')
        self.baseline_button.configure(state='disabled'); self.curl_button.configure(state='disabled')
        self.root.after(2000,lambda:self.baseline_button.configure(state='normal') if self.cal_step=='straight' else None)
        self.tabs.select(self.pages['Calibration'])

    def capture_baseline(self):
        self.run(lambda:self.service.call('calibration/baseline',{}),lambda _:self.calibration_curl())

    def calibration_curl(self):
        self.cal_step='curl'
        self.service.demo_pose='curl'
        self.baseline_button.configure(state='disabled')
        self.cal_prompt.set('Curl your fingers comfortably. Hold still for two seconds, then capture. Do not force your movement.')
        self.root.after(2000,lambda:self.curl_button.configure(state='normal') if self.cal_step=='curl' else None)

    def capture_curl(self):
        try:
            entered=self.measured.get().strip()
            data={'angles_deg':[float(v.strip()) for v in entered.split(',')]} if entered else {}
        except ValueError:
            return messagebox.showerror('Check angles','Enter four comma-separated numbers or leave blank.',parent=self.root)
        def task():
            self.service.call('calibration/curl',data)
            return self.service.call('calibration/finish',{})
        self.run(task,lambda _:self.reset_calibration('Calibration saved. Open Live hand to see your movement.'))

    def reset_calibration(self,message):
        self.cal_step=None
        self.service.demo_pose='move'
        self.profile_combo.configure(state='readonly')
        self.baseline_button.configure(state='disabled'); self.curl_button.configure(state='disabled')
        self.cal_prompt.set(message); self.status.set(message)

    def cancel_calibration(self):
        self.run(lambda:self.service.call('calibration/cancel',{}),lambda _:self.reset_calibration('Calibration cancelled; saved baseline kept.'))

    def build_sessions(self):
        page=self.pages['Sessions']
        ttk.Label(page,text='Record and review movement',font=('Segoe UI',17,'bold')).pack(anchor='w',pady=(0,14))
        ttk.Label(page,text='Each recording lasts 10 seconds. Assistance is stopped before collection.\nUse separate recordings for each user. Pattern identification is experimental.',wraplength=940).pack(anchor='w',pady=8)
        row=ttk.Frame(page); row.pack(anchor='w',pady=18)
        for label,kind in (('Record training session','record'),('Identify movement pattern','identify'),('Practice candidates','suggest')):
            ttk.Button(row,text=label,command=lambda k=kind:self.record(k)).pack(side='left',padx=(0,10))
        self.session_text=tk.Text(page,height=15,wrap='word',font=('Segoe UI',11),bg='white',fg='#192b47',relief='flat',padx=16,pady=16)
        self.session_text.pack(fill='both',expand=True)
        self.session_text.insert('end','Record at least three separate sessions per user for at least two users before trying identification.\n\nPractice candidates require measured angle calibration and approved limits in User settings.')
        self.session_text.configure(state='disabled')
        ttk.Button(page,text='Export this user’s recordings',command=self.export).pack(anchor='w',pady=12)

    def show_result(self,text):
        self.session_text.configure(state='normal'); self.session_text.delete('1.0','end')
        self.session_text.insert('end',text); self.session_text.configure(state='disabled')

    def record(self,kind):
        try:
            pid=self.require_profile()
            if self.cal_step: raise ValueError('Finish or cancel calibration first.')
        except ValueError as exc: return messagebox.showinfo('Not ready',str(exc),parent=self.root)
        self.record_cancel.clear()
        def task():
            self.service.call('stop',{})
            for remaining in range(10,0,-1):
                self.events.put(('status',None,f'Move comfortably — {remaining} seconds remaining.'))
                if self.record_cancel.wait(1): raise ValueError('Recording cancelled.')
            path={'record':f'profiles/{pid}/sessions','identify':'identify','suggest':f'profiles/{pid}/suggestions'}[kind]
            return self.service.call(path,{'seconds':10})
        def done(result):
            if kind=='record': text=f"Training session {result['session_id']} saved for user {pid}."
            elif kind=='identify':
                candidate=self.service.engine.profile(result['match'])['name'] if result['match'] else 'Unknown / ambiguous'
                text=f'Candidate: {candidate}\n{result["reason"]}\n\nConfirm the user manually. This result does not change the selected user or assistance.'
            elif 'fingers' not in result: text=result.get('message','No practice candidate available.')
            else:
                text='For clinician review; no assistance is started.\n\n'+'\n'.join(
                    f"{f['finger'].title()}: observed {f['observed_min_deg']:.1f}–{f['observed_max_deg']:.1f}°, candidate target {str(f['candidate_target_deg'])+'°' if f['candidate_target_deg'] is not None else 'withheld'}"
                    for f in result['fingers'])
            self.show_result(text); self.status.set('Recording complete.')
        self.run(task,done)

    def build_profiles(self):
        page=self.pages['User settings']
        ttk.Label(page,text='Approved practice limits',font=('Segoe UI',17,'bold')).pack(anchor='w',pady=(0,16))
        ttk.Label(page,text='Enter clinician-approved maximum bend angles only. These bound practice candidates; they do not configure servo travel.',wraplength=930).pack(anchor='w',pady=10)
        self.limit_vars=[]
        for finger in ('Index','Middle','Ring','Pinky'):
            row=ttk.Frame(page); row.pack(anchor='w',pady=7)
            ttk.Label(row,text=finger,width=14).pack(side='left')
            var=tk.StringVar(); self.limit_vars.append(var)
            ttk.Entry(row,textvariable=var,width=12).pack(side='left')
            ttk.Label(row,text='degrees').pack(side='left',padx=12)
        ttk.Button(page,text='Save approved limits',command=self.save_limits).pack(anchor='w',pady=18)
        ttk.Label(page,text='Sensor calibration is saved separately for each user. Recalibrate when glove placement changes.',wraplength=930).pack(anchor='w',pady=10)

    def save_limits(self):
        try:
            pid=self.require_profile()
            limits=[float(var.get()) for var in self.limit_vars]
        except ValueError: return messagebox.showerror('Check limits','Choose a user and enter four approved angles.',parent=self.root)
        self.run(lambda:self.service.call(f'profiles/{pid}',{'limits':limits},method='PATCH'),lambda _:self.status.set('Approved practice limits saved.'))

    def refresh_profiles(self,selected=None):
        self.profiles=self.service.engine.profiles()
        self.profile_combo['values']=[f"{p['id']} · {p['name']}" for p in self.profiles]
        if self.profiles:
            index=next((i for i,p in enumerate(self.profiles) if p['id']==selected),0)
            self.profile_combo.current(index); self.select_profile()

    def select_profile(self,event=None):
        index=self.profile_combo.current()
        if index<0: return
        self.profile_id=self.profiles[index]['id']
        profile=self.service.engine.profile(self.profile_id)
        for i,var in enumerate(self.limit_vars): var.set('' if profile['limits'] is None else str(profile['limits'][i]))

    def new_profile(self):
        if self.cal_step or self.busy:
            return messagebox.showinfo('Please wait','Finish the current operation first.',parent=self.root)
        name=simpledialog.askstring('New user','User name:',parent=self.root)
        if name is None: return
        try: self.refresh_profiles(self.service.engine.create(name))
        except ValueError as exc: messagebox.showerror('Check name',str(exc),parent=self.root)

    def export(self):
        try: pid=self.require_profile()
        except ValueError as exc: return messagebox.showinfo('Choose a user',str(exc),parent=self.root)
        path=filedialog.asksaveasfilename(parent=self.root,title='Save user recordings',defaultextension='.json',filetypes=[('JSON files','*.json')])
        if not path: return
        def task():
            Path(path).write_text(json.dumps(self.service.call(f'profiles/{pid}/export'),indent=2),encoding='utf-8')
        self.run(task,lambda _:self.status.set('User recordings exported.'))

    def stop(self):
        self.record_cancel.set()
        def task():
            try:
                self.service.stream.command('STOP')
                self.events.put(('status',None,'STOP sent. Verify the glove has released; use the physical release if needed.'))
            except (ValueError,OSError):
                self.events.put(('status',None,'STOP could not be delivered. Use the physical cutoff/release.'))
        threading.Thread(target=task,daemon=True).start()

    def tick(self):
        if self.closed: return
        try:
            while True:
                kind,callback,result=self.events.get_nowait()
                if kind=='status': self.status.set(result)
                elif kind=='error':
                    self.busy=False; self.status.set(result)
                    self.profile_combo.configure(state='disabled' if self.cal_step else 'readonly')
                    messagebox.showerror('Could not complete',result,parent=self.root)
                else:
                    self.busy=False
                    if callback: callback(result)
                    self.profile_combo.configure(state='disabled' if self.cal_step else 'readonly')
        except queue.Empty: pass
        stream=self.service.stream
        with stream.lock:
            sample=dict(stream.latest) if stream.latest else None
        fresh=bool(sample and time.monotonic()-sample['t']<=1)
        self.connection_state.set(('DEMO · ' if self.service.mode=='Demo' else '')+('Connected' if fresh else 'Waiting for glove' if self.service.mode else 'Disconnected'))
        curls=angles=None
        if fresh and self.profile_id:
            curls=self.service.engine.curl_percent(self.profile_id,sample['raw'])
            angles=self.service.engine.angles(self.profile_id,sample['raw'])
        for i,name in enumerate(('Index','Middle','Ring','Pinky')):
            self.readings.item(str(i),values=(name,sample['raw'][i] if fresh else '—',
                f'{curls[i]:.0f}%' if curls and curls[i] is not None else '—',f'{angles[i]:.1f}°' if angles and angles[i] is not None else '—'))
        self.draw_hand(curls)
        self.root.after(200,self.tick)

    def close(self):
        self.closed=True
        self.record_cancel.set()
        self.status.set('Disconnecting…')
        def shutdown():
            self.service.close()
        worker=threading.Thread(target=shutdown,daemon=True); worker.start()
        def finish():
            if worker.is_alive(): self.root.after(100,finish)
            else: self.root.destroy()
        self.root.after(100,finish)
