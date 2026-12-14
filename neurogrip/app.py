"""Flask sensor API, calibration and local website startup."""
import argparse
from collections import deque
import json
from pathlib import Path
import threading
import time
import urllib.request
import urllib.error
import sys

# Optional project-local dependencies installed during development.
local_deps = Path(__file__).with_name('.deps')
if local_deps.is_dir():
    sys.path.insert(0, str(local_deps))

from flask import Flask, jsonify, request
from engine import Engine, finite


class Stream:
    def __init__(self):
        self.lock = threading.Lock()
        self.samples = deque(maxlen=12000)
        self.latest = None
        self.error = 'Not connected'
        self.port = None
        self.boot = None
        self.previous_ms = None
        self.command_sender = None
        self.calibration = None
        self.zero_baseline = None
        self.zero_revision = 0
        self.command_lock = threading.RLock()
        self.servo_session = None

    def command(self, command):
        with self.command_lock:
            if command == 'STOP':
                self.servo_session = None
            if self.command_sender:
                self.command_sender(command)
            elif self.port:
                self.port.write((command + '\n').encode())
            else:
                raise ValueError('No device command connection')

    def accept(self, packet):
        raw = packet.get('raw')
        if not isinstance(raw, list) or len(raw) != 4 or any(not 0 <= finite(x) <= 4095 for x in raw):
            raise ValueError('Bad ADC frame')
        if packet.get('type') != 'sample':
            raise ValueError('Bad frame type')
        ms = finite(packet['ms'])
        boot = packet['boot']
        with self.lock:
            if boot == self.boot and ms == self.previous_ms:
                return  # Repeated HTTP frames must not masquerade as fresh data.
            if boot != self.boot or (self.previous_ms is not None and ms < self.previous_ms):
                self.samples.clear()
                self.zero_baseline = None
            self.boot, self.previous_ms = boot, ms
            sample = {'t': time.monotonic(), 'device_ms': ms, 'boot': boot, 'raw': raw,
                      'armed': bool(packet.get('armed')), 'fault': packet.get('fault', '')}
            for key in ('servo_control_version', 'assist_allowed', 'servo_mode', 'servo_command_deg', 'servo_mask'):
                sample[key] = packet.get(key)
            sample['servo_max_travel_deg'] = max(1, min(180, finite(packet.get('servo_max_travel_deg') or 30)))
            for key in ('sensor_low_mask', 'sensor_high_mask'):
                value = packet.get(key)
                sample[key] = value if type(value) is int and 0 <= value <= 15 else None
            self.samples.append(sample)
            self.latest = sample
            self.error = None
            if self.zero_baseline is None and not sample['armed'] and sample['fault'] in ('', 'physical_stop', 'sensor_rail'):
                self.zero_baseline = list(raw)
                self.zero_revision += 1

    def zero_now(self):
        with self.lock:
            sample = self.latest
            if not sample or time.monotonic() - sample['t'] > 1:
                raise ValueError('Connect the glove before zeroing sensors')
            if sample['armed']:
                raise ValueError('Stop assistance before setting a resting zero')
            self.zero_baseline = list(sample['raw'])
            self.zero_revision += 1
            return list(self.zero_baseline)

    def window(self, seconds, allow_sensor_fault=False):
        cutoff = time.monotonic() - seconds
        with self.lock:
            if not self.latest or time.monotonic() - self.latest['t'] > 1:
                raise ValueError('Sensor data is stale or unavailable')
            rows = [dict(s) for s in self.samples if s['t'] >= cutoff]
        allowed = ('','physical_stop','sensor_rail') if allow_sensor_fault else ('','physical_stop')
        if any(s['fault'] not in allowed for s in rows):
            raise ValueError('Sensor/stop fault in measurement window')
        if any(s['armed'] for s in rows):
            raise ValueError('Disarm assistance before recording voluntary movement')
        if any(b['t']-a['t'] > .5 for a,b in zip(rows, rows[1:])):
            raise ValueError('Serial gap in measurement window; record again')
        return rows


def serial_worker(stream, port, stop_event=None):
    import serial
    stop_event = stop_event or threading.Event()
    while not stop_event.is_set():
        try:
            with serial.Serial(port, 115200, timeout=.2, write_timeout=.2) as connection:
                stream.port = connection
                while not stop_event.is_set():
                    line = connection.readline(1024)
                    if not line:
                        continue
                    try:
                        stream.accept(json.loads(line))
                    except (ValueError, KeyError, TypeError):
                        continue
        except (serial.SerialException, OSError) as exc:
            with stream.lock:
                stream.error = str(exc)
                stream.samples.clear()
                stream.latest = None
            stream.port = None
            stop_event.wait(1)
        finally:
            stream.port = None


def wifi_worker(stream, address, token, stop_event=None):
    stop_event = stop_event or threading.Event()
    base = 'http://' + address.rstrip('/')
    def command(command):
        req = urllib.request.Request(base + '/api/command', data=command.encode(),
            headers={'X-Glove-Key': token, 'Content-Type': 'text/plain'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=.5) as response:
                response.read()
        except urllib.error.HTTPError as exc:
            raise ValueError(f'Device rejected {command} (HTTP {exc.code}); check key, stop input and firmware assistance settings') from exc
    stream.command_sender = command
    while not stop_event.is_set():
        started = time.monotonic()
        try:
            req = urllib.request.Request(base + '/api/data', headers={'X-Glove-Key': token})
            with urllib.request.urlopen(req, timeout=.4) as response:
                stream.accept(json.load(response))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            with stream.lock:
                stream.error = str(exc)
                stream.samples.clear()
                stream.latest = None
        stop_event.wait(max(0, .05 - (time.monotonic() - started)))


def create_app(db_path=None, stream=None):
    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 16384
    engine = Engine(db_path or Path(__file__).with_name('glove.sqlite3'))
    stream = stream or Stream()
    app.extensions.update(glove_engine=engine, glove_stream=stream)

    @app.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(TypeError)
    @app.errorhandler(KeyError)
    def missing(exc):
        return jsonify(error='Missing or invalid request field'), 400

    @app.errorhandler(OSError)
    def unavailable(exc):
        return jsonify(error='Device communication failed; use physical cutoff if assistance is active'), 503

    def payload():
        data = request.get_json()
        if not isinstance(data, dict):
            raise ValueError('Expected JSON object')
        return data

    def window(data, allow_sensor_fault=False):
        if stream.calibration:
            raise ValueError('Finish or cancel calibration before recording or evaluating movement')
        seconds = finite(data.get('seconds', 10))
        if not 5.5 <= seconds <= 120:
            raise ValueError('seconds must be between 5.5 and 120')
        return stream.window(seconds, allow_sensor_fault=allow_sensor_fault)

    @app.get('/api/live')
    def live():
        with stream.lock:
            sample = dict(stream.latest) if stream.latest else None
            error = stream.error
            baseline = list(stream.zero_baseline) if stream.zero_baseline is not None else None
            zero_revision = stream.zero_revision
            open_pose = dict((stream.calibration or {}).get('open', {}))
        fresh = sample is not None and time.monotonic() - sample['t'] <= 1
        pid = request.args.get('profile_id', type=int)
        angles = engine.angles(pid, sample['raw']) if pid and fresh else None
        curl = engine.curl_percent(pid, sample['raw']) if pid and fresh else None
        relative_angles, relative_curl = engine.relative_values(pid, sample['raw'], baseline) if pid and fresh and baseline is not None else (None, None)
        zeroed = [round(value - base, 2) for value, base in zip(sample['raw'], baseline)] if fresh and baseline is not None else None
        return jsonify(connected=fresh, error=error, sample=sample, angles_deg=angles,
                       curl_percent=curl,
                       zeroed_raw=zeroed, startup_baseline_raw=baseline,
                       relative_angles_deg=relative_angles, relative_curl_percent=relative_curl,
                       zero_revision=zero_revision,
                       sensor_health=[{'finger':name, 'raw':sample['raw'][i], 'near_rail':sample['raw'][i]<20 or sample['raw'][i]>4075}
                                      for i,name in enumerate(('index','middle','ring','pinky'))] if fresh else None,
                       calibration_readings=[{'finger':name, 'raw':sample['raw'][i],
                                              'open_raw':open_pose[i][0] if i in open_pose else None,
                                              'change_adc':round(sample['raw'][i]-open_pose[i][0],2) if i in open_pose else None}
                                             for i,name in enumerate(('index','middle','ring','pinky'))] if fresh else None,
                       zero_note='Change from the initial connected pose; raw readings and saved calibration are unchanged',
                       angle_note='Estimated whole-sensor bend; not separate MCP/PIP/DIP joint angles')

    @app.post('/api/zero')
    def zero():
        baseline = stream.zero_now()
        return jsonify(status='zeroed', startup_baseline_raw=baseline, zeroed_raw=[0]*4, zero_revision=stream.zero_revision)

    @app.route('/api/profiles', methods=['GET', 'POST'])
    def profiles():
        if request.method == 'GET':
            return jsonify(engine.profiles())
        return jsonify(id=engine.create(payload()['name'])), 201

    @app.route('/api/profiles/<int:pid>', methods=['GET', 'PATCH'])
    def profile(pid):
        if request.method == 'PATCH':
            data = payload()
            engine.configure(pid, data.get('calibration'), data.get('limits'))
        return jsonify(engine.profile(pid))

    def assess_sensor_window(samples):
        # The user confirmed middle and pinky sensors can rest below 20 ADC counts.
        # Per-finger unfiltered masks are required to distinguish it from faults elsewhere.
        fingers = ('index', 'middle', 'ring', 'pinky')
        suspect = set()
        ambiguous = False
        accepted_low = set()
        for sample in samples:
            low, high = sample.get('sensor_low_mask'), sample.get('sensor_high_mask')
            for i in (1, 3):
                if sample['raw'][i] < 20 or (low is not None and low & (1 << i)):
                    accepted_low.add(fingers[i])
            for i, name in enumerate(fingers):
                if sample['raw'][i] > 4075 or (i not in (1, 3) and sample['raw'][i] < 20):
                    suspect.add(name)
            if low is not None and high is not None:
                for i, name in enumerate(fingers):
                    if high & (1 << i) or (i not in (1, 3) and low & (1 << i)):
                        suspect.add(name)
                if sample['fault'] == 'sensor_rail' and not (low or high):
                    ambiguous = True
            elif sample['fault'] == 'sensor_rail':
                ambiguous = True
        details = sorted(suspect) + (['unidentified sensor (older or incomplete firmware telemetry)'] if ambiguous else [])
        warning = ('ADC limit warning: ' + ', '.join(details) +
                   '. Check wiring and calibration; this recording is excluded from pattern matching.') if details else None
        if accepted_low:
            label = ' and '.join(name.title() for name in ('middle', 'pinky') if name in accepted_low)
            note = (f'{label} finger low relaxed baseline accepted for this recording. '
                    'An ADC reading of zero can also indicate clipping or disconnection; verify the wiring.')
        else:
            note = None
        return warning, note

    @app.route('/api/profiles/<int:pid>/range-practices', methods=['GET', 'POST'])
    def range_practices(pid):
        if request.method == 'GET':
            return jsonify(practices=engine.range_practices(pid))
        data = payload()
        return jsonify(id=engine.save_range_practice(pid, data['minimums'], data['maximums'],
                       data['source'], data['sample_count'], data['calibration'], data.get('exercise_mode', 'passive'))), 201

    @app.post('/api/profiles/<int:pid>/sessions')
    def record(pid):
        samples = window(payload(), allow_sensor_fault=True)
        warning, note = assess_sensor_window(samples)
        return jsonify(session_id=engine.save_session(pid, samples, quality_warning=warning), warning=warning, note=note), 201

    @app.post('/api/identify')
    def identify():
        samples = window(payload(), allow_sensor_fault=True)
        warning, note = assess_sensor_window(samples)
        if warning:
            raise ValueError(warning.replace('this recording is excluded from pattern matching',
                                             'movement pattern matching is unavailable'))
        result = engine.identify(samples)
        result['note'] = note
        return jsonify(result)

    @app.get('/api/model')
    def model():
        counts = {}
        for row in engine.sessions():
            if row['quality_warning']:
                continue
            counts[row['profile_id']] = counts.get(row['profile_id'], 0) + 1
        return jsonify(method='Nearest centroid fitted from saved session features at prediction time',
                       sessions_per_profile=counts, eligible_profiles=[pid for pid,n in counts.items() if n>=3],
                       validated=False, note='No real-user accuracy evaluation yet. Manual identity confirmation required.')

    @app.post('/api/profiles/<int:pid>/suggestions')
    def suggestions(pid):
        return jsonify(engine.suggestions(pid, window(payload())))

    @app.get('/api/profiles/<int:pid>/export')
    def export(pid):
        return jsonify(profile=engine.profile(pid), sessions=[dict(r, samples=json.loads(r['samples']),
                       features=json.loads(r['features'])) for r in engine.sessions() if r['profile_id'] == pid])

    @app.post('/api/stop')
    def stop():
        stream.command('STOP')
        return jsonify(status='Stop command sent; verify armed=false in live telemetry')

    @app.post('/api/assist')
    def assist():
        command = payload()['command']
        if command not in ('ARM', 'HEARTBEAT', 'STOP'):
            raise ValueError('command must be ARM, HEARTBEAT or STOP')
        if stream.calibration and command != 'STOP':
            raise ValueError('Finish or cancel calibration first')
        stream.command(command)
        return jsonify(status='Command sent; verify device state in /api/live')

    @app.post('/api/profiles/<int:pid>/calibration/start')
    def calibration_start(pid):
        engine.profile(pid)
        stream.command('STOP')
        stream.calibration = {'profile_id': pid, 'open': {}, 'bent': {}}
        with stream.lock:
            stream.samples.clear()
        return jsonify(mode='calibration', message='Assistance stopped. Hold each measured pose steady for at least 1 second before capture.')

    def pose_measurement():
        rows = stream.window(1.2, allow_sensor_fault=True)
        if len(rows) < 10 or rows[-1]['t'] - rows[0]['t'] < .8:
            raise ValueError('Hold pose for at least one second of fresh readings')
        import statistics
        values = [[s['raw'][i] for s in rows] for i in range(4)]
        if any(max(v) - min(v) > 100 for v in values):
            raise ValueError('Pose unstable; hold still and capture again')
        median = [statistics.median(v) for v in values]
        noise = [1.4826*statistics.median(abs(value-m) for value in v) for v,m in zip(values,median)]
        return [round(m) for m in median], noise

    @app.get('/api/calibration/status')
    def calibration_status():
        state = stream.calibration
        if not state:
            return jsonify(mode='idle')
        step = 'straight' if len(state['open']) < 4 else 'curl' if len(state['bent']) < 4 else 'finish'
        return jsonify(mode='calibration', profile_id=state['profile_id'], step=step,
                       prompt={'straight': 'Keep your hand straight, or at your comfortable starting position. Hold still.',
                               'curl': 'Curl only to a comfortable position. Hold still. Provide measured curl angles if available.',
                               'finish': 'Save calibration.'}[step])

    @app.post('/api/calibration/baseline')
    def baseline():
        state = stream.calibration
        if not state:
            raise ValueError('Start calibration first')
        raw, noise = pose_measurement()
        state['open'] = {i: [raw[i], 0, noise[i]] for i in range(4)}
        state['bent'] = {}  # A changed baseline invalidates previous curl captures.
        with stream.lock:
            stream.zero_baseline = list(raw)
            stream.zero_revision += 1
        return jsonify(status='baseline_captured', baseline_raw=raw,
                       next='Curl comfortably and hold still; capture curl next. Baseline is relative 0 degrees.')

    @app.post('/api/calibration/curl')
    def curl_capture():
        state = stream.calibration
        if not state or len(state['open']) != 4:
            raise ValueError('Capture straight-hand baseline first')
        degrees = payload().get('angles_deg', [None]*4)
        if not isinstance(degrees, list) or len(degrees) != 4:
            raise ValueError('angles_deg must contain four measured angles or nulls')
        for value in degrees:
            if value is not None and not 0 < finite(value) <= 180:
                raise ValueError('Measured curl angles must be >0 and <=180')
        raw, noise = pose_measurement()
        state['bent'] = {i: [raw[i], degrees[i], noise[i]] for i in range(4)}
        return jsonify(status='curl_captured', curl_raw=raw,
                       units='Percent curl for unmeasured fingers; degrees only for measured fingers')

    @app.post('/api/calibration/capture')
    def calibration_capture():
        state = stream.calibration
        if state is None:
            raise ValueError('Start calibration first')
        data = payload()
        finger, pose = data['finger'], data['pose']
        if type(finger) is not int or finger not in range(4) or pose not in ('open', 'bent'):
            raise ValueError('finger must be integer 0–3; pose must be open or bent')
        degrees = 0 if pose=='open' else data.get('angle_deg')
        if degrees is not None:
            degrees = finite(degrees)
            if not 0 <= degrees <= 180 or (pose=='bent' and degrees==0):
                raise ValueError('Measured curl angle must be greater than 0 and at most 180 degrees')
        rows = stream.window(1.2, allow_sensor_fault=True)
        if len(rows) < 10 or rows[-1]['t'] - rows[0]['t'] < .8:
            raise ValueError('Wait for at least one second of fresh readings')
        values = [s['raw'][finger] for s in rows]
        if max(values) - min(values) > 100:
            raise ValueError('Pose unstable; hold still and capture again')
        import statistics
        median = statistics.median(values)
        noise = 1.4826*statistics.median(abs(value-median) for value in values)
        state[pose][finger] = [round(median), degrees, noise]
        if pose=='open':
            state['bent'].pop(finger,None)
            with stream.lock:
                if stream.zero_baseline is None: stream.zero_baseline=list(stream.latest['raw'])
                stream.zero_baseline[finger]=round(median)
                stream.zero_revision+=1
        return jsonify(finger=finger, pose=pose, capture=state[pose][finger])

    @app.post('/api/calibration/save-finger')
    def save_finger():
        state=stream.calibration
        finger=payload().get('finger')
        if state is None or type(finger) is not int or finger not in range(4):
            raise ValueError('Start calibration and choose a finger from 0 to 3')
        if finger not in state['open'] or finger not in state['bent']:
            raise ValueError('Capture straight and curl for this finger first')
        quality=engine.save_calibration(state['profile_id'],{finger:state['open'][finger]},{finger:state['bent'][finger]})
        return jsonify(status='saved',finger=finger,quality=quality,profile=engine.profile(state['profile_id']))

    @app.post('/api/calibration/finish')
    def calibration_finish():
        state = stream.calibration
        if state is None or len(state['open']) != 4 or len(state['bent']) != 4:
            raise ValueError('Capture open and bent poses for all four fingers')
        quality = engine.save_calibration(state['profile_id'], state['open'], state['bent'])
        profile = engine.profile(state['profile_id'])
        stream.calibration = None
        return jsonify(status='saved', calibration=profile['calibration'], curl=profile['curl'], quality=quality)

    @app.post('/api/calibration/cancel')
    def calibration_cancel():
        stream.calibration = None
        return jsonify(status='cancelled', assistance='remains stopped')

    return app


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', help='ESP32 serial port, e.g. COM5')
    parser.add_argument('--simulate', action='store_true', help='Synthetic data only; no hardware')
    parser.add_argument('--esp32', help='Wi-Fi IP, e.g. 192.168.4.1 or router-assigned IP')
    args = parser.parse_args()
    if sum(map(bool, (args.port, args.simulate, args.esp32))) != 1:
        parser.error('Choose exactly one: --port COM5, --esp32 IP or --simulate')
    token = None
    if args.esp32:
        import os
        token = os.environ.get('GLOVE_DEVICE_KEY')
        if not token or len(token) < 16:
            parser.error('Set GLOVE_DEVICE_KEY to the same >=16-character key as firmware config.h')
    from desktop_service import DesktopService
    service = DesktopService(port=5000)
    try:
        service.connect('Demo' if args.simulate else 'Wi-Fi' if args.esp32 else 'USB',
                        address=args.esp32 or '', key=token or '', port=args.port or '')
        print('Rehab Glove website: ' + service.url, flush=True)
        while not service.shutdown_requested.wait(.5): pass
    except KeyboardInterrupt:
        pass
    finally:
        service.close()
