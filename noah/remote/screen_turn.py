"""Optional TURN service for screen WebRTC over the HTTPS signaling tunnel."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hmac
import ipaddress
import os
import secrets
import time


@dataclass(frozen=True)
class ScreenTurn:
    address: str
    listen_port: int
    min_port: int
    max_port: int
    secret: str

    def ice_server(self, identity: tuple[int, str] | None = None) -> dict:
        # coturn TURN REST credentials; never send the shared secret to clients.
        expires, suffix = identity or (int(time.time()) + 600, secrets.token_hex(12))
        username = f"{expires}:noah-screen-{suffix}"
        mac = hmac.digest(self.secret.encode("utf-8"), username.encode("ascii"), "sha1")
        return {"urls": f"turn:{self.address}:{self.listen_port}?transport=udp",
                "username": username, "credential": base64.b64encode(mac).decode("ascii")}

    def relay_sdp(self, sdp: str, *, control: bool) -> str:
        """Reject any advertised destination outside our TURN allocation range."""
        lines = sdp.splitlines()
        media = [line.split()[0] for line in lines if line.startswith("m=")]
        if media != (["m=video", "m=application"] if control else ["m=video"]):
            raise ValueError("Unexpected WebRTC media")
        output, candidates = [], 0
        for line in lines:
            if line.startswith("a=candidate:"):
                cols = line.split()
                if (len(cols) < 8 or cols[1] != "1" or cols[2].lower() != "udp" or cols[4] != self.address
                        or cols[6:8] != ["typ", "relay"] or not cols[5].isascii() or not cols[5].isdigit()
                        or len(cols[5]) > 5 or not self.min_port <= int(cols[5]) <= self.max_port):
                    continue
                line = " ".join(cols[:8])
                candidates += 1
            if line.startswith("c=IN IP"):
                line = "c=IN IP4 0.0.0.0"
            output.append(line)
        if not candidates:
            raise ValueError("No configured TURN candidate")
        return "\r\n".join(output) + "\r\n"


def screen_turn_from_env() -> ScreenTurn | None:
    """Read deployment settings on the PC, never from a phone request."""
    try:
        ip = ipaddress.IPv4Address(os.environ.get("NOAH_SCREEN_TURN_IP", ""))
        secret = os.environ.get("NOAH_SCREEN_TURN_SECRET", "")
        listen = int(os.environ.get("NOAH_SCREEN_TURN_PORT", "3478"))
        low = int(os.environ.get("NOAH_SCREEN_TURN_MIN_PORT", "49160"))
        high = int(os.environ.get("NOAH_SCREEN_TURN_MAX_PORT", "49200"))
        if (not ip.is_global or ip.is_multicast or len(secret) < 32
                or not 1 <= listen <= 65535 or not 1024 <= low <= high <= 65535):
            return None
        return ScreenTurn(str(ip), listen, low, high, secret)
    except ValueError:
        return None
