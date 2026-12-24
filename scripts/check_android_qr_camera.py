#!/usr/bin/env python3
"""Tap the real Noah scan button, deny camera once, then allow and start preview."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import shlex
import subprocess
import time
import xml.etree.ElementTree as ET


BUTTON = 'Сканировать QR с ПК'
DENIED = '⚠ Чтобы сканировать QR, разрешите Ною доступ к камере в настройках Android.'
PREVIEW = 'Наведите камеру на QR на экране Ноя'
CANCEL = 'Отмена сканирования'
UI_XML = '/sdcard/noah-camera-check.xml'


def find_node(xml: str, label: str, *, resource: bool = False) -> tuple[int, int] | None:
    for node in ET.fromstring(xml).iter('node'):
        name = node.get('resource-id', '').rsplit('/', 1)[-1] if resource else node.get('text', '').casefold()
        if name != (label if resource else label.casefold()) or node.get('enabled') != 'true':
            continue
        match = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds', ''))
        if match:
            left, top, right, bottom = map(int, match.groups())
            if right > left and bottom > top:
                return (left + right) // 2, (top + bottom) // 2
    return None


def check(adb: str, output: Path) -> None:
    def shell(*args: str) -> str:
        return subprocess.check_output([adb, 'shell', shlex.join(args)], timeout=20, text=True)

    def wait(label: str, *, tap: bool = False, resource: bool = False, capture: str = '') -> None:
        deadline = time.monotonic() + 50
        while time.monotonic() < deadline:
            try:
                shell('rm', '-f', UI_XML)
                shell('uiautomator', 'dump', UI_XML)
                xml = shell('cat', UI_XML)
                center = find_node(xml, label, resource=resource)
            except (subprocess.SubprocessError, ET.ParseError):
                center = None
            if center:
                if capture:
                    (output / capture).write_text(xml, encoding='utf-8')
                if tap:
                    shell('input', 'tap', *map(str, center))
                return
            time.sleep(1)
        # Allow-listed checkpoint and booleans only; never print arbitrary UI or QR data.
        xml = ''
        try:
            xml = shell('cat', UI_XML)
            (output / 'ui_qr_camera_failure.xml').write_text(xml, encoding='utf-8')
        except subprocess.SubprocessError:
            pass
        visible = ','.join(name for name, text in (
            ('setup', BUTTON), ('denied', DENIED), ('preview', PREVIEW), ('cancel', CANCEL),
            ('permission', 'permission_allow_foreground_only_button'),
            ('camera_error', 'Не удалось открыть камеру'),
        ) if text in xml) or 'none'
        print(f'::error title=Android QR camera::Missing checkpoint: {label}; visible markers: {visible}', flush=True)
        raise RuntimeError('Camera acceptance checkpoint failed')

    wait(BUTTON, tap=True)
    wait('permission_deny_button', tap=True, resource=True)
    wait(DENIED, capture='ui_qr_camera_denied.xml')
    wait(BUTTON, tap=True)
    wait('permission_allow_foreground_only_button', tap=True, resource=True)
    wait(PREVIEW, capture='ui_qr_camera_preview.xml')
    (output / 'qr_camera_preview.png').write_bytes(
        subprocess.check_output([adb, 'exec-out', 'screencap', '-p'], timeout=15))
    wait(CANCEL, tap=True)
    wait(BUTTON)
    # Reopen with permission already granted; the first scanner was closed.
    wait(BUTTON, tap=True)
    wait(PREVIEW)
    shell('input', 'keyevent', '4')
    wait(BUTTON)
    print('Camera permission denial, preview startup, cancellation and reopen passed.')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    check(args.adb, args.output)


if __name__ == '__main__':
    main()
