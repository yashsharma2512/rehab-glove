from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
from desktop_service import DesktopService, read_config, join_wifi


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.service=DesktopService(Path(self.temp.name)/'data.sqlite3')

    def tearDown(self):
        self.service.close()
        self.temp.cleanup()

    def wait_samples(self,pose):
        self.service.demo_pose=pose
        # Enough stable readings for the actual calibration endpoint.
        time.sleep(1.4)

    def test_full_demo_baseline_calibration_through_flask(self):
        self.service.connect('Demo')
        pid=self.service.call('profiles',{'name':'Desktop test'})['id']
        self.service.call(f'profiles/{pid}/calibration/start',{})
        self.wait_samples('straight')
        self.assertEqual(self.service.call('calibration/baseline',{})['baseline_raw'],[1400]*4)
        self.wait_samples('curl')
        self.service.call('calibration/curl',{})
        self.service.call('calibration/finish',{})
        live=self.service.call(f'live?profile_id={pid}')
        self.assertEqual(live['curl_percent'],[100]*4)
        self.assertEqual(live['angles_deg'],[None]*4)

    def test_disconnect_stops_worker_and_does_not_refresh_old_readings(self):
        self.service.connect('Demo')
        worker=self.service.worker
        time.sleep(.1)
        self.service.disconnect()
        self.assertFalse(worker.is_alive())
        time.sleep(.1)
        self.assertFalse(self.service.call('live')['connected'])

    def test_reconnect_does_not_leave_old_worker_running(self):
        self.service.connect('Demo')
        first=self.service.worker
        self.service.connect('Demo')
        self.assertFalse(first.is_alive())
        self.assertTrue(self.service.worker.is_alive())

    def test_invalid_wifi_configuration_does_not_start_worker(self):
        with self.assertRaises(ValueError): self.service.connect('Wi-Fi','http://bad/','short')
        self.assertIsNone(self.service.worker)

    def test_local_config_takes_precedence_without_rewriting_files(self):
        with tempfile.TemporaryDirectory() as folder, patch('desktop_service.ROOT',Path(folder)):
            location=Path(folder)/'firmware'/'RehabGlove'; location.mkdir(parents=True)
            (location/'config.example.h').write_text('const char *DEVICE_KEY = "example-not-a-real-key";')
            local='const char *DEVICE_KEY = "local-not-a-real-key";'
            (location/'config.h').write_text(local)
            self.assertEqual(read_config()['DEVICE_KEY'],'local-not-a-real-key')
            self.assertEqual((location/'config.h').read_text(),local)

    def test_wifi_failure_does_not_reveal_password(self):
        with patch('desktop_service.sys.platform','win32'), patch('desktop_service.subprocess.CREATE_NO_WINDOW',0,create=True), \
             patch('desktop_service.subprocess.run') as run:
            run.return_value.returncode=1
            with self.assertRaises(ValueError) as error: join_wifi('Test network','test-password')
            self.assertNotIn('test-password',str(error.exception))

    def test_website_and_offline_assets_are_served(self):
        client=self.service.app.test_client()
        response=client.get('/')
        self.assertEqual(response.status_code,200)
        self.assertIn(b'Movement Studio',response.data)
        response.close()
        for path in ('/assets/style.css','/assets/app.js'):
            with client.get(path) as asset:
                self.assertEqual(asset.status_code,200)

    def test_website_can_connect_demo_without_device_credentials(self):
        result=self.service.call('connection/connect',{'mode':'Demo'})
        self.assertEqual(result['mode'],'Demo')
        self.assertEqual(self.service.call('connection')['mode'],'Demo')
        self.service.call('demo/pose',{'pose':'straight'})
        self.assertEqual(self.service.demo_pose,'straight')
        self.service.call('connection/disconnect',{})
        self.assertIsNone(self.service.mode)

    def test_connection_settings_do_not_expose_keys_or_passwords(self):
        result=self.service.call('connection')
        self.assertNotIn('key',result)
        self.assertNotIn('password',result)
        self.assertIn('has_key',result)

    def test_unrelated_websites_cannot_control_glove(self):
        client=self.service.app.test_client()
        response=client.post('/api/connection/connect',json={'mode':'Demo'},headers={'Origin':'https://unrelated.example'})
        self.assertEqual(response.status_code,403)
        self.assertIsNone(self.service.mode)
        self.assertEqual(client.get('/api/connection',headers={'Host':'unrelated.example'}).status_code,400)

    def test_web_connection_cannot_interrupt_calibration(self):
        self.service.connect('Demo')
        pid=self.service.call('profiles',{'name':'User'})['id']
        self.service.call(f'profiles/{pid}/calibration/start',{})
        client=self.service.app.test_client()
        self.assertEqual(client.post('/api/connection/connect',json={'mode':'Demo'}).status_code,400)
