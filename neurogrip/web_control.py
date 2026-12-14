"""Local browser dashboard and connection controls on the existing Flask service."""
import json
import os
from pathlib import Path
import re
import threading
import subprocess
from flask import jsonify, request, send_from_directory


def register_web(service):
    from desktop_service import ROOT, read_config, join_wifi
    app=service.app
    app.config['TRUSTED_HOSTS']=['127.0.0.1','localhost']
    folder=ROOT/'web'
    connection_lock=threading.Lock()

    @app.errorhandler(subprocess.TimeoutExpired)
    def wifi_timeout(error): return jsonify(error='Windows Wi-Fi setup timed out. Check glove power and the network settings.'),503

    def settings():
        try:
            saved=json.loads((ROOT/'.connection.json').read_text())
            if not isinstance(saved,dict): saved={}
        except (OSError,ValueError): saved={}
        config=read_config()
        key=config.get('DEVICE_KEY','')
        return {'address':saved.get('address','192.168.4.1'),
                'key':os.environ.get('GLOVE_DEVICE_KEY') or (key if not key.startswith('change-') else '') or saved.get('key') or key,
                'ssid':saved.get('ssid',config.get('AP_SSID','RehabGlove')),
                'password':saved.get('password',config.get('AP_PASSWORD','')),
                'autojoin':saved.get('autojoin',True)}

    @app.before_request
    def local_origin():
        origin=request.headers.get('Origin')
        if origin and origin!=request.host_url.rstrip('/'):
            return jsonify(error='Use the dashboard opened by this computer.'),403
        if service.ota_updating and request.method not in ('GET','HEAD','OPTIONS') and request.path not in ('/api/stop','/api/firmware/update'):
            return jsonify(error='Wait for the firmware upload to finish'),409
        if request.path=='/api/firmware/update':
            from firmware_update import MAX_IMAGE
            request.max_content_length=MAX_IMAGE+65536

    @app.errorhandler(413)
    def too_large(error): return jsonify(error='Upload is too large; the application .bin must be at most 2 MB'),413

    @app.after_request
    def local_headers(response):
        response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        return response

    @app.get('/')
    def dashboard(): return send_from_directory(folder,'index.html')

    @app.get('/assets/<path:name>')
    def assets(name): return send_from_directory(folder,name)

    @app.get('/api/connection')
    def connection():
        from serial.tools import list_ports
        current=settings()
        ports=[{'device':p.device,'label':f'{p.device} · {p.description}',
                'likely_esp32':p.vid in {0x10c4,0x1a86,0x0403,0x303a} or 'esp32' in p.description.lower()} for p in list_ports.comports()]
        return jsonify(mode=service.mode,address=current['address'],ssid=current['ssid'],autojoin=current['autojoin'],
                       has_key=bool(current['key']),has_password=bool(current['password']),ports=ports,
                       calibration_active=service.stream.calibration is not None)

    @app.post('/api/connection/connect')
    def connect():
        data=request.get_json()
        if not isinstance(data,dict): raise ValueError('Expected connection settings')
        mode=data.get('mode','Wi-Fi')
        if mode not in ('Wi-Fi','USB','Demo'): raise ValueError('Choose Wi-Fi, USB or Demo')
        if not connection_lock.acquire(blocking=False): return jsonify(error='Connection is already being updated'),409
        try:
            if service.stream.calibration: raise ValueError('Finish or cancel calibration before changing connection')
            current=settings()
            for field in ('address','ssid','key','password'):
                if data.get(field):
                    if not isinstance(data[field],str): raise ValueError('Invalid connection field')
                    current[field]=data[field].strip() if field in ('address','ssid') else data[field]
            if 'autojoin' in data:
                if not isinstance(data['autojoin'],bool): raise ValueError('Invalid Wi-Fi option')
                current['autojoin']=data['autojoin']
            if mode=='Wi-Fi':
                if not re.fullmatch(r'[A-Za-z0-9.-]+(?::[0-9]{1,5})?',current['address']) or len(current['key'])<16:
                    raise ValueError('Check the glove address and device key in Connection settings')
                if current['autojoin'] and current['address']=='192.168.4.1': join_wifi(current['ssid'],current['password'])
                (ROOT/'.connection.json').write_text(json.dumps(current,indent=2))
            port=data.get('port','')
            if mode=='USB':
                from serial.tools import list_ports
                available=list(list_ports.comports())
                candidates=[p for p in available if p.vid in {0x10c4,0x1a86,0x0403,0x303a} or 'esp32' in p.description.lower()]
                if not port and len(candidates)==1: port=candidates[0].device
                if port not in {p.device for p in available}: raise ValueError('Select the ESP32 USB port in Connection settings')
            service.connect(mode,current['address'],current['key'],port)
            return jsonify(status='connecting',mode=mode)
        finally: connection_lock.release()

    @app.post('/api/connection/disconnect')
    def disconnect():
        if not connection_lock.acquire(blocking=False): return jsonify(error='Connection is already being updated'),409
        try:
            service.disconnect()
            return jsonify(status='disconnected')
        finally: connection_lock.release()

    @app.post('/api/demo/pose')
    def demo_pose():
        if service.mode!='Demo': raise ValueError('Demo poses only apply to synthetic data')
        pose=request.get_json().get('pose')
        if pose not in ('move','straight','curl'): raise ValueError('Unknown pose')
        service.demo_pose=pose
        return jsonify(status='ready')

    @app.post('/api/server/shutdown')
    def shutdown():
        if not connection_lock.acquire(blocking=False): return jsonify(error='Wait for the connection or firmware update to finish'),409
        try:
            service.shutdown_requested.set()
            return jsonify(status='closing')
        finally: connection_lock.release()

    @app.get('/api/server/status')
    def server_status(): return jsonify(application='rehab-glove',mode=service.mode)

    def ota_connection():
        if service.shutdown_requested.is_set(): raise ValueError('The application is closing; reopen it before updating firmware')
        if service.mode!='Wi-Fi': raise ValueError('Connect to the physical glove over Wi-Fi to use OTA; USB and Demo cannot update firmware')
        if service.stream.calibration: raise ValueError('Finish or cancel calibration before updating firmware')
        return settings()

    @app.get('/api/firmware/status')
    def ota_status():
        from firmware_update import firmware_info
        current=ota_connection()
        return jsonify(firmware_info(current['address'],current['key']))

    @app.post('/api/firmware/update')
    def ota_update():
        from firmware_update import validate_image,firmware_info,device_request,send_image,MAX_IMAGE
        current=ota_connection()
        if not connection_lock.acquire(blocking=False): return jsonify(error='Connection or update is already in progress'),409
        paused=False
        service.ota_updating=True
        try:
            uploaded=request.files.get('firmware')
            if not uploaded or not uploaded.filename.lower().endswith('.bin'):
                raise ValueError('Choose an exported application .bin file')
            image=uploaded.read(MAX_IMAGE+1)
            metadata=validate_image(image)
            info=firmware_info(current['address'],current['key'])
            if metadata['size']>info['max_size']: raise ValueError('Firmware image is larger than the glove OTA partition')
            service.stream.command('STOP')
            data=device_request(current['address'],current['key'],'/api/data')
            if data.get('armed',True): raise ValueError('The glove has not confirmed assistance stopped; update cancelled')
            service.stop_event.set()
            paused=True
            if service.worker:
                service.worker.join(timeout=2)
                if service.worker.is_alive(): raise ValueError('Sensor polling could not be paused; update cancelled')
            send_image(current['address'],current['key'],image,metadata)
            return jsonify(status='accepted',message='Firmware accepted by the glove. It is rebooting; sensor readings will reconnect. Check firmware status after reconnection.',
                           previous_version=info.get('version'),previous_boot=data.get('boot'),md5=metadata['md5'],size=metadata['size'])
        finally:
            try:
                if paused: service.connect('Wi-Fi',current['address'],current['key'])
            finally:
                service.ota_updating=False
                connection_lock.release()
