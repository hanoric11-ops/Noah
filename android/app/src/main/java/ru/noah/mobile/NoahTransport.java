package ru.noah.mobile;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Сетевой транспорт NoahMobile без сторонних зависимостей (Android SDK stdlib):
 *  • проверка доступности LAN и VPS-релея;
 *  • сборка URL с токеном и опциональным X-Relay-Key;
 *  • резервный канал Telegram Bot API (сообщения, обновления, sendDocument).
 */
final class NoahTransport {

    static final class TgMessage {
        final long updateId;
        final String sender;
        final String text;
        final boolean fromBot;

        TgMessage(long updateId, String sender, String text, boolean fromBot) {
            this.updateId = updateId;
            this.sender = sender;
            this.text = text;
            this.fromBot = fromBot;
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
        while (s.endsWith("/")) {
            s = s.substring(0, s.length() - 1);
        }
        String low = s.toLowerCase(Locale.US);
        if (!low.startsWith("http://") && !low.startsWith("https://")) {
            if (low.startsWith("wss://")) {
                s = "https://" + s.substring(6);
            } else if (low.startsWith("ws://")) {
                s = "http://" + s.substring(5);
            } else {
                s = defaultScheme + "://" + s;
            }
        }
        if (s.endsWith("/ws/pc")) {
            s = s.substring(0, s.length() - 6);
        }
        if (defaultPort > 0) {
            int schemeIdx = s.indexOf("://");
            String rest = schemeIdx >= 0 ? s.substring(schemeIdx + 3) : s;
            int slashIdx = rest.indexOf('/');
            String hostPort = slashIdx >= 0 ? rest.substring(0, slashIdx) : rest;
            if (!hostPort.contains(":")) {
                String tail = slashIdx >= 0 ? rest.substring(slashIdx) : "";
                s = s.substring(0, schemeIdx + 3) + hostPort + ":" + defaultPort + tail;
            }
        }
        return s;
    }

    static boolean probeStatus(String baseUrl, String token, String relayKey, String nodeId, int timeoutMs) {
        if (baseUrl == null || baseUrl.isEmpty()) {
            return false;
        }
        HttpURLConnection conn = null;
        try {
            String target = baseUrl + "/api/status";
            if (nodeId != null && !nodeId.isEmpty() && !"default".equals(nodeId)) {
                target += "?node=" + URLEncoder.encode(nodeId, "UTF-8");
            }
            conn = (HttpURLConnection) new URL(target).openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(timeoutMs);
            conn.setReadTimeout(timeoutMs);
            if (token != null && !token.isEmpty()) {
                conn.setRequestProperty("X-Noah-Token", token);
            }
            if (relayKey != null && !relayKey.isEmpty()) {
                conn.setRequestProperty("X-Relay-Key", relayKey);
            }
            int code = conn.getResponseCode();
            if (code != 200) {
                return false;
            }
            String body = readStream(conn.getInputStream());
            JSONObject obj = new JSONObject(body);
            return obj.optBoolean("ok", false);
        } catch (Exception ignored) {
            return false;
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    static String buildWebUrl(String baseUrl, String token, String relayKey, String nodeId) throws Exception {
        StringBuilder sb = new StringBuilder(baseUrl);
        sb.append("/?token=").append(URLEncoder.encode(token == null ? "" : token, "UTF-8"));
        if (relayKey != null && !relayKey.isEmpty()) {
            sb.append("&relay_key=").append(URLEncoder.encode(relayKey, "UTF-8"));
        }
        if (nodeId != null && !nodeId.isEmpty() && !"default".equals(nodeId)) {
            sb.append("&node=").append(URLEncoder.encode(nodeId, "UTF-8"));
        }
        return sb.toString();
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
        List<TgMessage> list = new ArrayList<>();
        long next = offset;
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
            JSONObject obj = new JSONObject(readStream(is));
            if (!obj.optBoolean("ok", false)) {
                return new TgResult(false, obj.optString("description", "HTTP " + code), next, list);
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
                    String cid = chat != null ? chat.optString("id", "") : "";
                    if (targetChatId != null && !targetChatId.isEmpty() && !targetChatId.equals(cid)) {
                        continue;
                    }
                    JSONObject from = msg.optJSONObject("from");
                    boolean isBot = from != null && from.optBoolean("is_bot", false);
                    String who = from != null
                            ? from.optString("first_name", from.optString("username", "User"))
                            : "User";
                    String txt = msg.optString("text", msg.optString("caption", ""));
                    if (!txt.isEmpty()) {
                        list.add(new TgMessage(uid, who, txt, isBot));
                    }
                }
            }
            return new TgResult(true, "", next, list);
        } catch (Exception e) {
            return new TgResult(false, e.getMessage(), next, list);
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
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
