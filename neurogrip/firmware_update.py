"""Authenticated HTTP OTA transport. Images and keys stay on the local network."""
import hashlib
import json
import struct
import urllib.error
import urllib.request
import uuid

MAX_IMAGE = 2 * 1024 * 1024


def validate_image(image):
    if not 256 <= len(image) <= MAX_IMAGE:
        raise ValueError('Choose an ESP32 application .bin between 256 bytes and 2 MB')
    # ESP image header, original ESP32 chip ID and app descriptor in first segment.
    if image[0] != 0xE9 or not 1 <= image[1] <= 16 or struct.unpack_from('<H', image, 12)[0] != 0:
        raise ValueError('This image is not for the original ESP32 Dev Module')
    if struct.unpack_from('<I', image, 32)[0] != 0xABCD5432:
        raise ValueError('Choose the application .bin, not a bootloader, partitions or merged-flash image')
    return {'size': len(image), 'md5': hashlib.md5(image).hexdigest()}


def device_request(address, key, path, data=None, headers=None, timeout=4):
    request=urllib.request.Request('http://'+address+path,data=data,
        headers={'X-Glove-Key':key,**(headers or {})})
    try:
        with urllib.request.urlopen(request,timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code==404:
            raise ValueError('OTA is not installed yet. Upload the new RehabGlove sketch once by USB.') from exc
        if exc.code==401: raise ValueError('The glove rejected the device key. Check Connection settings.') from exc
        raise ValueError(f'The glove rejected the update (HTTP {exc.code}). Check the application image and OTA partition size.') from exc
    except (OSError,ValueError) as exc:
        raise ValueError('The glove did not confirm the request. Check Wi-Fi and power; check firmware status before retrying an update.') from exc


def firmware_info(address,key):
    info=device_request(address,key,'/api/firmware')
    if not info.get('ota') or info.get('chip_id') != 0 or not isinstance(info.get('max_size'),int) or info['max_size']<=0:
        raise ValueError('This glove does not report a usable original-ESP32 OTA partition')
    return info


def send_image(address,key,image,metadata):
    boundary='GloveFirmware'+uuid.uuid4().hex
    body=(f'--{boundary}\r\nContent-Disposition: form-data; name="firmware"; filename="firmware.bin"\r\n'
          'Content-Type: application/octet-stream\r\n\r\n').encode()+image+f'\r\n--{boundary}--\r\n'.encode()
    result=device_request(address,key,'/api/firmware',body,
        {'Content-Type':'multipart/form-data; boundary='+boundary,'X-Firmware-Size':str(metadata['size']),
         'X-Firmware-MD5':metadata['md5']},timeout=90)
    if not result.get('ok'): raise ValueError('The glove did not accept the firmware image')
    return result
