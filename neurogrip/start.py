"""One-window startup, connection, calibration and data collection."""
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
SETTINGS = ROOT / '.connection.json'


def bootstrap():
    """Install into an isolated environment only when imports are unavailable."""
    try:
        import flask
        import serial
        return
    except ImportError:
        pass
    python = ROOT / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if python.exists():
        check = subprocess.run([str(python), '-c', 'import flask, serial'], capture_output=True)
        if check.returncode == 0:
            raise SystemExit(subprocess.call([str(python), str(Path(__file__).resolve()), '--ready']))
    if not python.exists():
        print('First run: creating a local Python environment...', flush=True)
        subprocess.run([sys.executable, '-m', 'venv', str(ROOT / '.venv')], check=True)
    print('First run: checking dependencies (internet required for downloads)...', flush=True)
    subprocess.run([str(python), '-m', 'pip', 'install', '-r', str(ROOT / 'requirements.txt')], check=True)
    raise SystemExit(subprocess.call([str(python), str(Path(__file__).resolve()), '--ready']))


def load_settings():
    try:
        data = json.loads(SETTINGS.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def firmware_key():
    for filename in ('config.h', 'config.example.h'):
        path = ROOT / 'firmware' / 'RehabGlove' / filename
        if path.exists():
            match = re.search(r'const\s+char\s*\*\s*DEVICE_KEY\s*=\s*"([^"\r\n]+)"', path.read_text())
            if match and len(match[1]) >= 16 and not match[1].startswith('change-'):
                return match[1]
    return None


def wifi_settings(settings, reset=False):
    address = settings.get('address', '192.168.4.1')
    if reset or 'address' not in settings:
        address = input(f'Glove IP [Enter for {address}]: ').strip() or address
    # Accept a host/IP with optional port, never credentials, paths or URL schemes.
    if not isinstance(address, str) or not re.fullmatch(r'[A-Za-z0-9.-]+(?::[0-9]{1,5})?', address):
        raise ValueError('Enter an IP address or hostname, such as 192.168.4.1')
    key = os.environ.get('GLOVE_DEVICE_KEY') or firmware_key() or settings.get('key')
    if reset or not isinstance(key, str) or len(key) < 16:
        key = getpass.getpass('Device key from your ESP32 config (input hidden): ')
    if len(key) < 16:
        raise ValueError('Device key must have at least 16 characters')
    settings.update(address=address, key=key)
    SETTINGS.write_text(json.dumps(settings, indent=2))
    print('Wi-Fi settings saved locally in .connection.json (excluded from Git).')
    return address, key


def choose_serial(ports):
    candidates = [p for p in ports if p.vid in {0x10c4, 0x1a86, 0x0403, 0x303a} or 'esp32' in p.description.lower()]
    if len(candidates) == 1:
        print(f'Using {candidates[0].device}: {candidates[0].description}')
        return candidates[0].device
    listed = candidates or list(ports)
    if not listed:
        raise ValueError('No USB ports found. Plug in the ESP32 using a data cable.')
    for i, port in enumerate(listed, 1):
        print(f'{i}. {port.device}: {port.description}')
    choice = input('Select the ESP32 port number: ').strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(listed):
        raise ValueError('Invalid port selection')
    return listed[int(choice)-1].device


def api(path, data=None):
    request = urllib.request.Request('http://127.0.0.1:5000/api/' + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=4) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise ValueError(json.load(exc).get('error', 'Request failed')) from exc


def select_profile():
    profiles = api('profiles')
    if profiles:
        print('\nSaved users:')
        for row in profiles:
            print(f"  {row['id']}. {row['name']}")
        choice = input('User number [Enter to create a user]: ').strip()
        if choice:
            if not choice.isdigit() or int(choice) not in {row['id'] for row in profiles}:
                raise ValueError('Choose a user number from the list')
            return int(choice)
    return api('profiles', {'name': input('User name: ').strip()})['id']


def connected(stream):
    with stream.lock:
        return bool(stream.latest and time.monotonic() - stream.latest['t'] <= 1)


def demo_worker(stream):
    import math
    begin = time.monotonic()
    stream.command_sender = lambda command: None
    while True:
        elapsed = time.monotonic() - begin
        stream.accept({'type':'sample', 'boot':'demo', 'ms':int(elapsed*1000),
            'raw':[round(1400+350*(1+math.sin(elapsed+i*.3))) for i in range(4)], 'armed':False, 'fault':''})
        time.sleep(.05)


def menu():
    from calibrate import run_calibration
    profile = select_profile()
    while True:
        print(f'\nUser {profile} | 1 Calibrate | 2 Readings | 3 Record movement | 4 Identify | 5 Practice candidates | 6 Change user | 0 Quit')
        action = input('Choose: ').strip()
        try:
            if action == '0':
                return
            if action == '1':
                run_calibration(profile)
            elif action == '2':
                for _ in range(20):
                    live = api(f'live?profile_id={profile}')
                    print('Connected:', live['connected'], '| Raw:', (live['sample'] or {}).get('raw'),
                          '| Curl %:', live['curl_percent'], '| Degrees:', live['angles_deg'])
                    time.sleep(.25)
            elif action in ('3', '4', '5'):
                api('stop', {})
                print('Move your fingers comfortably for 10 seconds. Assistance is stopped.')
                for remaining in range(10, 0, -1):
                    print(remaining, end=' ', flush=True)
                    time.sleep(1)
                path = {'3':f'profiles/{profile}/sessions', '4':'identify', '5':f'profiles/{profile}/suggestions'}[action]
                print('\n' + json.dumps(api(path, {'seconds':10}), indent=2))
            elif action == '6':
                profile = select_profile()
            else:
                print('Choose a listed number.')
        except (ValueError, OSError) as exc:
            print('Could not complete:', exc)


def main():
    # Also support the project-local packages already installed in this checkout.
    if (ROOT / '.deps').is_dir():
        sys.path.insert(0, str(ROOT / '.deps'))
    if '--ready' not in sys.argv:
        bootstrap()
    from app import Stream, create_app, serial_worker, wifi_worker
    from werkzeug.serving import make_server
    print('\nREHAB GLOVE\n1 Wi-Fi (default) | 2 USB | 3 Demo | 4 Change saved Wi-Fi settings')
    choice = input('Connection [Enter for Wi-Fi]: ').strip() or '1'
    stream = Stream()
    if choice in ('1','4'):
        print('Connect this computer to RehabGlove Wi-Fi, or the same router as your glove.')
        address, key = wifi_settings(load_settings(), reset=choice=='4')
        worker = lambda: wifi_worker(stream, address, key)
    elif choice == '2':
        from serial.tools import list_ports
        port = choose_serial(list(list_ports.comports()))
        print('Close Arduino Serial Monitor if the port is busy.')
        worker = lambda: serial_worker(stream, port)
    elif choice == '3':
        print('DEMO: synthetic data; no physical glove connected.')
        worker = lambda: demo_worker(stream)
    else:
        raise ValueError('Choose 1, 2, 3 or 4')
    app = create_app(stream=stream)
    try:
        server = make_server('127.0.0.1',5000,app,threaded=True)
    except (OSError, SystemExit):
        raise ValueError('Cannot open local port 5000. Close the previous Flask/glove window, then try again.')
    threading.Thread(target=worker,daemon=True).start()
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        print('Waiting for sensor data...', flush=True)
        while True:
            deadline = time.monotonic()+8
            while time.monotonic()<deadline and not connected(stream):
                time.sleep(.1)
            if connected(stream):
                break
            print('No fresh data. Check Wi-Fi/power, device key or USB connection. Close this window to change settings.')
            if input('Enter to retry, or Q to quit: ').strip().lower() == 'q':
                return
        print('Connected. Flask is running locally; use the menu below.')
        menu()
    finally:
        try:
            stream.command('STOP')
        except (OSError, ValueError):
            pass
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nClosed.')
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print('Startup failed:', exc)
        raise SystemExit(1)
