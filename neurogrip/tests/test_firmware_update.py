import hashlib
import io
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
from desktop_service import DesktopService
from firmware_update import validate_image,send_image,MAX_IMAGE


def application_image():
    image=bytearray(512)
    image[0]=0xE9;image[1]=1
    struct.pack_into('<I',image,32,0xABCD5432)
    return bytes(image)


class ImageTests(unittest.TestCase):
    def test_application_header_and_integrity_metadata(self):
        image=application_image()
        self.assertEqual(validate_image(image),{'size':512,'md5':hashlib.md5(image).hexdigest()})

    def test_other_chip_and_bootloader_are_rejected(self):
        image=bytearray(application_image());image[12]=9
        with self.assertRaisesRegex(ValueError,'original ESP32'):validate_image(image)
        image=bytearray(application_image());image[32:36]=b'\0'*4
        with self.assertRaisesRegex(ValueError,'application .bin'):validate_image(image)

    def test_bad_size_or_magic_rejected(self):
        for data in (b'bad',b'\0'*512,b'\0'*(MAX_IMAGE+1)):
            with self.assertRaises(ValueError):validate_image(data)

    def test_transport_sends_size_digest_and_multipart_image(self):
        image=application_image();metadata=validate_image(image)
        with patch('firmware_update.device_request',return_value={'ok':True}) as request:
            send_image('192.168.4.1','test-key',image,metadata)
            args,kwargs=request.call_args
            self.assertIn(image,args[3])
            self.assertEqual(args[4]['X-Firmware-Size'],'512')
            self.assertEqual(args[4]['X-Firmware-MD5'],metadata['md5'])
            self.assertEqual(kwargs['timeout'],90)


class OtaRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.service=DesktopService(Path(self.temp.name)/'test.sqlite3')
        self.client=self.service.app.test_client()

    def tearDown(self):
        self.service.close();self.temp.cleanup()

    def upload(self,image=None,name='firmware.bin'):
        return self.client.post('/api/firmware/update',data={'firmware':(io.BytesIO(image or application_image()),name)},content_type='multipart/form-data')

    def test_demo_and_usb_cannot_update_hardware(self):
        for mode in ('Demo','USB',None):
            self.service.mode=mode
            self.assertEqual(self.upload().status_code,400)

    def test_calibration_blocks_update(self):
        self.service.mode='Wi-Fi';self.service.stream.calibration={'profile_id':1}
        self.assertEqual(self.upload().status_code,400)

    def test_success_stops_assistance_suspends_polling_and_reconnects(self):
        self.service.mode='Wi-Fi'
        with patch('firmware_update.firmware_info',return_value={'max_size':1024,'version':'old'}), \
             patch('firmware_update.device_request',return_value={'armed':False,'boot':99}), \
             patch('firmware_update.send_image',return_value={'ok':True}) as send, \
             patch.object(self.service.stream,'command') as command,patch.object(self.service,'connect') as reconnect:
            response=self.upload()
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json['previous_boot'],99)
            command.assert_called_once_with('STOP');send.assert_called_once();reconnect.assert_called_once()
            self.assertFalse(self.service.ota_updating)

    def test_armed_glove_and_large_image_do_not_flash(self):
        self.service.mode='Wi-Fi'
        with patch('firmware_update.firmware_info',return_value={'max_size':1024}), \
             patch('firmware_update.device_request',return_value={'armed':True}), \
             patch('firmware_update.send_image') as send,patch.object(self.service.stream,'command'):
            self.assertEqual(self.upload().status_code,400);send.assert_not_called()
        with patch('firmware_update.firmware_info',return_value={'max_size':256}),patch('firmware_update.send_image') as send:
            self.assertEqual(self.upload().status_code,400);send.assert_not_called()

    def test_failed_transfer_still_resumes_connection(self):
        self.service.mode='Wi-Fi'
        with patch('firmware_update.firmware_info',return_value={'max_size':1024}), \
             patch('firmware_update.device_request',return_value={'armed':False}), \
             patch('firmware_update.send_image',side_effect=ValueError('Interrupted')), \
             patch.object(self.service.stream,'command'),patch.object(self.service,'connect') as reconnect:
            self.assertEqual(self.upload().status_code,400);reconnect.assert_called_once()
            self.assertFalse(self.service.ota_updating)

    def test_shutdown_and_arming_blocked_during_transfer(self):
        self.service.ota_updating=True
        for path in ('/api/server/shutdown','/api/assist'):
            self.assertEqual(self.client.post(path,json={'command':'ARM'}).status_code,409)
        self.service.ota_updating=False

    def test_multipart_body_can_exceed_normal_json_limit(self):
        self.service.mode='Wi-Fi'
        image=application_image()+b'\0'*20000
        with patch('firmware_update.firmware_info',return_value={'max_size':MAX_IMAGE}), \
             patch('firmware_update.device_request',return_value={'armed':False}),patch('firmware_update.send_image'), \
             patch.object(self.service.stream,'command'),patch.object(self.service,'connect'):
            self.assertEqual(self.upload(image).status_code,200)
