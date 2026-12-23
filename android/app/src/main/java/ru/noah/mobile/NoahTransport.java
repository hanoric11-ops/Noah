package ru.noah.mobile;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URL;
import java.net.URLDecoder;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.Set;
import java.util.List;
import java.util.Locale;

/**
 * Сетевой транспорт NoahMobile без сторонних зависимостей (Android SDK stdlib):
 *  • нормализация адресов LAN/VPS и импорт конфигурации (noah://connect / JSON);
 *  • проверка доступности LAN и VPS-релея с диагностикой HTTP-кода (401/403/503);
 *  • сборка URL с токеном, X-Relay-Key, node_id и device_id;
 *  • резервный канал Telegram Bot API (текст, фото, документы, голос, sendDocument).
 */
final class NoahTransport {

    static final class ProbeResult {
        final boolean ok;
        final int statusCode;
        final String detail;

        ProbeResult(boolean ok, int statusCode, String detail) {
            this.ok = ok;
            this.statusCode = statusCode;
            this.detail = detail == null ? "" : detail;
        }
    }

    static final class ConnectConfig {
        final String mode;
        final String host;
        final String relayUrl;
        final String token;
        final String relayKey;
        final String nodeId;
        final String deviceId;
        final String tgToken;
        final String tgChatId;

        ConnectConfig(
                String mode, String host, String relayUrl, String token,
                String relayKey, String nodeId, String deviceId,
                String tgToken, String tgChatId) {
            this.mode = mode == null ? "" : mode.trim();
            this.host = host == null ? "" : host.trim();
            this.relayUrl = relayUrl == null ? "" : relayUrl.trim();
            this.token = token == null ? "" : token.trim();
            this.relayKey = relayKey == null ? "" : relayKey.trim();
            this.nodeId = nodeId == null ? "" : nodeId.trim();
            this.deviceId = deviceId == null ? "" : deviceId.trim();
            this.tgToken = tgToken == null ? "" : tgToken.trim();
            this.tgChatId = tgChatId == null ? "" : tgChatId.trim();
        }

        boolean hasAnyEndpoint() {
            return !host.isEmpty() || !relayUrl.isEmpty() || !tgToken.isEmpty();
        }
    }

    static final class TgMessage {
        final long updateId;
        final String sender;
        final String text;
        final boolean fromBot;
        final String mediaKind;
        final String mediaName;

        TgMessage(long updateId, String sender, String text, boolean fromBot) {
            this(updateId, sender, text, fromBot, "", "");
        }

        TgMessage(long updateId, String sender, String text, boolean fromBot,
                  String mediaKind, String mediaName) {
            this.updateId = updateId;
            this.sender = sender;
            this.text = text;
            this.fromBot = fromBot;
            this.mediaKind = mediaKind == null ? "" : mediaKind;
            this.mediaName = mediaName == null ? "" : mediaName;
        }
    }

    static final class TgResult {
        final boolean ok;
        final String detail;
        final long nextOffset;
        final List<TgMessage> messages;

        TgResult(boolean ok, String detail, long nextOffset, List<TgMessage> messages) {
            this.ok = ok;
            this.detail = detail;
            this.nextOffset = nextOffset;
            this.messages = messages;
        }
    }

    private NoahTransport() {
    }

    static String normalizeBaseUrl(String raw, String defaultScheme, int defaultPort) {
        String s = raw == null ? "" : raw.trim();
        if (s.isEmpty()) {
            return "";
        }
        String low = s.toLowerCase(Locale.US);
        boolean hadExplicitHttps = low.startsWith("https://") || low.startsWith("wss://");
        if (!low.startsWith("http://") && !low.startsWith("https://")) {
            if (low.startsWith("wss://")) {
                s = "https://" + s.substring(6);
            } else if (low.startsWith("ws://")) {
                s = "http://" + s.substring(5);
            } else {
                if (s.contains("://")) {
                    return "";
                }
                s = defaultScheme + "://" + s;
                hadExplicitHttps = "https".equalsIgnoreCase(defaultScheme);
            }
        }
        while (s.endsWith("/")) {
            s = s.substring(0, s.length() - 1);
        }
        if (s.endsWith("/ws/pc")) {
            s = s.substring(0, s.length() - 6);
        }
        if (defaultPort > 0 && !hadExplicitHttps) {
            int schemeIdx = s.indexOf("://");
            String rest = schemeIdx >= 0 ? s.substring(schemeIdx + 3) : s;
            int slashIdx = rest.indexOf('/');
            String hostPort = slashIdx >= 0 ? rest.substring(0, slashIdx) : rest;
            boolean hasPort;
            if (hostPort.startsWith("[")) {
                int closeBracket = hostPort.indexOf(']');
                hasPort = closeBracket >= 0 && hostPort.indexOf(':', closeBracket) > closeBracket;
            } else {
                hasPort = hostPort.contains(":");
            }
            if (!hasPort && !hostPort.isEmpty()) {
                String tail = slashIdx >= 0 ? rest.substring(slashIdx) : "";
                s = (schemeIdx >= 0 ? s.substring(0, schemeIdx + 3) : "") + hostPort + ":" + defaultPort + tail;
            }
        }
        try {
            URI endpoint = new URI(s);
            String scheme = endpoint.getScheme();
            if ((!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))
                    || endpoint.getHost() == null || endpoint.getRawUserInfo() != null
                    || endpoint.getRawQuery() != null || endpoint.getRawFragment() != null
                    || endpoint.getPort() == 0 || endpoint.getPort() > 65535) {
                return "";
            }
            return s;
        } catch (java.net.URISyntaxException e) {
            return "";
        }
    }

    static boolean probeStatus(String baseUrl, String token, String relayKey, String nodeId, int timeoutMs) {
        return probeStatusDetailed(baseUrl, token, relayKey, nodeId, "", timeoutMs).ok;
    }

    static ProbeResult probeStatusDetailed(
            String baseUrl, String token, String relayKey,
            String nodeId, String deviceId, int timeoutMs) {
        if (baseUrl == null || baseUrl.isEmpty()) {
            return new ProbeResult(false, 0, "Пустой адрес");
        }
        HttpURLConnection conn = null;
        try {
            String target = baseUrl + "/api/status";
            if (nodeId != null && !nodeId.isEmpty() && !"default".equals(nodeId)) {
                target += "?node=" + URLEncoder.encode(nodeId, "UTF-8");
            }
            conn = (HttpURLConnection) new URL(target).openConnection();
            conn.setRequestMethod("GET");
            // A status probe must authenticate to the configured endpoint only.
            conn.setInstanceFollowRedirects(false);
            conn.setConnectTimeout(timeoutMs);
            conn.setReadTimeout(timeoutMs);
            if (token != null && !token.isEmpty()) {
                conn.setRequestProperty("X-Noah-Token", token);
            }
            if (relayKey != null && !relayKey.isEmpty()) {
                conn.setRequestProperty("X-Relay-Key", relayKey);
            }
            if (nodeId != null && !nodeId.isEmpty() && !"default".equals(nodeId)) {
                conn.setRequestProperty("X-Noah-Node", nodeId);
            }
            if (deviceId != null && !deviceId.isEmpty()) {
                conn.setRequestProperty("X-Noah-Device-Id", deviceId);
            }
            int code = conn.getResponseCode();
            InputStream is = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
            String body = readStream(is);
            JSONObject obj = null;
            try {
                obj = new JSONObject(body);
            } catch (Exception ignored) {
            }
            if (code != 200) {
                String err = obj != null ? obj.optString("error", "") : "";
                return new ProbeResult(false, code, err.isEmpty() ? ("HTTP " + code) : err);
            }
            boolean ok = obj != null && Boolean.TRUE.equals(obj.opt("ok"));
            return new ProbeResult(ok, code, ok ? "OK" : "Некорректный ответ /api/status");
        } catch (Exception e) {
            return new ProbeResult(false, 0, e.getClass().getSimpleName() + ": " + e.getMessage());
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    static String buildWebUrl(String baseUrl, String token, String relayKey, String nodeId) throws Exception {
        return buildWebUrl(baseUrl, token, relayKey, nodeId, "");
    }

    static String buildWebUrl(
            String baseUrl, String token, String relayKey,
            String nodeId, String deviceId) throws Exception {
        StringBuilder sb = new StringBuilder(baseUrl);
        sb.append("/?token=").append(URLEncoder.encode(token == null ? "" : token, "UTF-8"));
        if (relayKey != null && !relayKey.isEmpty()) {
            sb.append("&relay_key=").append(URLEncoder.encode(relayKey, "UTF-8"));
        }
        if (nodeId != null && !nodeId.isEmpty() && !"default".equals(nodeId)) {
            sb.append("&node=").append(URLEncoder.encode(nodeId, "UTF-8"));
        }
        if (deviceId != null && !deviceId.isEmpty()) {
            sb.append("&device_id=").append(URLEncoder.encode(deviceId, "UTF-8"));
        }
        return sb.toString();
    }

    static final class PairingQr {
        final String host;
        final String code;
        final String relay, node, relayKey;

        PairingQr(String host, String code, String relay, String node, String relayKey) {
            this.host = host;
            this.code = code;
            this.relay = relay;
            this.node = node;
            this.relayKey = relayKey;
        }
    }

    static boolean sameOrigin(String expected, String target) {
        try {
            URI a = new URI(expected), b = new URI(target);
            String scheme = a.getScheme();
            if (!("https".equals(scheme) || "http".equals(scheme))
                    || !scheme.equalsIgnoreCase(b.getScheme()) || a.getHost() == null
                    || !a.getHost().equalsIgnoreCase(b.getHost()) || b.getUserInfo() != null) return false;
            int defaultPort = "https".equals(scheme) ? 443 : 80;
            return (a.getPort() == -1 ? defaultPort : a.getPort())
                    == (b.getPort() == -1 ? defaultPort : b.getPort());
        } catch (java.net.URISyntaxException e) {
            return false;
        }
    }

    static PairingQr parsePairingQr(String raw) {
        if (raw == null || raw.length() > 1024) return null;
        try {
            URI uri = new URI(raw.trim());
            if (!"noah".equals(uri.getScheme()) || !"connect".equals(uri.getAuthority())
                    || !"".equals(uri.getPath()) || uri.getFragment() != null || uri.getRawQuery() == null) return null;
            String code = null, host = null, relay = null, node = null, relayKey = null;
            for (String param : uri.getRawQuery().split("&")) {
                String[] parts = param.split("=", 2);
                if (parts.length != 2) return null;
                if ("pair".equals(parts[0]) && code == null) code = parts[1];
                else if ("lan".equals(parts[0]) && host == null) host = URLDecoder.decode(parts[1], "UTF-8");
                else if ("relay".equals(parts[0]) && relay == null) relay = URLDecoder.decode(parts[1], "UTF-8");
                else if ("node".equals(parts[0]) && node == null) node = URLDecoder.decode(parts[1], "UTF-8");
                else if ("rk".equals(parts[0]) && relayKey == null) relayKey = URLDecoder.decode(parts[1], "UTF-8");
                else return null;
            }
            if (relay != null) {
                URI endpoint = new URI(relay);
                if (!"https".equals(endpoint.getScheme()) || endpoint.getHost() == null
                        || endpoint.getPort() == 0 || endpoint.getPort() > 65535
                        || endpoint.getUserInfo() != null || endpoint.getFragment() != null
                        || endpoint.getQuery() != null || !"".equals(endpoint.getPath())
                        || node == null || node.isEmpty() || node.length() > 128) return null;
                if (relayKey != null && relayKey.chars().anyMatch(c -> c < 33 || c > 126)) return null;
            } else if (node != null || relayKey != null) return null;
            if (code == null || !code.matches("[A-Za-z0-9_-]{43}") || host == null
                    || !host.matches("(?:[0-9]{1,3}\\.){3}[0-9]{1,3}:[0-9]{1,5}")) return null;
            String[] address = host.split(":");
            String[] octets = address[0].split("\\.");
            int[] ip = new int[4];
            for (int i = 0; i < 4; i++) {
                ip[i] = Integer.parseInt(octets[i]);
                if (ip[i] > 255 || !Integer.toString(ip[i]).equals(octets[i])) return null;
            }
            int port = Integer.parseInt(address[1]);
            if (port < 1 || port > 65535 || !(ip[0] == 10 || (ip[0] == 172 && ip[1] >= 16 && ip[1] <= 31)
                    || (ip[0] == 192 && ip[1] == 168))) return null;
            return new PairingQr(address[0] + ":" + port, code, relay == null ? "" : relay,
                    node == null ? "default" : node, relayKey == null ? "" : relayKey);
        } catch (Exception invalid) {
            return null;
        }
    }

    static String exchangePairingQr(PairingQr qr) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL("http://" + qr.host
                + "/api/mobile-pairing/exchange").openConnection(java.net.Proxy.NO_PROXY);
        try {
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(5000);
            connection.setRequestMethod("POST");
            connection.setRequestProperty("Content-Type", "application/json");
            connection.setDoOutput(true);
            byte[] body = new JSONObject().put("code", qr.code).toString().getBytes(StandardCharsets.UTF_8);
            connection.setFixedLengthStreamingMode(body.length);
            try (java.io.OutputStream out = connection.getOutputStream()) { out.write(body); }
            if (connection.getResponseCode() != 200) throw new java.io.IOException("Код не принят ПК.");
            try (InputStream in = connection.getInputStream(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buf = new byte[512];
                int n;
                while ((n = in.read(buf)) != -1) {
                    if (out.size() + n > 2048) throw new java.io.IOException("Неверный ответ ПК.");
                    out.write(buf, 0, n);
                }
                JSONObject result = new JSONObject(out.toString("UTF-8"));
                String token = result.optString("token", "");
                if (!result.optBoolean("ok") || !token.matches("nm_[A-Za-z0-9_-]{43}"))
                    throw new java.io.IOException("Неверный ответ ПК.");
                return token;
            }
        } finally {
            connection.disconnect();
        }
    }

    static ConnectConfig parseConnectConfig(String rawText) {
        if (rawText == null) {
            return null;
        }
        String s = rawText.trim();
        if (s.isEmpty()) {
            return null;
        }
        try {
            if (s.startsWith("{")) {
                JSONObject obj = new JSONObject(s);
                String mode = obj.optString("mode", "");
                String host = obj.optString("host", obj.optString("lan", ""));
                String relay = obj.optString("relay_url", obj.optString("relay", ""));
                String tok = obj.optString("token", "");
                String rkey = obj.optString("relay_key", "");
                String node = obj.optString("node_id", obj.optString("node", ""));
                String dev = obj.optString("device_id", obj.optString("device", ""));
                String tgTok = obj.optString("tg_token", "");
                String tgChat = obj.optString("tg_chat_id", obj.optString("tg_chat", ""));
                ConnectConfig cfg = new ConnectConfig(mode, host, relay, tok, rkey, node, dev, tgTok, tgChat);
                return cfg.hasAnyEndpoint() ? cfg : null;
            }
            if (s.toLowerCase(Locale.US).startsWith("noah://connect?")) {
                int qIdx = s.indexOf('?');
                if (qIdx < 0) {
                    return null;
                }
                int fragment = s.indexOf('#', qIdx + 1);
                String query = s.substring(qIdx + 1, fragment < 0 ? s.length() : fragment);
                String mode = "", host = "", relay = "", tok = "", rkey = "",
                        node = "", dev = "", tgTok = "", tgChat = "";
                Set<String> seen = new HashSet<>();
                for (String pair : query.split("&")) {
                    if (pair.isEmpty()) {
                        continue;
                    }
                    int eq = pair.indexOf('=');
                    String k = URLDecoder.decode(eq >= 0 ? pair.substring(0, eq) : pair, "UTF-8");
                    String v = eq >= 0 ? URLDecoder.decode(pair.substring(eq + 1), "UTF-8") : "";
                    String field = switch (k) {
                        case "host" -> "lan";
                        case "relay_url" -> "relay";
                        case "node_id" -> "node";
                        case "device_id" -> "device";
                        case "tg_chat_id" -> "tg_chat";
                        default -> k;
                    };
                    if ("pair".equals(field) || !seen.add(field)) {
                        return null;
                    }
                    switch (field) {
                        case "mode":
                            mode = v;
                            break;
                        case "lan":
                            host = v;
                            break;
                        case "relay":
                            relay = v;
                            break;
                        case "token":
                            tok = v;
                            break;
                        case "relay_key":
                            rkey = v;
                            break;
                        case "node":
                            node = v;
                            break;
                        case "device":
                            dev = v;
                            break;
                        case "tg_token":
                            tgTok = v;
                            break;
                        case "tg_chat":
                            tgChat = v;
                            break;
                        default:
                            break;
                    }
                }
                ConnectConfig cfg = new ConnectConfig(mode, host, relay, tok, rkey, node, dev, tgTok, tgChat);
                return cfg.hasAnyEndpoint() ? cfg : null;
            }
        } catch (Exception ignored) {
        }
        return null;
    }

    static TgResult sendTelegramText(String botToken, String chatId, String text) {
        HttpURLConnection conn = null;
        try {
            URL u = new URL("https://api.telegram.org/bot" + botToken.trim() + "/sendMessage");
            conn = (HttpURLConnection) u.openConnection();
            conn.setRequestMethod("POST");
            conn.setConnectTimeout(8000);
            conn.setReadTimeout(12000);
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");

            JSONObject payload = new JSONObject();
            payload.put("chat_id", chatId.trim());
            payload.put("text", text);
            byte[] bytes = payload.toString().getBytes(StandardCharsets.UTF_8);
            try (DataOutputStream os = new DataOutputStream(conn.getOutputStream())) {
                os.write(bytes);
            }
            int code = conn.getResponseCode();
            InputStream is = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
            String resp = readStream(is);
            JSONObject obj = new JSONObject(resp);
            boolean ok = obj.optBoolean("ok", false);
            return new TgResult(ok, ok ? "Отправлено" : obj.optString("description", "HTTP " + code),
                    0L, new ArrayList<TgMessage>());
        } catch (Exception e) {
            return new TgResult(false, e.getMessage(), 0L, new ArrayList<TgMessage>());
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    static TgResult pollTelegramUpdates(String botToken, String targetChatId, long offset) {
        HttpURLConnection conn = null;
        try {
            String urlStr = "https://api.telegram.org/bot" + botToken.trim()
                    + "/getUpdates?limit=15&timeout=1"
                    + (offset > 0 ? "&offset=" + offset : "");
            conn = (HttpURLConnection) new URL(urlStr).openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(7000);
            conn.setReadTimeout(10000);
            int code = conn.getResponseCode();
            InputStream is = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
            return parseTelegramUpdatesJson(readStream(is), targetChatId, offset, code);
        } catch (Exception e) {
            return new TgResult(false, e.getMessage(), offset, new ArrayList<TgMessage>());
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    static TgResult parseTelegramUpdatesJson(String rawJson, String targetChatId, long offset, int httpCode) {
        List<TgMessage> list = new ArrayList<>();
        long next = offset;
        try {
            JSONObject obj = new JSONObject(rawJson == null ? "{}" : rawJson);
            if (!obj.optBoolean("ok", false)) {
                return new TgResult(false, obj.optString("description", "HTTP " + httpCode), next, list);
            }
            JSONArray arr = obj.optJSONArray("result");
            if (arr != null) {
                for (int i = 0; i < arr.length(); i++) {
                    JSONObject upd = arr.optJSONObject(i);
                    if (upd == null) {
                        continue;
                    }
                    long uid = upd.optLong("update_id", 0L);
                    if (uid >= next) {
                        next = uid + 1;
                    }
                    JSONObject msg = upd.optJSONObject("message");
                    if (msg == null) {
                        continue;
                    }
                    JSONObject chat = msg.optJSONObject("chat");
                    String cid = chat != null ? String.valueOf(chat.opt("id")) : "";
                    if (targetChatId != null && !targetChatId.isEmpty() && !targetChatId.equals(cid)) {
                        continue;
                    }
                    JSONObject from = msg.optJSONObject("from");
                    boolean isBot = from != null && from.optBoolean("is_bot", false);
                    String who = from != null
                            ? from.optString("first_name", from.optString("username", "User"))
                            : "User";
                    String txt = msg.optString("text", msg.optString("caption", ""));
                    String mediaKind = "";
                    String mediaName = "";
                    if (msg.has("document")) {
                        mediaKind = "document";
                        JSONObject doc = msg.optJSONObject("document");
                        mediaName = doc != null ? doc.optString("file_name", "document") : "document";
                    } else if (msg.has("photo")) {
                        mediaKind = "photo";
                        mediaName = "screenshot.jpg";
                    } else if (msg.has("voice")) {
                        mediaKind = "voice";
                        mediaName = "voice.ogg";
                    } else if (msg.has("audio")) {
                        mediaKind = "audio";
                        JSONObject au = msg.optJSONObject("audio");
                        mediaName = au != null ? au.optString("file_name", "audio.mp3") : "audio.mp3";
                    }
                    if (txt.isEmpty() && !mediaKind.isEmpty()) {
                        txt = "[" + mediaKind + ": " + mediaName + "]";
                    } else if (!txt.isEmpty() && !mediaKind.isEmpty()) {
                        txt = "[" + mediaKind + ": " + mediaName + "] " + txt;
                    }
                    if (!txt.isEmpty()) {
                        list.add(new TgMessage(uid, who, txt, isBot, mediaKind, mediaName));
                    }
                }
            }
            return new TgResult(true, "", next, list);
        } catch (Exception e) {
            return new TgResult(false, e.getMessage(), next, list);
        }
    }

    static TgResult sendTelegramDocument(
            String botToken, String chatId, String fileName, byte[] data, String caption) {
        HttpURLConnection conn = null;
        String boundary = "NoahBoundary" + System.currentTimeMillis();
        try {
            URL u = new URL("https://api.telegram.org/bot" + botToken.trim() + "/sendDocument");
            conn = (HttpURLConnection) u.openConnection();
            conn.setRequestMethod("POST");
            conn.setConnectTimeout(12000);
            conn.setReadTimeout(45000);
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + boundary);

            try (DataOutputStream out = new DataOutputStream(conn.getOutputStream())) {
                writeFormField(out, boundary, "chat_id", chatId.trim());
                if (caption != null && !caption.isEmpty()) {
                    writeFormField(out, boundary, "caption", caption);
                }
                out.writeBytes("--" + boundary + "\r\n");
                out.write(("Content-Disposition: form-data; name=\"document\"; filename=\""
                        + fileName.replace("\"", "_") + "\"\r\n").getBytes(StandardCharsets.UTF_8));
                out.writeBytes("Content-Type: application/octet-stream\r\n\r\n");
                out.write(data);
                out.writeBytes("\r\n--" + boundary + "--\r\n");
                out.flush();
            }
            int code = conn.getResponseCode();
            InputStream is = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
            JSONObject obj = new JSONObject(readStream(is));
            boolean ok = obj.optBoolean("ok", false);
            return new TgResult(ok, ok ? "Файл отправлен в Telegram (Ной примет в PairDrop)"
                    : obj.optString("description", "HTTP " + code), 0L, new ArrayList<TgMessage>());
        } catch (Exception e) {
            return new TgResult(false, e.getMessage(), 0L, new ArrayList<TgMessage>());
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    private static void writeFormField(DataOutputStream out, String boundary, String name, String val)
            throws Exception {
        out.writeBytes("--" + boundary + "\r\n");
        out.writeBytes("Content-Disposition: form-data; name=\"" + name + "\"\r\n\r\n");
        out.write(val.getBytes(StandardCharsets.UTF_8));
        out.writeBytes("\r\n");
    }

    private static String readStream(InputStream is) throws Exception {
        if (is == null) {
            return "{}";
        }
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        try (BufferedReader br = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8))) {
            String line;
            while ((line = br.readLine()) != null) {
                bos.write(line.getBytes(StandardCharsets.UTF_8));
                bos.write('\n');
            }
        }
        return bos.toString("UTF-8");
    }
}
