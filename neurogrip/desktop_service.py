"""Connection lifecycle shared by the graphical controls; no Tk dependency."""
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.error
from xml.sax.saxutils import escape

from app import Stream, create_app, serial_worker, wifi_worker
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parent


def read_config():
    values = {}
    # Local config wins; an edited example is supported without changing it.
    for name in ('config.example.h','config.h'):
        path=ROOT/'firmware'/'RehabGlove'/name
        if path.exists():
            values.update(dict(re.findall(r'const\s+char\s*\*\s*(\w+)\s*=\s*"([^"\r\n]*)"',path.read_text())))
    return values


def join_wifi(ssid,password):
    if sys.platform!='win32':
        raise ValueError('Automatic Wi-Fi joining is available on Windows. Connect to the glove Wi-Fi, then press Connect.')
    if not ssid or not 8<=len(password)<=63:
        raise ValueError('Enter the glove Wi-Fi name and its 8–63 character password in Connection.')
    xml=f'''<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
<name>{escape(ssid)}</name><SSIDConfig><SSID><hex>{ssid.encode('utf-8').hex()}</hex><name>{escape(ssid)}</name></SSID></SSIDConfig>
<connectionType>ESS</connectionType><connectionMode>manual</connectionMode>
<MSM><security><authEncryption><authentication>WPA2PSK</authentication><encryption>AES</encryption><useOneX>false</useOneX></authEncryption>
<sharedKey><keyType>passPhrase</keyType><protected>false</protected><keyMaterial>{escape(password)}</keyMaterial></sharedKey>
</security></MSM></WLANProfile>'''
    flags=subprocess.CREATE_NO_WINDOW
    # Temporary XML is deleted even on command failure; credentials are never logged.
    with tempfile.TemporaryDirectory(prefix='glove-wifi-') as folder:
        path=Path(folder)/'network.xml'
        path.write_text(xml,encoding='utf-8')
        for args in (['netsh','wlan','add','profile',f'filename={path}','user=current'],
                     ['netsh','wlan','connect',f'name={ssid}']):
            result=subprocess.run(args,capture_output=True,creationflags=flags,timeout=15)
            if result.returncode:
                raise ValueError('Windows could not join the glove Wi-Fi. Check that the glove is powered on and Wi-Fi details match.')


class DesktopService:
    def __init__(self,db_path=None,port=0):
        self.stream=Stream()
        self.app=create_app(db_path=db_path,stream=self.stream)
        self.engine=self.app.extensions['glove_engine']
        self.stop_event=threading.Event()
        self.shutdown_requested=threading.Event()
        self.worker=None
        self.mode=None
        self.ota_updating=False
        self.demo_pose='move'
        from web_control import register_web
        register_web(self)
        from servo_control import register_servos
        register_servos(self)
        self.server=make_server('127.0.0.1',port,self.app,threaded=True)
        self.url=f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever,daemon=True).start()

    def call(self,path,data=None,method=None):
        req=urllib.request.Request(self.url+'/api/'+path,
            data=json.dumps(data).encode() if data is not None else None,
            headers={'Content-Type':'application/json'},method=method)
        try:
            with urllib.request.urlopen(req,timeout=3) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise ValueError(json.load(exc).get('error','Operation failed')) from exc

    def disconnect(self):
        try: self.stream.command('STOP')
        except (ValueError,OSError): pass
        self.stop_event.set()
        if self.worker: self.worker.join(timeout=1.2)
        self.worker=None
        self.stream.command_sender=None
        self.stream.calibration=None
        with self.stream.lock:
            self.stream.latest=None
            self.stream.samples.clear()
            self.stream.boot=None
            self.stream.previous_ms=None
            self.stream.zero_baseline=None
            self.stream.error='Disconnected'
        self.mode=None

    def connect(self,mode,address='',key='',port=''):
        if mode=='Wi-Fi' and (not re.fullmatch(r'[A-Za-z0-9.-]+(?::[0-9]{1,5})?',address) or len(key)<16):
            raise ValueError('Check the glove address and device key (at least 16 characters).')
        if mode=='USB' and not port:
            raise ValueError('Select a USB port first.')
        if mode not in ('Wi-Fi','USB','Demo'):
            raise ValueError('Choose Wi-Fi, USB or Demo.')
        self.disconnect()
        self.stop_event=threading.Event()
        self.mode=mode
        event=self.stop_event
        if mode=='Wi-Fi': target=lambda: wifi_worker(self.stream,address,key,event)
        elif mode=='USB': target=lambda: serial_worker(self.stream,port,event)
        else:
            self.stream.command_sender=lambda command: None
            self.demo_pose='move'
            def target():
                begin=time.monotonic()
                while not event.is_set():
                    elapsed=time.monotonic()-begin
                    raw=([1400]*4 if self.demo_pose=='straight' else [2200]*4 if self.demo_pose=='curl' else
                         [round(1400+400*(1+math.sin(elapsed+i*.3))) for i in range(4)])
                    self.stream.accept({'type':'sample','boot':f'demo-{id(event)}','ms':int(elapsed*1000),'raw':raw,'armed':False,'fault':''})
                    event.wait(.05)
        self.worker=threading.Thread(target=target,daemon=True)
        self.worker.start()

    def close(self):
        self.disconnect()
        self.server.shutdown()
        self.server.server_close()
