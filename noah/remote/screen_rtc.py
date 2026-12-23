"""Low-latency WebRTC screen transport over LAN or configured TURN."""
from __future__ import annotations

import asyncio
import ipaddress
import sys
import threading


def screen_rtc_unavailable_reason() -> str:
    """Describe the intentional limitation of the Windows distribution."""
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        return ("Прямой эфир и управление недоступны в установочной версии Windows. "
                "Для них запустите Ноя из исходников с зависимостями WebRTC.")
    return ""


def lan_offer(sdp: str, peer: str, *, control: bool = False) -> str:
    """Pin browser ICE to the HTTP peer; never dial arbitrary SDP addresses."""
    ip = ipaddress.IPv4Address(peer)
    if not (ip.is_loopback or ip.is_link_local or any(ip in ipaddress.IPv4Network(net) for net in (
            "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))):
        raise ValueError("LAN peer required")
    media = [line.split()[0] for line in sdp.splitlines() if line.startswith("m=")]
    if media != (["m=video", "m=application"] if control else ["m=video"]):
        raise ValueError("One video track only")
    lines = []
    candidates = 0
    for line in sdp.splitlines():
        if line.startswith("a=candidate:"):
            parts = line.split()
            if (len(parts) < 8 or parts[1] != "1" or parts[2].lower() != "udp"
                    or parts[6:8] != ["typ", "host"] or not parts[5].isdigit()
                    or not 1024 <= int(parts[5]) <= 65535):
                continue
            if parts[4] != str(ip) and not parts[4].lower().endswith(".local"):
                continue
            parts[4] = str(ip)
            line = " ".join(parts[:8])
            candidates += 1
        lines.append(line)
    if not candidates:
        raise ValueError("No LAN ICE candidate")
    return "\r\n".join(lines) + "\r\n"


class ScreenRTC:
    def __init__(self):
        self._loop = None
        self._thread = None
        self._lock = threading.Lock()
        self._active = None

    def answer(self, sdp, peer, allowed, control_allowed=None, *, turn=None):
        control = control_allowed is not None
        sdp = turn.relay_sdp(sdp, control=control) if turn else lan_offer(sdp, peer, control=control)
        with self._lock:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(target=self._loop.run_forever, name="noah-screen-rtc", daemon=True)
                self._thread.start()
            future = asyncio.run_coroutine_threadsafe(self._answer(sdp, allowed, control_allowed, turn), self._loop)
        try:
            return future.result(timeout=8)
        except TimeoutError:
            future.cancel()
            raise

    def stop(self):
        with self._lock:
            loop, thread = self._loop, self._thread
            if loop is None:
                return

            async def shutdown():
                if self._active is not None:
                    try:
                        await asyncio.wait_for(self._active.close(), timeout=2)
                    except TimeoutError:
                        pass
                    self._active = None
                others = set(asyncio.all_tasks()) - {asyncio.current_task()}
                for task in others:
                    task.cancel()
                if others:
                    await asyncio.wait(others, timeout=1)

            try:
                asyncio.run_coroutine_threadsafe(shutdown(), loop).result(timeout=4)
            finally:
                loop.call_soon_threadsafe(loop.stop)
                thread.join(timeout=2)
                if not thread.is_alive():
                    loop.close()
                self._loop = self._thread = None

    async def _answer(self, sdp, allowed, control_allowed, turn):
        from aiortc import (RTCBundlePolicy, RTCConfiguration, RTCIceServer, RTCIceTransportPolicy,
                            RTCPeerConnection, RTCSessionDescription, VideoStreamTrack)
        from aiortc.mediastreams import MediaStreamError
        from av import VideoFrame
        from PIL import Image, ImageOps
        from noah.remote.screen_input import ScreenInput, VIDEO_WIDTH, VIDEO_HEIGHT

        if self._active is not None or not allowed():
            raise ValueError("Screen unavailable")
        ice_servers = [RTCIceServer(**turn.ice_server())] if turn else []
        pc = RTCPeerConnection(RTCConfiguration(
            iceServers=ice_servers, bundlePolicy=RTCBundlePolicy.MAX_BUNDLE,
            iceTransportPolicy=RTCIceTransportPolicy.RELAY if turn else RTCIceTransportPolicy.ALL,
        ))
        self._active = pc

        class ScreenTrack(VideoStreamTrack):
            def __init__(self):
                super().__init__()
                self.camera = None
                self.monitor = None

            async def recv(self):
                if not allowed():
                    raise MediaStreamError
                pts, time_base = await self.next_timestamp()
                if not allowed():
                    raise MediaStreamError
                try:
                    if self.camera is None:
                        from mss import mss
                        self.camera = mss()
                    self.monitor = self.camera.monitors[1]
                    shot = self.camera.grab(self.monitor)
                    image = Image.frombytes("RGB", shot.size, shot.rgb)
                    frame = VideoFrame.from_image(ImageOps.pad(image, (VIDEO_WIDTH, VIDEO_HEIGHT), color="black"))
                except Exception as exc:
                    self.stop()
                    raise MediaStreamError from exc
                frame.pts, frame.time_base = pts, time_base
                return frame

            def stop(self):
                super().stop()
                if self.camera is not None:
                    self.camera.close()
                    self.camera = None

        track = ScreenTrack()

        controller = None
        input_channel = None

        def release_input():
            if controller is not None:
                try:
                    controller.release()
                except Exception:
                    pass

        @pc.on("datachannel")
        def datachannel(channel):
            nonlocal input_channel
            if control_allowed is None or not control_allowed() or input_channel is not None or channel.label != "noah-screen-input":
                channel.close()
                return
            input_channel = channel

            @channel.on("message")
            def message(raw):
                try:
                    controller.handle(raw, track.monitor, allowed=control_allowed)
                except Exception:
                    release_input()
                    channel.close()

            channel.on("close", release_input)
            if controller is not None:
                channel.send("ready")
            else:
                channel.close()

        async def finish():
            release_input()
            track.stop()
            await pc.close()
            if self._active is pc:
                self._active = None

        async def watch():
            deadline = asyncio.get_running_loop().time() + 15
            try:
                while allowed() and track.readyState == "live" and pc.connectionState not in ("closed", "failed", "disconnected"):
                    if pc.connectionState != "connected" and asyncio.get_running_loop().time() > deadline:
                        break
                    if controller is not None:
                        controller.expire_hold()
                    await asyncio.sleep(.2)
            finally:
                await finish()

        try:
            if control_allowed is not None:
                controller = ScreenInput.create()
            await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
            tr = pc.getTransceivers()
            if len(tr) != 1 or tr[0].kind != "video" or (pc.sctp is not None) != (control_allowed is not None):
                raise ValueError("One video track only")
            pc.addTrack(track)
            await pc.setLocalDescription(await pc.createAnswer())
            sdp = pc.localDescription.sdp
            if turn:
                sdp = turn.relay_sdp(sdp, control=control_allowed is not None)
            asyncio.create_task(watch())
            return {"type": "answer", "sdp": sdp}
        except BaseException:
            await finish()
            raise
