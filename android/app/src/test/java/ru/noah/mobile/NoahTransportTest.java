package ru.noah.mobile;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;

import org.junit.Test;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.Assert.*;

public class NoahTransportTest {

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
    public void probeStatusDetailedValidatesHeadersAndHttpErrorCodes() throws Exception {
        final AtomicReference<String> gotTok = new AtomicReference<>("");
        final AtomicReference<String> gotKey = new AtomicReference<>("");
        final AtomicReference<String> gotNode = new AtomicReference<>("");
        final AtomicReference<String> gotDev = new AtomicReference<>("");

        HttpServer srv = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        srv.createContext("/api/status", new HttpHandler() {
            @Override
            public void handle(HttpExchange ex) throws IOException {
                gotTok.set(ex.getRequestHeaders().getFirst("X-Noah-Token"));
                gotKey.set(ex.getRequestHeaders().getFirst("X-Relay-Key"));
                gotNode.set(ex.getRequestHeaders().getFirst("X-Noah-Node"));
                gotDev.set(ex.getRequestHeaders().getFirst("X-Noah-Device-Id"));

                int code = 200;
                String body = "{\"ok\":true}";
                if (!"good-tok".equals(gotTok.get())) {
                    code = 401;
                    body = "{\"ok\":false,\"error\":\"bad token\"}";
                } else if ("blocked-dev".equals(gotDev.get())) {
                    code = 403;
                    body = "{\"ok\":false,\"error\":\"untrusted device\"}";
                } else if ("offline-pc".equals(gotNode.get())) {
                    code = 503;
                    body = "{\"ok\":false,\"error\":\"pc offline\"}";
                }
                byte[] out = body.getBytes(StandardCharsets.UTF_8);
                ex.sendResponseHeaders(code, out.length);
                try (OutputStream os = ex.getResponseBody()) {
                    os.write(out);
                }
            }
        });
        srv.start();
        try {
            String base = "http://127.0.0.1:" + srv.getAddress().getPort();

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
        } finally {
            srv.stop(0);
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
