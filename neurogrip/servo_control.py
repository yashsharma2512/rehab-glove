"""Explicit bench zero / calibrated follow commands; no automatic arming."""
import secrets
import time
import json
from pathlib import Path
from flask import jsonify, request
from engine import finite


def settings(rows):
    if not isinstance(rows, list) or len(rows) != 4:
        raise ValueError('Provide four servo settings')
    result = []
    for row in rows:
        rest, travel = finite(row['rest']), finite(row['travel'])
        if not 0 <= rest <= 180 or not 1 <= abs(travel) <= 180 or not 0 <= rest + travel <= 180:
            raise ValueError('Zero must be 0–180°, travel ±1–180°, and the end position 0–180°')
        result.append((round(rest), round(travel)))
    return result


def register_servos(service):
    app, stream = service.app, service.stream
    settings_path = Path(service.engine.path).with_name('.servo-settings.json')

    @app.route('/api/servos/settings', methods=['GET', 'POST'])
    def saved_settings():
        with stream.command_lock:
            if request.method == 'POST':
                rows = settings(request.get_json()['settings'])
                if stream.servo_session:
                    stream.command('STOP')
                result = [dict(rest=rest, travel=travel) for rest,travel in rows]
                temporary = settings_path.with_suffix('.tmp')
                temporary.write_text(json.dumps(result), encoding='utf-8')
                temporary.replace(settings_path)
            else:
                result = json.loads(settings_path.read_text(encoding='utf-8')) if settings_path.exists() else [dict(rest=0,travel=10) for _ in range(4)]
                settings(result)
        return jsonify(settings=result)

    def live():
        with stream.lock:
            sample = dict(stream.latest or {})
        if not sample or time.monotonic() - sample['t'] > .5:
            raise ValueError('Fresh glove data is required')
        if sample.get('servo_control_version') != 1:
            raise ValueError('Upload the new servo-control firmware first')
        if not sample.get('assist_allowed'):
            raise ValueError('Firmware assistance is disabled. Set ALLOW_ASSISTANCE=true only after bench setup, then upload firmware')
        if sample.get('fault') not in ('', 'sensor_rail'):
            raise ValueError('Close the physical stop loop on GPIO23 before testing')
        if stream.calibration or service.ota_updating:
            raise ValueError('Finish calibration or firmware updating first')
        return sample

    @app.post('/api/servos/start')
    def start():
        data = request.get_json()
        if data.get('bench_confirmed') is not True:
            raise ValueError('Remove the glove from the hand and confirm the mechanism can move freely')
        mode = data.get('mode')
        if mode not in ('zero', 'follow'):
            raise ValueError('Choose zero or follow')
        rows = settings(data['settings'])
        selected = data.get('selected')
        if not isinstance(selected, list) or not selected or any(type(i) is not int or i not in range(4) for i in selected):
            raise ValueError('Select at least one finger')
        endpoints = service.engine.profile(data['profile_id'])['curl'] if mode == 'follow' else None
        commands = []
        for i in set(selected):
            pair = endpoints[i] if endpoints and endpoints[i] else None
            if mode == 'follow' and (not pair or abs(pair[1] - pair[0]) < 1):
                raise ValueError('Calibrate every selected finger before following curl')
            a, b = pair[:2] if pair else (0, 1)
            rest, travel = rows[i]
            commands.append(f'SET {i} {rest} {travel} {float(a):.4f} {float(b):.4f}')
        with stream.command_lock:
            sample = live()
            firmware_limit = sample.get('servo_max_travel_deg', 30)
            if any(abs(rows[i][1]) > firmware_limit for i in set(selected)):
                raise ValueError(f'Connected firmware supports at most {firmware_limit} degrees of travel. Upload the updated 180-degree servo firmware first')
            stream.command('STOP')
            try:
                for command in commands:
                    stream.command(command)
                stream.command(f'RUN {1 if mode == "follow" else 0} {sum(1 << i for i in set(selected))}')
            except Exception:
                stream.command('STOP')
                raise
            token = secrets.token_urlsafe(24)
            stream.servo_session = {'token': token, 'boot': sample['boot'], 'last': time.monotonic()}
        return jsonify(token=token, status='Command sent; check armed state and commanded angles in live telemetry')

    @app.post('/api/servos/heartbeat')
    def heartbeat():
        with stream.command_lock:
            session = stream.servo_session
            if session and request.get_json().get('token') != session['token']:
                return jsonify(error='Servo session was replaced by another window. Start again explicitly.',
                               code='servo_session_replaced'), 409
            sample = live()
            if (not session or sample['boot'] != session['boot'] or
                    time.monotonic() - session['last'] > .6):
                stream.command('STOP')
                raise ValueError('Servo session expired. Start again explicitly')
            stream.command('HEARTBEAT')
            session['last'] = time.monotonic()
        return jsonify(ok=True)
