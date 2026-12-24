import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest

from noah.remote.screen_rtc import ScreenRTC, lan_offer, screen_rtc_unavailable_reason


@pytest.mark.parametrize("platform,frozen,blocked", [("win32", True, True), ("win32", False, False),
                                                    ("linux", False, False)])
def test_screen_rtc_distribution_limit(monkeypatch, platform, frozen, blocked):
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", platform)
        patch.setattr(sys, "frozen", frozen, raising=False)
        reason = screen_rtc_unavailable_reason()
    assert bool(reason) is blocked


def test_ice_offer_is_pinned_to_lan_peer():
    sdp = ("m=video 9 UDP/TLS/RTP/SAVPF 96\r\n"
           "a=candidate:1 1 UDP 1 phone.local 50000 typ host\r\n"
           "a=candidate:2 1 UDP 1 192.168.4.90 50001 typ host\r\n")
    filtered = lan_offer(sdp, "192.168.4.2")
    assert "192.168.4.2 50000" in filtered
    assert "192.168.4.90" not in filtered
    with pytest.raises(ValueError):
        lan_offer(sdp, "203.0.113.5")


@pytest.fixture
def live_turn(request):
    if not request.param:
        yield None
        return
    node = shutil.which("node")
    module = os.environ.get("NOAH_TEST_TURN_MODULE")
    if not node or not module:
        pytest.skip("set NOAH_TEST_TURN_MODULE to the turn-server package entry point")
    from noah.remote.screen_turn import ScreenTurn

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        port = udp.getsockname()[1]
    turn = ScreenTurn("127.0.0.1", port, 54100, 54140, "noah-local-integration-test-only-turn-secret")
    phone_ice = turn.ice_server()
    config = {"auth": {"mechanism": "long-term", "realm": "noah.test", "secret": turn.secret},
              "relay": {"ip": turn.address, "externalIp": turn.address, "portRange": [turn.min_port, turn.max_port]},
              "allowLoopback": True, "allowedPeers": [turn.address], "deniedPeers": ["0.0.0.0/0", "::/0"]}
    script = """
const { createServer } = await import(process.argv[1]);
const turn = createServer(JSON.parse(process.argv[2]));
turn.on('listening', () => console.log('ready'));
turn.listen({host:'127.0.0.1', port:Number(process.argv[3])});
"""
    process = subprocess.Popen([node, "--input-type=module", "-e", script, module,
                                json.dumps(config), str(port)], stdout=subprocess.PIPE, text=True)
    try:
        import select
        assert select.select([process.stdout], [], [], 5)[0] and process.stdout.readline().strip() == "ready"
        yield turn, phone_ice
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize("control,live_turn", [(False, False), (True, False), (False, True), (True, True)], indirect=["live_turn"])
def test_receives_rtc_video_frames_and_revocation_stops_track(monkeypatch, control, live_turn):
    aiortc = pytest.importorskip("aiortc")
    pytest.importorskip("PIL.Image")

    class FakeMonitor:
        monitors = [None, {"width": 320, "height": 180, "left": 100, "top": 200}]
        count = 0

        def grab(self, monitor):
            self.count += 1
            return SimpleNamespace(size=(320, 180), rgb=bytes((self.count * 12 % 255, 20, 0)) * (320 * 180))

        def close(self):
            pass

    monkeypatch.setitem(sys.modules, "mss", SimpleNamespace(mss=FakeMonitor))
    server = ScreenRTC()
    consent = [True]
    events = []
    from noah.remote.screen_input import ScreenInput
    class FakeMouse:
        def press(self, button): events.append(("press", button, self.position))
        def release(self, button): events.append(("release", button))
    mouse = FakeMouse()
    keyboard = SimpleNamespace(type=lambda text: events.append(("text", text)))
    controller = ScreenInput(mouse, keyboard, SimpleNamespace(left="left"), None)
    input_backends = []

    def create_input(_cls):
        input_backends.append(controller)
        return controller

    monkeypatch.setattr(ScreenInput, "create", classmethod(create_input))

    async def run():
        turn, ice = live_turn or (None, None)
        pc = aiortc.RTCPeerConnection(aiortc.RTCConfiguration(
            iceServers=[aiortc.RTCIceServer(**ice)] if turn else [],
            bundlePolicy=aiortc.RTCBundlePolicy.MAX_BUNDLE,
            iceTransportPolicy=aiortc.RTCIceTransportPolicy.RELAY if turn else aiortc.RTCIceTransportPolicy.ALL,
        ))
        track_ready = asyncio.get_running_loop().create_future()
        pc.on("track", track_ready.set_result)
        try:
            pc.addTransceiver("video", direction="recvonly")
            ready = asyncio.get_running_loop().create_future()
            if control:
                channel = pc.createDataChannel("noah-screen-input")
                channel.on("message", ready.set_result)
            await pc.setLocalDescription(await pc.createOffer())
            sdp = pc.localDescription.sdp
            peer = next(line.split()[4] for line in sdp.splitlines()
                        if line.startswith("a=candidate:") and "." in line.split()[4])
            answer = await asyncio.to_thread(server.answer, sdp, peer, lambda: consent[0],
                                             (lambda: consent[0]) if control else None, turn=turn)
            if turn:
                assert "typ relay" in answer["sdp"] and "typ host" not in answer["sdp"]
            assert ("m=application " in answer["sdp"]) is control
            assert input_backends == ([controller] if control else [])
            await pc.setRemoteDescription(aiortc.RTCSessionDescription(**answer))
            track = await asyncio.wait_for(track_ready, 3)
            frames = [await asyncio.wait_for(track.recv(), 3) for _ in range(5)]
            assert all(frame.width == 960 and frame.height == 540 for frame in frames)
            assert frames[-1].pts > frames[0].pts
            if turn:
                pair = pc.getTransceivers()[0].receiver.transport.transport._connection._nominated[1]
                assert pair.local_candidate.type == pair.remote_candidate.type == "relay"
            assert frames[-1].to_image().getpixel((100, 100))[0] > frames[0].to_image().getpixel((100, 100))[0]
            if control:
                assert await asyncio.wait_for(ready, 3) == "ready"
                channel.send(json.dumps({"kind": "down", "x": .5, "y": .5}))
                channel.send(json.dumps({"kind": "text", "text": "hello"}))
                for _ in range(30):
                    if len(events) >= 2:
                        break
                    await asyncio.sleep(.03)
                assert events == [("press", "left", (260, 290)), ("text", "hello")]
            consent[0] = False
            if control:
                channel.send(json.dumps({"kind": "text", "text": "blocked"}))
            for _ in range(30):
                await asyncio.sleep(.1)
                if server._active is None:
                    break
            assert server._active is None
            if control:
                assert events[-1] == ("release", "left") and len(events) == 3
        finally:
            await pc.close()

    try:
        asyncio.run(run())
    finally:
        server.stop()


def test_mobile_page_inline_script_parses():
    import shutil
    import subprocess
    from noah.remote import _html_page

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js unavailable")
    script = _html_page("test-token", paired=True).split("<script>", 1)[1].split("</script>", 1)[0]
    subprocess.run([node, "--check"], input=script, text=True, check=True)


def test_control_scroll_shortcuts_and_drag_timeout(monkeypatch):
    from noah.remote import screen_input

    clock = [100.0]
    monkeypatch.setattr(screen_input.time, "monotonic", lambda: clock[0])
    actions = []
    mouse = SimpleNamespace(
        press=lambda b: actions.append(("mouse-down", b)),
        release=lambda b: actions.append(("mouse-up", b)),
        scroll=lambda x, y: actions.append(("scroll", x, y)),
    )
    keyboard = SimpleNamespace(
        press=lambda k: actions.append(("key-down", k)),
        release=lambda k: actions.append(("key-up", k)),
    )
    controller = screen_input.ScreenInput(mouse, keyboard, SimpleNamespace(left="left"),
                                          SimpleNamespace(ctrl="ctrl", cmd="cmd"))
    monitor = {"width": 1920, "height": 1080, "left": 0, "top": 0}

    def send(kind, **fields):
        controller.handle(json.dumps({"kind": kind, **fields}), monitor, allowed=lambda: True)

    send("down", x=.5, y=.5)
    clock[0] += 1.5
    send("keep_drag")
    clock[0] += 1
    controller.expire_hold()
    assert controller.held == "left"
    clock[0] += 1.1
    controller.expire_hold()
    assert controller.held is None
    send("scroll", steps=-3)
    send("scroll", steps=99)
    send("scroll", steps=True)
    send("shortcut", name="copy")
    send("shortcut", name="arbitrary")
    modifier = "cmd" if sys.platform == "darwin" else "ctrl"
    assert actions == [("mouse-down", "left"), ("mouse-up", "left"), ("scroll", 0, -3),
                       ("key-down", modifier), ("key-down", "c"), ("key-up", "c"), ("key-up", modifier)]

    def broken_press(key):
        if key == "c":
            raise OSError("input backend disconnected")

    keyboard.press = broken_press
    with pytest.raises(OSError):
        send("shortcut", name="copy")
    assert actions[-1] == ("key-up", modifier)
