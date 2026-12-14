import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / '.deps')]
from app import Stream, create_app
from engine import Engine, angle


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.stream = Stream()
        self.commands = []
        self.stream.command_sender = self.commands.append
        self.app = create_app(Path(self.temp.name)/'test.sqlite3', self.stream)
        self.client = self.app.test_client()
        self.engine = self.app.extensions['glove_engine']
        self.pid = self.engine.create('Test user')
        self.tick = 0

    def tearDown(self):
        self.temp.cleanup()

    def fill(self, raw=1000, armed=False, fault='', duration=1.1):
        self.stream.samples.clear()
        end = time.monotonic()
        for n in range(int(duration*20)+1):
            self.tick += 50
            with patch('app.time.monotonic', return_value=end-duration+n*.05):
                self.stream.accept({'type':'sample', 'boot':1, 'ms':self.tick,
                                    'raw':[raw]*4, 'armed':armed, 'fault':fault})

    def start(self):
        response = self.client.post(f'/api/profiles/{self.pid}/calibration/start')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.commands[-1], 'STOP')

    def calibrate(self, measured=None):
        self.start()
        self.fill(2000)
        self.assertEqual(self.client.post('/api/calibration/baseline').status_code, 200)
        self.fill(1000)  # Reversed divider direction is supported.
        self.assertEqual(self.client.post('/api/calibration/curl', json={} if measured is None else {'angles_deg':measured}).status_code, 200)
        response = self.client.post('/api/calibration/finish')
        self.assertEqual(response.status_code, 200)

    def test_angle_directions_clamping(self):
        self.assertEqual(angle(1500, [1000,2000,0,80]),40)
        self.assertEqual(angle(1500, [2000,1000,0,80]),40)
        self.assertEqual(angle(3000, [1000,2000,0,80]),80)
        with self.assertRaises(ValueError): angle(1000,[1000,1000,0,80])

    def test_first_valid_sample_zeroes_each_sensor_independently(self):
        raw=[1200,1700,2300,2900]
        self.stream.accept({'type':'sample','boot':1,'ms':50,'raw':raw})
        live=self.client.get('/api/live').json
        self.assertEqual(live['zeroed_raw'],[0]*4)
        self.assertEqual(live['sample']['raw'],raw)
        self.stream.accept({'type':'sample','boot':1,'ms':100,'raw':[1300,1650,2500,2800]})
        self.assertEqual(self.client.get('/api/live').json['zeroed_raw'],[100,-50,200,-100])

    def test_startup_angles_zero_without_changing_saved_calibration(self):
        self.engine.configure(self.pid,[[1000,2000,0,80]]*4)
        self.stream.accept({'type':'sample','boot':1,'ms':50,'raw':[1800]*4})
        live=self.client.get(f'/api/live?profile_id={self.pid}').json
        self.assertEqual(live['angles_deg'],[64]*4)
        self.assertEqual(live['relative_angles_deg'],[0]*4)
        self.stream.accept({'type':'sample','boot':1,'ms':100,'raw':[1500]*4})
        self.assertEqual(self.client.get(f'/api/live?profile_id={self.pid}').json['relative_angles_deg'],[-24]*4)
        self.assertEqual(self.engine.profile(self.pid)['calibration'],[[1000,2000,0,80]]*4)

    def test_zero_baseline_resets_after_device_reboot(self):
        self.stream.accept({'type':'sample','boot':1,'ms':50,'raw':[1000]*4})
        self.stream.accept({'type':'sample','boot':2,'ms':1,'raw':[2500]*4})
        self.assertEqual(self.client.get('/api/live').json['zeroed_raw'],[0]*4)
        self.assertEqual(self.stream.zero_baseline,[2500]*4)

    def test_manual_zero_preserves_raw_samples_and_rejects_stale_data(self):
        self.fill(1000)
        self.stream.accept({'type':'sample','boot':1,'ms':self.tick+50,'raw':[1300]*4})
        self.assertEqual(self.client.post('/api/zero',json={}).status_code,200)
        self.assertEqual(self.client.get('/api/live').json['zeroed_raw'],[0]*4)
        self.assertEqual(self.stream.samples[-1]['raw'],[1300]*4)
        with patch('app.time.monotonic',return_value=time.monotonic()+2):
            self.assertEqual(self.client.post('/api/zero',json={}).status_code,400)

    def test_active_assistance_cannot_become_zero_baseline(self):
        self.fill(1000,armed=True)
        self.assertIsNone(self.stream.zero_baseline)
        self.assertEqual(self.client.post('/api/zero',json={}).status_code,400)
        self.fill(1000,fault='sensor_rail')
        self.assertEqual(self.client.post('/api/zero',json={}).status_code,200)

    def test_display_zero_during_calibration_preserves_captures(self):
        self.start();self.fill()
        self.client.post('/api/calibration/baseline')
        captured=dict(self.stream.calibration['open'])
        self.assertEqual(self.client.post('/api/zero',json={}).status_code,200)
        self.assertEqual(self.stream.calibration['open'],captured)

    def test_baseline_percent_without_invented_degrees(self):
        self.calibrate()
        self.fill(1500)
        live=self.client.get(f'/api/live?profile_id={self.pid}').json
        self.assertEqual(live['angles_deg'],[None]*4)
        self.assertEqual(live['curl_percent'],[50]*4)

    def test_measured_curl_degrees(self):
        self.calibrate([80,90,70,60])
        self.fill(1500)
        self.assertEqual(self.client.get(f'/api/live?profile_id={self.pid}').json['angles_deg'],[40,45,35,30])

    def test_weak_calibration_rejected(self):
        self.start(); self.fill()
        self.client.post('/api/calibration/baseline')
        self.fill(1000)
        self.client.post('/api/calibration/curl',json={})
        self.assertEqual(self.client.post('/api/calibration/finish').status_code,400)
        self.assertIsNone(self.engine.profile(self.pid)['curl'])

    def test_small_but_quiet_curl_is_accepted(self):
        self.start();self.fill(154)
        self.client.post('/api/calibration/baseline')
        self.fill(134)
        self.client.post('/api/calibration/curl',json={})
        result=self.client.post('/api/calibration/finish')
        self.assertEqual(result.status_code,200)
        self.fill(144)
        live=self.client.get(f'/api/live?profile_id={self.pid}').json
        self.assertEqual(live['curl_percent'],[50]*4)
        self.assertEqual(live['relative_curl_percent'],[50]*4)

    def test_flat_sensor_does_not_block_other_fingers(self):
        self.engine.save_calibration(self.pid,
            {0:[101,0,0],1:[154,0,0],2:[0,0,0],3:[25,0,0]},
            {0:[81,None,0],1:[134,None,0],2:[0,None,0],3:[11,None,0]})
        profile=self.engine.profile(self.pid)
        self.assertEqual(profile['curl'],[[101,81],[154,134],None,[25,11]])
        self.assertEqual(self.engine.curl_percent(self.pid,[91,144,0,18]),[50,50,None,50])
        self.assertFalse(profile['quality'][2]['usable'])

    def test_noisy_but_distinct_range_is_saved_with_warning(self):
        quality=self.engine.save_calibration(self.pid,{i:[1000,0,6] for i in range(4)},
            {i:[1002,None,6] for i in range(4)})
        self.assertTrue(all(q['usable'] and q['low_confidence'] for q in quality))
        self.assertEqual(self.engine.curl_percent(self.pid,[1001]*4),[50]*4)

    def test_very_low_endpoints_are_usable_when_different(self):
        self.engine.save_calibration(self.pid,{i:[0,0,0] for i in range(4)},
            {i:[2,None,0] for i in range(4)})
        self.assertEqual(self.engine.curl_percent(self.pid,[1]*4),[50]*4)

    def test_one_count_range_is_accepted_with_coarse_resolution_warning(self):
        quality=self.engine.save_calibration(self.pid,{i:[3,0,0] for i in range(4)},
            {i:[4,None,0] for i in range(4)})
        self.assertTrue(all(q['usable'] and q['low_confidence'] for q in quality))

    def test_saving_one_finger_preserves_the_other_ranges(self):
        self.engine.save_calibration(self.pid,{i:[100,0,0] for i in range(4)},
            {i:[120,None,0] for i in range(4)})
        self.engine.save_calibration(self.pid,{2:[3,0,0]},{2:[7,None,0]})
        self.assertEqual(self.engine.profile(self.pid)['curl'],[[100,120],[100,120],[3,7],[100,120]])

    def test_individual_capture_can_save_without_all_four_fingers(self):
        self.start();self.fill(3)
        result=self.client.post('/api/calibration/capture',json={'finger':2,'pose':'open'})
        self.assertEqual(result.status_code,200)
        self.fill(7)
        self.assertEqual(self.client.post('/api/calibration/capture',json={'finger':2,'pose':'bent'}).status_code,200)
        result=self.client.post('/api/calibration/save-finger',json={'finger':2})
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.engine.profile(self.pid)['curl'],[None,None,[3,7],None])

    def test_low_and_zero_channels_can_be_display_zeroed(self):
        self.stream.accept({'type':'sample','boot':1,'ms':50,'raw':[101,154,0,11],'fault':'sensor_rail'})
        response=self.client.post('/api/zero',json={})
        self.assertEqual(response.status_code,200)
        live=self.client.get('/api/live').json
        self.assertEqual(live['zeroed_raw'],[0]*4)
        self.assertEqual(live['sample']['raw'],[101,154,0,11])
        self.assertTrue(live['sensor_health'][2]['near_rail'])

    def test_unstable_pose_rejected(self):
        self.start(); self.fill()
        self.stream.samples[5]['raw'][0]=1400
        self.assertEqual(self.client.post('/api/calibration/baseline').status_code,400)

    def test_assistance_rejected_during_calibration(self):
        self.start()
        self.assertEqual(self.client.post('/api/assist',json={'command':'ARM'}).status_code,400)
        self.fill(armed=True)
        self.assertEqual(self.client.post('/api/calibration/baseline').status_code,400)

    def test_no_training_while_calibrating(self):
        self.start(); self.fill(duration=6)
        self.assertEqual(self.client.post(f'/api/profiles/{self.pid}/sessions',json={}).status_code,400)

    def test_device_transport_failure_is_json(self):
        def fail(command):
            raise OSError('offline')
        self.stream.command_sender = fail
        result=self.client.post('/api/stop')
        self.assertEqual(result.status_code,503)
        self.assertIn('error',result.json)

    def test_stale_data_rejected(self):
        self.fill()
        with patch('app.time.monotonic',return_value=time.monotonic()+2):
            self.assertFalse(self.client.get('/api/live').json['connected'])
            with self.assertRaises(ValueError): self.stream.window(10)

    def test_duplicate_frames_do_not_refresh(self):
        frame={'type':'sample','boot':1,'ms':100,'raw':[1000]*4}
        self.stream.accept(frame)
        first=self.stream.latest['t']
        self.stream.accept(frame)
        self.assertEqual(len(self.stream.samples),1)
        self.assertEqual(self.stream.latest['t'],first)

    def test_restart_clears_window(self):
        self.fill()
        self.stream.accept({'type':'sample','boot':2,'ms':1,'raw':[1000]*4})
        self.assertEqual(len(self.stream.samples),1)

    def test_faults_and_serial_gaps_rejected(self):
        self.fill(fault='sensor_rail')
        with self.assertRaises(ValueError): self.stream.window(10)
        self.fill(duration=6)
        self.stream.samples[30]['t']-=2
        with self.assertRaises(ValueError): self.stream.window(10)

    def test_passive_recording_with_rail_is_flagged_and_excluded_from_model(self):
        self.fill(raw=14, fault='sensor_rail', duration=6)
        response = self.client.post(f'/api/profiles/{self.pid}/sessions', json={'seconds': 6})
        self.assertEqual(response.status_code, 201, response.json)
        self.assertIn('excluded from pattern matching', response.json['warning'])
        saved = self.engine.sessions()[0]
        self.assertIsNotNone(saved['quality_warning'])
        self.assertNotIn(str(self.pid), self.client.get('/api/model').json['sessions_per_profile'])
        self.assertEqual(self.client.post('/api/identify', json={'seconds': 6}).status_code, 400)

    def test_sensor_masks_are_recorded_from_firmware_frame(self):
        self.stream.accept({'type':'sample','boot':1,'ms':50,'raw':[1000,0,1000,1000],
                            'fault':'sensor_rail','sensor_low_mask':2,'sensor_high_mask':0})
        self.assertEqual(self.stream.latest['sensor_low_mask'], 2)
        self.assertEqual(self.stream.latest['sensor_high_mask'], 0)

    def test_middle_low_baseline_is_accepted_with_complete_masks(self):
        self.fill(raw=1000, fault='sensor_rail', duration=6)
        for sample in self.stream.samples:
            sample['raw'] = [1000, 0, 1000, 1000]
            sample['sensor_low_mask'], sample['sensor_high_mask'] = 2, 0
        response = self.client.post(f'/api/profiles/{self.pid}/sessions', json={'seconds': 6})
        self.assertEqual(response.status_code, 201, response.json)
        self.assertIsNone(response.json['warning'])
        self.assertIn('Middle finger low relaxed baseline accepted', response.json['note'])
        self.assertIsNone(self.engine.sessions()[0]['quality_warning'])

    def test_middle_and_pinky_low_are_accepted_with_channel_masks(self):
        self.fill(raw=1000, fault='sensor_rail', duration=6)
        for sample in self.stream.samples:
            sample['raw'] = [1000, 0, 1000, 14]
            sample['sensor_low_mask'], sample['sensor_high_mask'] = 10, 0
        response = self.client.post(f'/api/profiles/{self.pid}/sessions', json={'seconds': 6})
        self.assertEqual(response.status_code, 201, response.json)
        self.assertIsNone(response.json['warning'])
        self.assertIn('Middle and Pinky', response.json['note'])
        self.assertIsNone(self.engine.sessions()[0]['quality_warning'])
        with patch.object(self.engine, 'identify', return_value={'match': None, 'reason': 'test'}):
            self.assertEqual(self.client.post('/api/identify', json={'seconds': 6}).status_code, 200)

    def test_all_finger_low_baselines_are_accepted_with_channel_masks(self):
        self.fill(raw=14, fault='sensor_rail', duration=6)
        for sample in self.stream.samples:
            sample['sensor_low_mask'], sample['sensor_high_mask'] = 15, 0
        response = self.client.post(f'/api/profiles/{self.pid}/sessions', json={'seconds': 6})
        self.assertEqual(response.status_code, 201, response.json)
        self.assertIsNone(response.json['warning'])
        self.assertIn('Index and Middle and Ring and Pinky', response.json['note'])
        with patch.object(self.engine, 'identify', return_value={'match': None, 'reason': 'test'}):
            self.assertEqual(self.client.post('/api/identify', json={'seconds': 6}).status_code, 200)

    def test_legacy_firmware_keeps_aggregate_rail_fault_ambiguous(self):
        self.fill(raw=1000, fault='sensor_rail', duration=6)
        for sample in self.stream.samples: sample['raw'] = [1000, 0, 1000, 1000]
        response = self.client.post(f'/api/profiles/{self.pid}/sessions', json={'seconds': 6})
        self.assertIn('unidentified sensor', response.json['warning'])
        self.assertIsNotNone(self.engine.sessions()[0]['quality_warning'])

    def test_middle_low_does_not_mask_other_fingers_fault(self):
        self.fill(raw=1000, fault='sensor_rail', duration=6)
        for sample in self.stream.samples:
            sample['raw'] = [1000, 0, 1000, 1000]
            sample['sensor_low_mask'], sample['sensor_high_mask'] = 2, 4
        response = self.client.post(f'/api/profiles/{self.pid}/sessions', json={'seconds': 6})
        self.assertIn('ring', response.json['warning'])
        self.assertIsNotNone(self.engine.sessions()[0]['quality_warning'])

    def test_pattern_matching_accepts_middle_low_with_firmware_masks(self):
        self.fill(raw=1000, fault='sensor_rail', duration=6)
        for sample in self.stream.samples:
            sample['raw'] = [1000, 0, 1000, 1000]
            sample['sensor_low_mask'], sample['sensor_high_mask'] = 2, 0
        with patch.object(self.engine, 'identify', return_value={'match': None, 'reason': 'test'}) as identify:
            response = self.client.post('/api/identify', json={'seconds': 6})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertIn('Middle finger low relaxed baseline accepted', response.json['note'])
        identify.assert_called_once()

    def test_pattern_matching_rejects_other_or_unidentified_fault(self):
        for masks in ((2, 4), (None, None)):
            self.fill(raw=1000, fault='sensor_rail', duration=6)
            for sample in self.stream.samples:
                sample['raw'] = [1000, 0, 1000, 1000]
                sample['sensor_low_mask'], sample['sensor_high_mask'] = masks
            with patch.object(self.engine, 'identify') as identify:
                response = self.client.post('/api/identify', json={'seconds': 6})
            self.assertEqual(response.status_code, 400, response.json)
            identify.assert_not_called()

    def test_pattern_matching_rejects_armed_and_stale_readings(self):
        self.fill(raw=0, fault='sensor_rail', armed=True, duration=6)
        self.assertEqual(self.client.post('/api/identify', json={'seconds': 6}).status_code, 400)
        self.stream.latest['t'] = time.monotonic() - 2
        self.assertEqual(self.client.post('/api/identify', json={'seconds': 6}).status_code, 400)

    def test_range_practice_is_saved_per_user_and_tracks_calibration(self):
        self.engine.save_calibration(self.pid, {0:[1000,None,0]}, {0:[2000,None,0]})
        calibration=self.engine.profile(self.pid)['curl']
        payload={'minimums':[10,None,None,None], 'maximums':[70,None,None,None],
                 'source':'Demo', 'sample_count':8, 'calibration':calibration}
        result=self.client.post(f'/api/profiles/{self.pid}/range-practices', json=payload)
        self.assertEqual(result.status_code,201,result.json)
        rows=self.client.get(f'/api/profiles/{self.pid}/range-practices').json['practices']
        self.assertEqual(rows[0]['maximums'][0],70)
        self.assertEqual(rows[0]['source'],'Demo')
        self.assertTrue(rows[0]['same_calibration'])
        other=self.engine.create('Other')
        self.assertEqual(self.client.get(f'/api/profiles/{other}/range-practices').json['practices'],[])
        self.engine.save_calibration(self.pid, {0:[900,None,0]}, {0:[2100,None,0]})
        self.assertFalse(self.client.get(f'/api/profiles/{self.pid}/range-practices').json['practices'][0]['same_calibration'])
        self.assertEqual(self.client.post(f'/api/profiles/{self.pid}/range-practices', json=payload).status_code,400)

    def test_bench_follow_history_is_distinct_and_demo_is_rejected(self):
        self.engine.save_calibration(self.pid, {0:[1000,None,0]}, {0:[2000,None,0]})
        data={'minimums':[10,None,None,None], 'maximums':[70,None,None,None],
              'source':'USB', 'sample_count':8, 'calibration':self.engine.profile(self.pid)['curl'],
              'exercise_mode':'bench_follow'}
        response=self.client.post(f'/api/profiles/{self.pid}/range-practices',json=data)
        self.assertEqual(response.status_code,201,response.json)
        rows=self.client.get(f'/api/profiles/{self.pid}/range-practices').json['practices']
        self.assertEqual(rows[0]['exercise_mode'],'bench_follow')
        data['source']='Demo'
        self.assertEqual(self.client.post(f'/api/profiles/{self.pid}/range-practices',json=data).status_code,400)

    def test_range_practice_rejects_bad_ranges_and_too_few_samples(self):
        self.engine.save_calibration(self.pid, {0:[1000,None,0]}, {0:[2000,None,0]})
        data={'minimums':[10,None,None,None], 'maximums':[70,None,None,None],
              'source':'USB','sample_count':1,'calibration':self.engine.profile(self.pid)['curl']}
        self.assertEqual(self.client.post(f'/api/profiles/{self.pid}/range-practices',json=data).status_code,400)
        data.update(sample_count=2, maximums=[101,None,None,None])
        self.assertEqual(self.client.post(f'/api/profiles/{self.pid}/range-practices',json=data).status_code,400)
        self.assertEqual(self.engine.range_practices(self.pid),[])

    def test_passive_recording_with_armed_servo_is_rejected(self):
        self.fill(raw=14, fault='sensor_rail', armed=True, duration=6)
        response = self.client.post(f'/api/profiles/{self.pid}/sessions', json={'seconds': 6})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.engine.sessions(), [])

    def test_physical_stop_does_not_prevent_passive_calibration(self):
        self.start(); self.fill(fault='physical_stop')
        self.assertEqual(self.client.post('/api/calibration/baseline').status_code,200)

    def test_suggestions_require_limits_and_measured_angles(self):
        self.fill(duration=6)
        result=self.client.post(f'/api/profiles/{self.pid}/suggestions',json={})
        self.assertEqual(result.json['status'],'needs_configuration')

    def test_suggestions_capped_by_approved_limit(self):
        self.engine.configure(self.pid,[[1000,2000,0,80]]*4,[30]*4)
        rows=[{'t':i*.05,'raw':[1000+i*8]*4} for i in range(121)]
        result=self.engine.suggestions(self.pid,rows)
        self.assertTrue(all(f['candidate_target_deg']<=30 for f in result['fingers']))

    def test_identity_training_and_unknown_rejection(self):
        other=self.engine.create('Other user')
        def rows(base):
            return [{'t':n*.05,'raw':[base+(n%10)*10]*4} for n in range(121)]
        for base,pid in [(1000,self.pid),(2500,other)]:
            for offset in (0,5,10): self.engine.save_session(pid,rows(base+offset))
        self.assertEqual(self.engine.identify(rows(1004))['match'],self.pid)
        self.assertIsNone(self.engine.identify(rows(1750))['match'])

    def test_short_training_rejected(self):
        with self.assertRaises(ValueError): self.engine.save_session(self.pid,[{'t':0,'raw':[1000]*4}])

    def test_export_has_raw_samples(self):
        self.fill(duration=6)
        response=self.client.post(f'/api/profiles/{self.pid}/sessions',json={'seconds':10})
        self.assertEqual(response.status_code,201)
        export=self.client.get(f'/api/profiles/{self.pid}/export').json
        self.assertIn('raw',export['sessions'][0]['samples'][0])


if __name__ == '__main__':
    unittest.main()
