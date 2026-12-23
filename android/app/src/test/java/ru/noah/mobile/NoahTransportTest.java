package ru.noah.mobile;

import org.junit.Test;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.Assert.*;

public class NoahTransportTest {

    @Test
    public void decodesQrPixelsWithZxingAndParsesSettings() throws Exception {
        String uri = "noah://connect?pair=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
                + "&lan=10.0.2.2%3A8800&relay=https%3A%2F%2Frelay.example.org&node=home";
        com.google.zxing.common.BitMatrix matrix = new com.google.zxing.qrcode.QRCodeWriter()
                .encode(uri, com.google.zxing.BarcodeFormat.QR_CODE, 360, 360);
        int width = matrix.getWidth(), height = matrix.getHeight();
        int[] pixels = new int[width * height];
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                pixels[y * width + x] = matrix.get(x, y) ? 0xff000000 : 0xffffffff;
            }
        }
        com.google.zxing.BinaryBitmap bitmap = new com.google.zxing.BinaryBitmap(
                new com.google.zxing.common.HybridBinarizer(new com.google.zxing.RGBLuminanceSource(width, height, pixels)));
        String scanned = new com.google.zxing.qrcode.QRCodeReader().decode(bitmap).getText();
        assertEquals(uri, scanned);
        NoahTransport.PairingQr config = NoahTransport.parsePairingQr(scanned);
        assertNotNull(config);
        assertEquals("10.0.2.2:8800", config.host);
        assertEquals("https://relay.example.org", config.relay);
        assertEquals("home", config.node);
    }

    @Test
    public void pairingParsesAutomaticRelayAndRejectsUnsafeTargets() {
        String qr = "noah://connect?pair=" + "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" + "&lan=192.168.1.5%3A8800";
        assertEquals("", NoahTransport.parsePairingQr(qr).relay);
        String config = "&relay=https%3A%2F%2Frelay.example.org&node=pc1&rk=key";
        NoahTransport.PairingQr parsed = NoahTransport.parsePairingQr(qr + config);
        assertNotNull(parsed);
        assertEquals("https://relay.example.org", parsed.relay);
        assertEquals("pc1", parsed.node);
        assertEquals("key", parsed.relayKey);
        assertNull(NoahTransport.parsePairingQr(qr + config.replace("https", "http")));
        assertNull(NoahTransport.parsePairingQr(qr + config + "&node=pc2"));
        assertNull(NoahTransport.parsePairingQr(qr + config.replace("example.org", "example.org%2Fpath")));
        assertNull(NoahTransport.parsePairingQr(qr + "&rk=key"));
    }

    @Test
    public void pairedWebViewOriginDoesNotAllowDowngradeOrDifferentEndpoint() {
        String origin = "https://relay.example.org";
        assertTrue(NoahTransport.sameOrigin(origin, "https://relay.example.org:443/path"));
        assertFalse(NoahTransport.sameOrigin(origin, "https://relay.example.org:444/path"));
        assertFalse(NoahTransport.sameOrigin(origin, "http://relay.example.org/path"));
        assertFalse(NoahTransport.sameOrigin(origin, "https://relay.example.org@other.example.org/"));
    }

    @Test
    public void normalizeBaseUrlHandlesLanHttpsIpv6AndWsSuffix() {
        assertEquals("http://192.168.1.5:8800",
                NoahTransport.normalizeBaseUrl("192.168.1.5", "http", 8800));
        assertEquals("http://192.168.1.5:9001",
                NoahTransport.normalizeBaseUrl("http://192.168.1.5:9001/", "http", 8800));
        assertEquals("https://relay.example.com",
                NoahTransport.normalizeBaseUrl("https://relay.example.com/ws/pc", "https", 8800));
        assertEquals("https://relay.example.com",
                NoahTransport.normalizeBaseUrl("wss://relay.example.com/ws/pc/", "https", 0));
        assertEquals("http://[::1]:8800",
                NoahTransport.normalizeBaseUrl("[::1]", "http", 8800));
        assertEquals("http://[::1]:9900",
                NoahTransport.normalizeBaseUrl("http://[::1]:9900", "http", 8800));
        assertEquals("", NoahTransport.normalizeBaseUrl("   ", "http", 8800));
    }

    @Test
    public void rejectsAmbiguousEndpointsBeforeConnecting() {
        for (String invalid : new String[] {"https://", "ftp://example.org", "https://user@relay.example",
                "https://relay.example?node=other", "https://relay.example#fragment",
                "http://127.0.0.1:99999", "http://127.0.0.1:0"}) {
            assertEquals(invalid, "", NoahTransport.normalizeBaseUrl(invalid, "https", 0));
        }
        assertEquals("https://relay.example/prefix",
                NoahTransport.normalizeBaseUrl("https://relay.example/prefix/", "https", 0));
    }

    @Test
    public void buildWebUrlIncludesAllAuthAndRoutingParams() throws Exception {
        String url = NoahTransport.buildWebUrl(
                "https://vps.example", "tok 1+2", "rk-7", "home-pc", "pixel-8");
        assertTrue(url.startsWith("https://vps.example/?token=tok+1%2B2"));
        assertTrue(url.contains("&relay_key=rk-7"));
        assertTrue(url.contains("&node=home-pc"));
        assertTrue(url.contains("&device_id=pixel-8"));

        String defUrl = NoahTransport.buildWebUrl("http://192.168.1.10:8800", "abc", "", "default", "");
        assertEquals("http://192.168.1.10:8800/?token=abc", defUrl);
    }

    @Test
    public void parseConnectConfigSupportsUriAndJson() {
        NoahTransport.ConnectConfig fromUri = NoahTransport.parseConnectConfig(
                "noah://connect?mode=auto&lan=192.168.1.15%3A8800&relay=https%3A%2F%2Fvps.net"
                        + "&token=tok123&relay_key=rk9&node=work-pc&device=pixel-8"
                        + "&tg_token=111%3AAAA&tg_chat=9999");
        assertNotNull(fromUri);
        assertEquals("auto", fromUri.mode);
        assertEquals("192.168.1.15:8800", fromUri.host);
        assertEquals("https://vps.net", fromUri.relayUrl);
        assertEquals("tok123", fromUri.token);
        assertEquals("rk9", fromUri.relayKey);
        assertEquals("work-pc", fromUri.nodeId);
        assertEquals("pixel-8", fromUri.deviceId);
        assertEquals("111:AAA", fromUri.tgToken);
        assertEquals("9999", fromUri.tgChatId);

        NoahTransport.ConnectConfig fromJson = NoahTransport.parseConnectConfig(
                "{\"lan\":\"10.0.2.2:8800\",\"token\":\"t1\",\"node_id\":\"pc2\",\"device_id\":\"emu\"}");
        assertNotNull(fromJson);
        assertEquals("10.0.2.2:8800", fromJson.host);
        assertEquals("t1", fromJson.token);
        assertEquals("pc2", fromJson.nodeId);
        assertEquals("emu", fromJson.deviceId);

        assertNull(NoahTransport.parseConnectConfig("random clipboard text"));
        assertNull(NoahTransport.parseConnectConfig("noah://connect"));
    }

    @Test
    public void pairingRequiresExactRouteAndIgnoresUriFragment() {
        assertNull(NoahTransport.parseConnectConfig("noah://connection?lan=10.0.2.2:8800"));
        assertNull(NoahTransport.parseConnectConfig("noah://connect/other?lan=10.0.2.2:8800"));
        NoahTransport.ConnectConfig cfg = NoahTransport.parseConnectConfig(
                "noah://connect?lan=10.0.2.2:8800&token=a%23b#&device=ignored");
        assertNotNull(cfg);
        assertEquals("a#b", cfg.token);
        assertEquals("", cfg.deviceId);
    }

    @Test
    public void pairingLinkRejectsRepeatedFieldsAndAliases() {
        assertNull(NoahTransport.parseConnectConfig(
                "noah://connect?lan=10.0.2.2:8800&token=first&%74oken=second"));
        assertNull(NoahTransport.parseConnectConfig(
                "noah://connect?lan=10.0.2.2:8800&host=other.local"));
        assertNull(NoahTransport.parseConnectConfig(
                "noah://connect?lan=10.0.2.2:8800&node=first&node_id=second"));
        assertNotNull(NoahTransport.parseConnectConfig(
                "noah://connect?host=10.0.2.2:8800&node_id=pc"));
    }

    @Test
    public void pairingLinkPreservesExplicitIpv6Port() {
        var cfg = NoahTransport.parseConnectConfig(
                "noah://connect?lan=%5B2001%3Adb8%3A%3A10%5D%3A9876&token=test");
        assertNotNull(cfg);
        assertEquals("http://[2001:db8::10]:9876",
                NoahTransport.normalizeBaseUrl(cfg.host, "http", 8800));
    }

    @Test
    public void probeStatusDetailedValidatesHeadersAndHttpErrorCodes() throws Exception {
        final AtomicReference<String> gotTok = new AtomicReference<>("");
        final AtomicReference<String> gotKey = new AtomicReference<>("");
        final AtomicReference<String> gotNode = new AtomicReference<>("");
        final AtomicReference<String> gotDev = new AtomicReference<>("");
        final AtomicBoolean running = new AtomicBoolean(true);

        final ServerSocket srv = new ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"));
        Thread serverThread = new Thread(new Runnable() {
            @Override
            public void run() {
                while (running.get() && !srv.isClosed()) {
                    try (Socket sock = srv.accept()) {
                        BufferedReader br = new BufferedReader(
                                new InputStreamReader(sock.getInputStream(), StandardCharsets.US_ASCII));
                        String reqLine = br.readLine();
                        if (reqLine == null) {
                            continue;
                        }
                        Map<String, String> headers = new HashMap<>();
                        String line;
                        while ((line = br.readLine()) != null && !line.isEmpty()) {
                            int col = line.indexOf(':');
                            if (col > 0) {
                                headers.put(
                                        line.substring(0, col).trim().toLowerCase(Locale.US),
                                        line.substring(col + 1).trim());
                            }
                        }
                        gotTok.set(headers.getOrDefault("x-noah-token", ""));
                        gotKey.set(headers.getOrDefault("x-relay-key", ""));
                        gotNode.set(headers.getOrDefault("x-noah-node", ""));
                        gotDev.set(headers.getOrDefault("x-noah-device-id", ""));

                        int code = 200;
                        String reason = "OK";
                        String body = "{\"ok\":true}";
                        String extraHeader = "";
                        if (!"good-tok".equals(gotTok.get())) {
                            code = 401;
                            reason = "Unauthorized";
                            body = "{\"ok\":false,\"error\":\"bad token\"}";
                        } else if ("blocked-dev".equals(gotDev.get())) {
                            code = 403;
                            reason = "Forbidden";
                            body = "{\"ok\":false,\"error\":\"untrusted device\"}";
                        } else if ("redirect-pc".equals(gotNode.get())) {
                            code = 302;
                            reason = "Found";
                            extraHeader = "Location: /api/status\r\n";
                        } else if ("html-pc".equals(gotNode.get())) {
                            body = "<html>Login</html>";
                        } else if ("string-ok-pc".equals(gotNode.get())) {
                            body = "{\"ok\":\"true\"}";
                        } else if ("offline-pc".equals(gotNode.get())) {
                            code = 503;
                            reason = "Service Unavailable";
                            body = "{\"ok\":false,\"error\":\"pc offline\"}";
                        }
                        byte[] payload = body.getBytes(StandardCharsets.UTF_8);
                        String head = "HTTP/1.1 " + code + " " + reason + "\r\n"
                                + "Content-Type: application/json\r\n"
                                + "Content-Length: " + payload.length + "\r\n"
                                + extraHeader
                                + "Connection: close\r\n\r\n";
                        OutputStream os = sock.getOutputStream();
                        os.write(head.getBytes(StandardCharsets.US_ASCII));
                        os.write(payload);
                        os.flush();
                    } catch (IOException ignored) {
                    }
                }
            }
        });
        serverThread.setDaemon(true);
        serverThread.start();

        try {
            String base = "http://127.0.0.1:" + srv.getLocalPort();

            NoahTransport.ProbeResult ok = NoahTransport.probeStatusDetailed(
                    base, "good-tok", "rk-1", "home-pc", "pixel-8", 2000);
            assertTrue(ok.ok);
            assertEquals(200, ok.statusCode);
            assertEquals("good-tok", gotTok.get());
            assertEquals("rk-1", gotKey.get());
            assertEquals("home-pc", gotNode.get());
            assertEquals("pixel-8", gotDev.get());

            NoahTransport.ProbeResult badTok = NoahTransport.probeStatusDetailed(
                    base, "wrong", "rk-1", "home-pc", "pixel-8", 2000);
            assertFalse(badTok.ok);
            assertEquals(401, badTok.statusCode);

            NoahTransport.ProbeResult forbidden = NoahTransport.probeStatusDetailed(
                    base, "good-tok", "rk-1", "home-pc", "blocked-dev", 2000);
            assertFalse(forbidden.ok);
            assertEquals(403, forbidden.statusCode);

            NoahTransport.ProbeResult offline = NoahTransport.probeStatusDetailed(
                    base, "good-tok", "rk-1", "offline-pc", "pixel-8", 2000);
            assertFalse(offline.ok);
            assertEquals(503, offline.statusCode);

            NoahTransport.ProbeResult redirect = NoahTransport.probeStatusDetailed(
                    base, "good-tok", "rk-1", "redirect-pc", "pixel-8", 2000);
            assertFalse(redirect.ok);
            assertEquals(302, redirect.statusCode);
            assertEquals("redirect-pc", gotNode.get());

            NoahTransport.ProbeResult html = NoahTransport.probeStatusDetailed(
                    base, "good-tok", "rk-1", "html-pc", "pixel-8", 2000);
            assertFalse(html.ok);
            assertEquals(200, html.statusCode);

            NoahTransport.ProbeResult stringOk = NoahTransport.probeStatusDetailed(
                    base, "good-tok", "rk-1", "string-ok-pc", "pixel-8", 2000);
            assertFalse(stringOk.ok);
            assertEquals(200, stringOk.statusCode);
        } finally {
            running.set(false);
            try {
                srv.close();
            } catch (IOException ignored) {
            }
            serverThread.join(1000);
        }
    }

    @Test
    public void parseTelegramUpdatesExtractsTextPhotoDocumentAndFiltersChat() {
        String json = "{"
                + "\"ok\":true,"
                + "\"result\":["
                + "  {\"update_id\":10,\"message\":{\"chat\":{\"id\":999},\"from\":{\"is_bot\":true,\"first_name\":\"Noah\"},\"text\":\"ignored other chat\"}},"
                + "  {\"update_id\":11,\"message\":{\"chat\":{\"id\":12345},\"from\":{\"is_bot\":true,\"first_name\":\"Noah\"},\"text\":\"Готово!\"}},"
                + "  {\"update_id\":12,\"message\":{\"chat\":{\"id\":12345},\"from\":{\"is_bot\":true,\"first_name\":\"Noah\"},\"photo\":[{\"file_id\":\"p1\"}],\"caption\":\"Снимок экрана\"}},"
                + "  {\"update_id\":13,\"message\":{\"chat\":{\"id\":12345},\"from\":{\"is_bot\":true,\"first_name\":\"Noah\"},\"document\":{\"file_name\":\"report.md\"}}}"
                + "]}";
        NoahTransport.TgResult res = NoahTransport.parseTelegramUpdatesJson(json, "12345", 0L, 200);
        assertTrue(res.ok);
        assertEquals(14L, res.nextOffset);
        assertEquals(3, res.messages.size());
        assertEquals("Готово!", res.messages.get(0).text);
        assertEquals("photo", res.messages.get(1).mediaKind);
        assertTrue(res.messages.get(1).text.contains("Снимок экрана"));
        assertEquals("document", res.messages.get(2).mediaKind);
        assertTrue(res.messages.get(2).text.contains("report.md"));
    }
}
