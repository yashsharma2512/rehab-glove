from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / '.deps')]
from app import Stream, create_app
from servo_control import register_servos


class ServoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.stream = Stream()
        self.commands = []
        self.stream.command_sender = self.commands.append
        self.app = create_app(Path(self.temp.name)/'test.sqlite3', self.stream)
        self.engine = self.app.extensions['glove_engine']
        register_servos(SimpleNamespace(app=self.app, stream=self.stream, engine=self.engine, ota_updating=False))
        self.client = self.app.test_client()
        self.pid = self.engine.create('Bench test')
        self.engine.save_calibration(self.pid, {2:[3,None,0]}, {2:[7,None,0]})
        self.frame()

    def tearDown(self):
        self.temp.cleanup()

    def frame(self, **changes):
        packet = dict(type='sample', boot=1, ms=50, raw=[101,154,3,0], armed=False,
                      fault='sensor_rail', servo_control_version=1, servo_max_travel_deg=180, assist_allowed=True)
        packet.update(changes)
        self.stream.accept(packet)

    def start(self, **changes):
        data = dict(mode='follow', profile_id=self.pid, selected=[2], bench_confirmed=True,
                    settings=[dict(rest=0, travel=10) for _ in range(4)])
        data.update(changes)
        return self.client.post('/api/servos/start', json=data)

    def test_partial_small_calibration_ignores_unselected_low_sensors(self):
        response = self.start()
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(self.commands, ['STOP','SET 2 0 10 3.0000 7.0000','RUN 1 4'])
        response = self.client.post('/api/servos/heartbeat', json={'token':response.json['token']})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.commands[-1], 'HEARTBEAT')

    def test_uncalibrated_selected_finger_rejected_before_commands(self):
        self.assertEqual(self.start(selected=[0]).status_code, 400)
        self.assertEqual(self.commands, [])

    def test_zero_does_not_need_sensor_calibration_and_supports_reverse_travel(self):
        rows = [dict(rest=20, travel=-10) for _ in range(4)]
        response = self.start(mode='zero', selected=[0], settings=rows)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.commands, ['STOP','SET 0 20 -10 0.0000 1.0000','RUN 0 1'])

    def test_no_auto_arm_without_confirmation_or_firmware_capability(self):
        self.assertEqual(self.start(bench_confirmed=False).status_code, 400)
        for changes in ({'servo_control_version':None}, {'assist_allowed':False}, {'fault':'physical_stop'}):
            self.frame(ms=self.stream.previous_ms+50, **changes)
            self.assertEqual(self.start().status_code, 400)
        self.assertEqual(self.commands, [])

    def test_bounded_travel_and_stale_data(self):
        self.assertEqual(self.start(settings=[dict(rest=0, travel=181)]*4).status_code, 400)
        self.assertEqual(self.start(settings=[dict(rest=0, travel=-10)]*4).status_code, 400)
        self.stream.latest['t'] = time.monotonic()-1
        self.assertEqual(self.start().status_code, 400)
        self.assertEqual(self.commands, [])

    def test_stale_window_heartbeat_does_not_stop_newer_session(self):
        old_token = self.start().json['token']
        new_token = self.start().json['token']
        before = list(self.commands)
        response = self.client.post('/api/servos/heartbeat', json={'token':old_token})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json['code'], 'servo_session_replaced')
        self.assertEqual(self.commands, before)
        self.assertEqual(self.stream.servo_session['token'], new_token)
        self.assertEqual(self.client.post('/api/servos/heartbeat', json={'token':new_token}).status_code, 200)

    def test_stop_invalidates_browser_lease(self):
        token = self.start().json['token']
        self.client.post('/api/stop')
        self.assertEqual(self.client.post('/api/servos/heartbeat', json={'token':token}).status_code, 400)
        self.assertNotIn('HEARTBEAT', self.commands)

    def test_settings_persist_without_arming_or_connection(self):
        self.stream.command_sender = None
        rows = [dict(rest=12, travel=-5)]*4
        response = self.client.post('/api/servos/settings', json={'settings':rows})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/api/servos/settings').json['settings'], rows)
        self.assertEqual(self.commands, [])

    def test_late_heartbeat_and_reboot_cannot_resume(self):
        token = self.start().json['token']
        self.stream.servo_session['last'] -= 1
        self.assertEqual(self.client.post('/api/servos/heartbeat', json={'token':token}).status_code, 400)
        token = self.start().json['token']
        self.frame(boot=2)
        self.assertEqual(self.client.post('/api/servos/heartbeat', json={'token':token}).status_code, 400)
        self.assertNotIn('HEARTBEAT', self.commands)

    def test_full_forward_and_reverse_travel_commands(self):
        for rest, travel in ((0, 180), (180, -180)):
            with self.subTest(rest=rest, travel=travel):
                self.commands.clear()
                response = self.start(settings=[dict(rest=rest, travel=travel)]*4)
                self.assertEqual(response.status_code, 200, response.json)
                self.assertEqual(self.commands, ['STOP', f'SET 2 {rest} {travel} 3.0000 7.0000', 'RUN 1 4'])

    def test_travel_endpoint_must_remain_inside_shaft_range(self):
        for rest, travel in ((1, 180), (179, -180), (0, 270), (180, -181)):
            with self.subTest(rest=rest, travel=travel):
                self.assertEqual(self.start(settings=[dict(rest=rest, travel=travel)]*4).status_code, 400)
        self.assertEqual(self.commands, [])

    def test_older_firmware_cannot_receive_expanded_travel_commands(self):
        for capability in (None, 30):
            self.frame(ms=self.stream.previous_ms+50, servo_max_travel_deg=capability or 30)
            if capability is None:
                with self.stream.lock:
                    self.stream.latest.pop('servo_max_travel_deg', None)
            result = self.start(settings=[dict(rest=0, travel=180)]*4)
            self.assertEqual(result.status_code, 400)
            self.assertIn('Upload the updated', result.json['error'])
            self.assertEqual(self.commands, [])

    def test_expanded_settings_save_without_movement(self):
        rows = [dict(rest=0, travel=180), dict(rest=180, travel=-180), dict(rest=90, travel=90), dict(rest=90, travel=-90)]
        result = self.client.post('/api/servos/settings', json={'settings':rows})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.client.get('/api/servos/settings').json['settings'], rows)
        self.assertEqual(self.commands, [])
