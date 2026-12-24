from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from scripts.check_android_qr_camera import BUTTON, CANCEL, DENIED, find_node


@pytest.mark.parametrize('attribute,value,resource', [
    ('text', BUTTON, False),
    ('text', DENIED, False),
    ('resource-id', 'com.android.permissioncontroller:id/permission_deny_button', True),
])
def test_camera_acceptance_resolves_translated_button_or_stable_system_id(attribute, value, resource):
    xml = ET.Element('hierarchy')
    ET.SubElement(xml, 'node', {attribute: value, 'enabled': 'true', 'bounds': '[10,20][30,40]'})
    assert find_node(ET.tostring(xml, encoding='unicode'), value.rsplit('/', 1)[-1], resource=resource) == (20, 30)
    xml[0].set('enabled', 'false')
    assert find_node(ET.tostring(xml, encoding='unicode'), value.rsplit('/', 1)[-1], resource=resource) is None


def test_camera_cancel_lookup_accepts_platform_uppercase_button_style():
    xml = ET.Element('hierarchy')
    ET.SubElement(xml, 'node', {'text': CANCEL.upper(), 'enabled': 'true', 'bounds': '[10,20][30,40]'})
    assert find_node(ET.tostring(xml, encoding='unicode'), CANCEL) == (20, 30)


def test_scanner_is_private_and_emulator_uses_real_camera_path_before_deeplink():
    root = Path(__file__).resolve().parents[1]
    app = root / 'android/app/src/main'
    namespace = '{http://schemas.android.com/apk/res/android}'
    activities = ET.parse(app / 'AndroidManifest.xml').getroot().findall('application/activity')
    scanner = next(entry for entry in activities if entry.get(namespace + 'name') == '.QrScannerActivity')
    assert scanner.get(namespace + 'exported') == 'false'
    activity = (app / 'java/ru/noah/mobile/MainActivity.java').read_text(encoding='utf-8')
    assert 'QrScannerActivity.class' in activity
    assert 'confirmPairingQr(data.getStringExtra(QrScannerActivity.EXTRA_QR))' in activity
    workflow = (root / '.github/workflows/build_apk_candidate.yml').read_text(encoding='utf-8')
    assert '-camera-back emulated' in workflow
    assert workflow.index('scripts/check_android_qr_camera.py') < workflow.index('scripts/check_android_qr_pairing.py')
