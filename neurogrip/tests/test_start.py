from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import start


class LauncherTests(unittest.TestCase):
    def test_single_supported_usb_adapter_is_selected(self):
        port = SimpleNamespace(vid=0x10c4,device='COM7',description='CP2102 USB adapter')
        with patch('builtins.input', side_effect=AssertionError('Unexpected prompt')):
            self.assertEqual(start.choose_serial([port]),'COM7')

    def test_multiple_adapters_require_selection(self):
        ports=[SimpleNamespace(vid=0x10c4,device=f'COM{i}',description='CP2102') for i in (3,7)]
        with patch('builtins.input', return_value='2'):
            self.assertEqual(start.choose_serial(ports),'COM7')

    def test_no_ports_gives_actionable_error(self):
        with self.assertRaisesRegex(ValueError,'data cable'):
            start.choose_serial([])

    def test_saved_wifi_settings_need_no_prompts(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(start,'SETTINGS',Path(folder)/'settings.json'), \
             patch.object(start,'firmware_key',return_value=None), patch.dict(start.os.environ,{},clear=True), \
             patch('builtins.input',side_effect=AssertionError('Unexpected prompt')), \
             patch('getpass.getpass',side_effect=AssertionError('Unexpected key prompt')):
            self.assertEqual(start.wifi_settings({'address':'192.168.4.1','key':'test-only-key-123456'}),
                             ('192.168.4.1','test-only-key-123456'))

    def test_first_run_defaults_and_hidden_key_persist(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(start,'SETTINGS',Path(folder)/'settings.json'), \
             patch.object(start,'firmware_key',return_value=None), patch.dict(start.os.environ,{},clear=True), \
             patch('builtins.input',return_value=''), patch('getpass.getpass',return_value='test-only-key-123456'):
            self.assertEqual(start.wifi_settings({})[0],'192.168.4.1')
            self.assertEqual(start.load_settings()['key'],'test-only-key-123456')

    def test_url_and_credentials_are_rejected_in_host(self):
        with patch('builtins.input', return_value='http://user:pass@host/'):
            with self.assertRaisesRegex(ValueError,'IP address'):
                start.wifi_settings({})

    def test_key_comes_from_local_config_without_editing_it(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(start,'ROOT',Path(folder)):
            target = Path(folder)/'firmware'/'RehabGlove'
            target.mkdir(parents=True)
            text='const char *DEVICE_KEY = "test-only-key-123456";'
            (target/'config.h').write_text(text)
            self.assertEqual(start.firmware_key(),'test-only-key-123456')
            self.assertEqual((target/'config.h').read_text(),text)

    def test_placeholder_key_is_not_silently_used(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(start,'ROOT',Path(folder)):
            target=Path(folder)/'firmware'/'RehabGlove'
            target.mkdir(parents=True)
            (target/'config.example.h').write_text('const char *DEVICE_KEY = "change-this-device-key";')
            self.assertIsNone(start.firmware_key())


if __name__ == '__main__':
    unittest.main()
