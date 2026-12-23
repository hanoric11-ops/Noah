#!/usr/bin/env python3
"""Android emulator acceptance: deliver the same URI as a successful QR scan."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import shlex
import subprocess
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET


def button_center(xml: str, label: str, *, require_dialog: bool = True) -> tuple[int, int] | None:
    root = ET.fromstring(xml)
    if require_dialog and not any(n.get("text") == "Подключить этот ПК?" for n in root.iter("node")):
        return None
    for node in root.iter("node"):
        if node.get("text", "").casefold() != label.casefold() or node.get("clickable") != "true" or node.get("enabled") != "true":
            continue
        match = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        if match:
            left, top, right, bottom = map(int, match.groups())
            if left < right and top < bottom:
                return (left + right) // 2, (top + bottom) // 2
    return None


def check(adb: str, log: Path, base: str, desktop_token: str, artifact: Path) -> None:
    def android(*args: str) -> str:
        return subprocess.check_output([adb, "shell", shlex.join(args)], text=True, timeout=15)

    def post(path: str, payload: dict, token: str = ""):
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(
            base + path, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "X-Noah-Token": token},
        ), timeout=5) as response:
            return json.load(response)

    def pair(confirmation: Path) -> None:
        before = Counter(log.read_text(encoding="utf-8").splitlines())
        result = post("/api/mobile-pairing/issue", {}, desktop_token)
        uri = result["uri"]
        android("am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", uri, "-p", "ru.noah.mobile")
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            try:
                android("uiautomator", "dump", "/sdcard/ui_pairing.xml")
                xml = android("cat", "/sdcard/ui_pairing.xml")
                center = button_center(xml, "Подключить")
            except (subprocess.SubprocessError, ET.ParseError):
                center = None
            if center is not None:
                confirmation.write_text(xml, encoding="utf-8")
                android("input", "tap", *map(str, center))
                break
            time.sleep(1)
        else:
            raise RuntimeError("Android did not present the QR confirmation dialog")

        deadline = time.monotonic() + 35
        expected = {"APK_QR_EXCHANGE_OK", "APK_QR_STATUS_OK", "APK_QR_PAGE_OK"}
        while time.monotonic() < deadline:
            observed = Counter(log.read_text(encoding="utf-8").splitlines()) - before
            if all(observed[marker] for marker in expected):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Android did not redeem the code and open the scoped WebView")
        from urllib.parse import parse_qs, urlsplit
        code = parse_qs(urlsplit(uri).query)["pair"][0]
        try:
            post("/api/mobile-pairing/exchange", {"code": code})
        except urllib.error.HTTPError as exc:
            if exc.code != 403:
                raise
        else:
            raise RuntimeError("QR code could be reused")
        print("QR URI accepted, confirmed and redeemed; scoped chat opened; code cannot be reused.")

    pair(artifact)

    if not post("/api/mobile-pairing/revoke", {}, desktop_token).get("ok"):
        raise RuntimeError("Desktop did not revoke the QR session")
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        try:
            android("uiautomator", "dump", "/sdcard/ui_pairing_revoked.xml")
            xml = android("cat", "/sdcard/ui_pairing_revoked.xml")
            root = ET.fromstring(xml)
            if any("QR-сессия больше недоступна" in (node.get("text", "") + node.get("content-desc", ""))
                   for node in root.iter("node")):
                artifact.with_name(artifact.stem + "-revoked.xml").write_text(xml, encoding="utf-8")
                break
        except (subprocess.SubprocessError, ET.ParseError):
            pass
        time.sleep(1)
    else:
        raise RuntimeError("Android WebView did not show the revoked QR session notice")
    print("Desktop revoked the session; Android showed the rescan notice without refreshing.")
    pair(artifact.with_name(artifact.stem + "-reconnected.xml"))
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            android("uiautomator", "dump", "/sdcard/ui_pairing_connected.xml")
            xml = android("cat", "/sdcard/ui_pairing_connected.xml")
            root = ET.fromstring(xml)
            if any("Подключено по QR" in (node.get("text", "") + node.get("content-desc", ""))
                   for node in root.iter("node")) and "QR-сессия больше недоступна" not in xml:
                artifact.with_name(artifact.stem + "-connected.xml").write_text(xml, encoding="utf-8")
                break
        except (subprocess.SubprocessError, ET.ParseError):
            pass
        time.sleep(1)
    else:
        raise RuntimeError("Android did not return to the connected state after a new QR")
    print("A fresh QR restored the Android WebView connection without resetting the app.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--adb", required=True)
    p.add_argument("--server-log", type=Path, required=True)
    p.add_argument("--base", default="http://127.0.0.1:8800")
    p.add_argument("--desktop-token", required=True)
    p.add_argument("--artifact", type=Path, required=True)
    args = p.parse_args()
    check(args.adb, args.server_log, args.base, args.desktop_token, args.artifact)


if __name__ == "__main__":
    main()
