package ru.noah.mobile;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.speech.RecognizerIntent;
import android.speech.tts.TextToSpeech;
import android.util.Base64;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Ассистент Ной на Android (v1.0).
 *
 * Три канала связи с автопереключением:
 *  1. LAN — прямое подключение к ПК (http://<ip>:8800).
 *  2. VPS-релей — зашифрованный доступ вне дома (https://<домен>).
 *  3. Telegram Bot API — резервный канал без VPS и белого IP.
 *
 * Поддерживает:
 *  • 1-кликовый импорт конфигурации (noah://connect и буфер обмена);
 *  • сквозную передачу node_id и device_id (trusted_devices);
 *  • сохранение файлов/артефактов из WebView через NoahAndroid.saveBase64File;
 *  • голосовой ввод + микрофон WebRTC + TTS (NoahAndroid.speak / stopSpeak).
 */
public class MainActivity extends Activity implements TextToSpeech.OnInitListener {

    private static final int REQ_SPEECH = 42;
    private static final int REQ_FILE_CHOOSER = 43;
    private static final int REQ_TG_FILE = 44;
    private static final int REQ_AUDIO_PERM = 45;
    private static final int REQ_QR_SCAN = 46;

    private static final String MODE_AUTO = "auto";
    private static final String MODE_LAN = "lan";
    private static final String MODE_RELAY = "relay";
    private static final String MODE_TG = "telegram";
    private static final String APP_VERSION = BuildConfig.VERSION_NAME;

    private SharedPreferences prefs;
    private WebView web;
    private TextToSpeech tts;
    private boolean ttsReady = false;
    private ValueCallback<Uri[]> fileCallback;
    private PermissionRequest pendingWebPermission;
    private boolean qrScanInProgress;
    private final ExecutorService bg = Executors.newCachedThreadPool();
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final AtomicInteger connectEpoch = new AtomicInteger(0);

    private String activeTransport = MODE_AUTO;
    private long lastPairedReconnectMs = -30_000L;
    private boolean tgPollingActive = false;
    private boolean activityPaused = false;
    private long tgOffset = 0L;
    private TextView tgLogView;
    private ScrollView tgScroll;
    private EditText tgInput;
    private String lastNoahReply = "";

    private final Runnable tgPollRunnable = new Runnable() {
        @Override
        public void run() {
            startTelegramPollIteration();
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            getWindow().setStatusBarColor(Color.parseColor("#0B0A14"));
            getWindow().setNavigationBarColor(Color.parseColor("#0B0A14"));
        }
        prefs = getSharedPreferences("noah", MODE_PRIVATE);
        tgOffset = prefs.getLong("tg_offset", 0L);
        tts = new TextToSpeech(this, this);

        if (handleConnectIntent(getIntent())) {
            return;
        }

        String lan = prefs.getString("host", "");
        String relay = prefs.getString("relay_url", "");
        String tgToken = prefs.getString("tg_token", "");
        if (lan.isEmpty() && relay.isEmpty() && tgToken.isEmpty()) {
            showSetup("");
        } else {
            connectWithBestTransport();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleConnectIntent(intent);
    }

    @Override
    protected void onPause() {
        activityPaused = true;
        tgPollingActive = false;
        ui.removeCallbacks(tgPollRunnable);
        if (web != null) {
            try {
                web.onPause();
            } catch (Exception ignored) {
            }
        }
        super.onPause();
    }

    @Override
    protected void onResume() {
        super.onResume();
        activityPaused = false;
        if (web != null) {
            try {
                web.onResume();
            } catch (Exception ignored) {
            }
        }
        if (MODE_TG.equals(activeTransport) && tgLogView != null) {
            startTelegramPolling();
        }
    }

    private void safeBgExecute(Runnable task) {
        if (task == null || bg.isShutdown() || bg.isTerminated()) {
            return;
        }
        try {
            bg.execute(task);
        } catch (RejectedExecutionException ignored) {
        }
    }

    private boolean handleConnectIntent(Intent intent) {
        if (intent == null || intent.getData() == null) {
            return false;
        }
        String raw = intent.getDataString();
        if (NoahTransport.parsePairingQr(raw) != null) {
            showSetup("");
            confirmPairingQr(raw);
            return true;
        }
        NoahTransport.ConnectConfig cfg = NoahTransport.parseConnectConfig(raw);
        if (cfg == null) {
            return false;
        }
        applyConnectConfig(cfg);
        Toast.makeText(this, getString(R.string.config_applied), Toast.LENGTH_SHORT).show();
        connectWithBestTransport();
        return true;
    }

    private void openQrScanner() {
        if (qrScanInProgress || isFinishing() || isDestroyed()) return;
        qrScanInProgress = true;
        try {
            startActivityForResult(new Intent(this, QrScannerActivity.class), REQ_QR_SCAN);
        } catch (RuntimeException error) {
            qrScanInProgress = false;
            showSetup("Не удалось открыть сканер QR. Проверьте доступ к камере и попробуйте снова.");
        }
    }

    private void confirmPairingQr(String raw) {
        NoahTransport.PairingQr qr = NoahTransport.parsePairingQr(raw);
        if (qr == null) {
            Toast.makeText(this, "Это не QR подключения Ноя. Создайте код на ПК.", Toast.LENGTH_LONG).show();
            return;
        }
        new android.app.AlertDialog.Builder(this)
                .setTitle("Подключить этот ПК?")
                .setMessage(qr.host + (qr.relay.isEmpty() ? "" : "\nРелей: " + qr.relay)
                        + "\nПодключайтесь только в своей доверенной Wi-Fi сети.")
                .setNegativeButton("Отмена", null)
                .setPositiveButton("Подключить", (dialog, which) -> {
                    final int epoch = connectEpoch.incrementAndGet();
                    safeBgExecute(() -> {
                        try {
                            String token = NoahTransport.exchangePairingQr(qr);
                            runOnUiThread(() -> {
                                if (isFinishing() || isDestroyed() || epoch != connectEpoch.get()) return;
                                prefs.edit().putString("mode", qr.relay.isEmpty() ? MODE_LAN : MODE_AUTO)
                                        .putString("host", qr.host).putString("token", token)
                                        .putString("relay_url", qr.relay).putString("relay_key", qr.relayKey)
                                        .putString("node_id", qr.node).remove("device_id")
                                        .remove("tg_token").remove("tg_chat_id").apply();
                                connectWithBestTransport();
                            });
                        } catch (Exception ignored) {
                            runOnUiThread(() -> {
                                if (isFinishing() || isDestroyed() || epoch != connectEpoch.get()) return;
                                showSetup("Код не принят или ПК недоступен. Создайте новый QR на ПК и проверьте Wi-Fi.");
                            });
                        }
                    });
                }).show();
    }

    private void applyConnectConfig(NoahTransport.ConnectConfig cfg) {
        SharedPreferences.Editor ed = prefs.edit();
        if (!cfg.mode.isEmpty()) {
            ed.putString("mode", cfg.mode);
        }
        if (!cfg.host.isEmpty()) {
            ed.putString("host", cfg.host);
        }
        if (!cfg.relayUrl.isEmpty()) {
            ed.putString("relay_url", cfg.relayUrl);
        }
        if (!cfg.token.isEmpty()) {
            ed.putString("token", cfg.token);
        }
        if (!cfg.relayKey.isEmpty()) {
            ed.putString("relay_key", cfg.relayKey);
        }
        if (!cfg.nodeId.isEmpty()) {
            ed.putString("node_id", cfg.nodeId);
        }
        if (!cfg.deviceId.isEmpty()) {
            ed.putString("device_id", cfg.deviceId);
        }
        if (!cfg.tgToken.isEmpty()) {
            ed.putString("tg_token", cfg.tgToken);
        }
        if (!cfg.tgChatId.isEmpty()) {
            ed.putString("tg_chat_id", cfg.tgChatId);
        }
        ed.apply();
    }

    @Override
    public void onInit(int status) {
        if (status == TextToSpeech.SUCCESS) {
            int res = tts.setLanguage(new Locale("ru", "RU"));
            ttsReady = (res != TextToSpeech.LANG_MISSING_DATA && res != TextToSpeech.LANG_NOT_SUPPORTED);
        }
    }

    @Override
    protected void onDestroy() {
        cleanupTransportViews();
        if (tts != null) {
            try {
                tts.stop();
                tts.shutdown();
            } catch (Exception ignored) {
            }
        }
        bg.shutdownNow();
        super.onDestroy();
    }

    private void cleanupTransportViews() {
        tgPollingActive = false;
        ui.removeCallbacks(tgPollRunnable);
        if (pendingWebPermission != null) {
            try {
                pendingWebPermission.deny();
            } catch (Exception ignored) {
            }
            pendingWebPermission = null;
        }
        if (web != null) {
            try {
                web.stopLoading();
                web.setWebChromeClient(null);
                web.setDownloadListener(null);
                web.loadUrl("about:blank");
                web.removeAllViews();
                web.destroy();
            } catch (Exception ignored) {
            }
            web = null;
        }
    }

    // ------------------------------------------------------- экран настройки

    private void showSetup(String error) {
        connectEpoch.incrementAndGet();
        cleanupTransportViews();
        activeTransport = MODE_AUTO;

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(Color.parseColor("#0B0A14"));

        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(16);
        box.setPadding(pad, dp(14), pad, dp(24));

        // Фирменная шапка-карточка Ноя
        LinearLayout hero = new LinearLayout(this);
        hero.setOrientation(LinearLayout.VERTICAL);
        hero.setBackground(makeCardBg("#151229", "#4C3B9E", 18, 1));
        hero.setPadding(dp(16), dp(16), dp(16), dp(16));

        LinearLayout heroTop = new LinearLayout(this);
        heroTop.setOrientation(LinearLayout.HORIZONTAL);
        heroTop.setGravity(Gravity.CENTER_VERTICAL);

        TextView title = makeTitle(getString(R.string.title_setup), 19);
        title.setTypeface(null, Typeface.BOLD);
        title.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        heroTop.addView(title);

        TextView verPill = new TextView(this);
        verPill.setText("v" + APP_VERSION);
        verPill.setTextColor(Color.parseColor("#C4B5FD"));
        verPill.setTextSize(11);
        verPill.setTypeface(null, Typeface.BOLD);
        verPill.setBackground(makeCardBg("#231C48", "#6D4AE8", 99, 1));
        verPill.setPadding(dp(10), dp(4), dp(10), dp(4));
        heroTop.addView(verPill);
        hero.addView(heroTop);

        TextView heroSub = new TextView(this);
        heroSub.setText("Быстрая привязка по LAN, защищённому VPS-релею или Telegram-резерву.");
        heroSub.setTextColor(Color.parseColor("#9D9BB8"));
        heroSub.setTextSize(13);
        heroSub.setPadding(0, dp(6), 0, 0);
        hero.addView(heroSub);
        box.addView(hero);

        if (error != null && !error.isEmpty()) {
            TextView err = new TextView(this);
            err.setText("⚠ " + error);
            err.setTextColor(Color.parseColor("#FCA5A5"));
            err.setTextSize(13);
            err.setBackground(makeCardBg("#2A131A", "#991B1B", 12, 1));
            err.setPadding(dp(12), dp(10), dp(12), dp(10));
            LinearLayout.LayoutParams elp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            elp.topMargin = dp(12);
            err.setLayoutParams(elp);
            box.addView(err);
        }

        Button btnScan = new Button(this);
        btnScan.setText("Сканировать QR с ПК");
        btnScan.setAllCaps(false);
        btnScan.setTextColor(Color.WHITE);
        btnScan.setBackground(makeCardBg("#573EB0", "#967AF2", 14, 1));
        btnScan.setOnClickListener(v -> openQrScanner());
        LinearLayout.LayoutParams scanParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        scanParams.topMargin = dp(12);
        box.addView(btnScan, scanParams);

        // Карточка быстрого импорта из буфера обмена (1-клик)
        Button btnPaste = new Button(this);
        btnPaste.setText("📋 " + getString(R.string.paste_config));
        btnPaste.setAllCaps(false);
        btnPaste.setTextSize(14);
        btnPaste.setTypeface(null, Typeface.BOLD);
        btnPaste.setBackground(makeCardBg("#1F1A3C", "#5B44B8", 14, 1));
        btnPaste.setTextColor(Color.parseColor("#EDE9FE"));
        btnPaste.setPadding(dp(14), dp(12), dp(14), dp(12));
        LinearLayout.LayoutParams plp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        plp.topMargin = dp(12);
        btnPaste.setLayoutParams(plp);
        box.addView(btnPaste);

        // Карточка основных настроек канала связи
        LinearLayout mainCard = makeSectionCard("Основное подключение к ПК");
        mainCard.addView(makeLabel(getString(R.string.hint_mode)));
        final Spinner modeSpin = new Spinner(this);
        modeSpin.setBackground(makeCardBg("#0E0C1B", "#2B274A", 10, 1));
        modeSpin.setPadding(dp(8), dp(4), dp(8), dp(4));
        final String[] modeCodes = {MODE_AUTO, MODE_LAN, MODE_RELAY, MODE_TG};
        String[] modeLabels = {
                "Авто (LAN → VPS-релей → Telegram)",
                "Только домашний Wi-Fi (LAN)",
                "Только VPS-релей (вне дома)",
                "Telegram Bot API (без VPS)"
        };
        ArrayAdapter<String> adapter = new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_dropdown_item, modeLabels);
        modeSpin.setAdapter(adapter);
        String savedMode = prefs.getString("mode", MODE_AUTO);
        for (int i = 0; i < modeCodes.length; i++) {
            if (modeCodes[i].equals(savedMode)) {
                modeSpin.setSelection(i);
                break;
            }
        }
        mainCard.addView(modeSpin);

        final EditText edLan = addField(mainCard, getString(R.string.hint_address),
                "<LAN-IP-ПК>:8800", prefs.getString("host", ""));
        final EditText edRelay = addField(mainCard, getString(R.string.hint_relay),
                "https://relay.example", prefs.getString("relay_url", ""));
        final EditText edToken = addField(mainCard, getString(R.string.hint_token),
                "токен из data/noah.token", prefs.getString("token", ""));
        box.addView(mainCard);

        // Карточка идентификации устройства и резерва
        LinearLayout extraCard = makeSectionCard("Узел, доверенное устройство и Telegram-резерв");
        final EditText edRelayKey = addField(extraCard, getString(R.string.hint_relay_key),
                "необязательно", prefs.getString("relay_key", ""));
        final EditText edNodeId = addField(extraCard, getString(R.string.hint_node),
                "default", prefs.getString("node_id", "default"));
        final EditText edDeviceId = addField(extraCard, getString(R.string.hint_device_id),
                "например pixel-8 (необязательно)", prefs.getString("device_id", ""));
        final EditText edTgToken = addField(extraCard, getString(R.string.hint_tg_token),
                "123456:ABC...", prefs.getString("tg_token", ""));
        final EditText edTgChat = addField(extraCard, getString(R.string.hint_tg_chat),
                "ваш numeric chat_id", prefs.getString("tg_chat_id", ""));
        box.addView(extraCard);

        btnPaste.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                ClipboardManager cm = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                String clipText = "";
                if (cm != null && cm.hasPrimaryClip() && cm.getPrimaryClip() != null
                        && cm.getPrimaryClip().getItemCount() > 0) {
                    ClipData.Item item = cm.getPrimaryClip().getItemAt(0);
                    if (item != null && item.getText() != null) {
                        clipText = item.getText().toString();
                    }
                }
                NoahTransport.ConnectConfig parsed = NoahTransport.parseConnectConfig(clipText);
                if (parsed == null) {
                    Toast.makeText(MainActivity.this,
                            getString(R.string.config_invalid), Toast.LENGTH_SHORT).show();
                    return;
                }
                if (!parsed.host.isEmpty()) edLan.setText(parsed.host);
                if (!parsed.relayUrl.isEmpty()) edRelay.setText(parsed.relayUrl);
                if (!parsed.token.isEmpty()) edToken.setText(parsed.token);
                if (!parsed.relayKey.isEmpty()) edRelayKey.setText(parsed.relayKey);
                if (!parsed.nodeId.isEmpty()) edNodeId.setText(parsed.nodeId);
                if (!parsed.deviceId.isEmpty()) edDeviceId.setText(parsed.deviceId);
                if (!parsed.tgToken.isEmpty()) edTgToken.setText(parsed.tgToken);
                if (!parsed.tgChatId.isEmpty()) edTgChat.setText(parsed.tgChatId);
                if (!parsed.mode.isEmpty()) {
                    for (int i = 0; i < modeCodes.length; i++) {
                        if (modeCodes[i].equals(parsed.mode)) {
                            modeSpin.setSelection(i);
                            break;
                        }
                    }
                }
                Toast.makeText(MainActivity.this,
                        getString(R.string.config_applied), Toast.LENGTH_SHORT).show();
            }
        });

        Button connect = new Button(this);
        connect.setText(getString(R.string.connect));
        connect.setAllCaps(false);
        connect.setTextSize(15);
        connect.setTypeface(null, Typeface.BOLD);
        connect.setBackground(makeAccentGradBg(14));
        connect.setTextColor(Color.parseColor("#FFFFFF"));
        connect.setPadding(dp(16), dp(14), dp(16), dp(14));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(14);
        connect.setLayoutParams(lp);
        connect.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                String lan = edLan.getText().toString().trim();
                String relay = edRelay.getText().toString().trim();
                String tok = edToken.getText().toString().trim();
                String rkey = edRelayKey.getText().toString().trim();
                String node = edNodeId.getText().toString().trim();
                String dev = edDeviceId.getText().toString().trim();
                String tgTok = edTgToken.getText().toString().trim();
                String tgChat = edTgChat.getText().toString().trim();
                String mode = modeCodes[modeSpin.getSelectedItemPosition()];

                if (lan.isEmpty() && relay.isEmpty() && tgTok.isEmpty()) {
                    Toast.makeText(MainActivity.this,
                            getString(R.string.err_empty_address), Toast.LENGTH_SHORT).show();
                    return;
                }
                prefs.edit()
                        .putString("mode", mode)
                        .putString("host", lan)
                        .putString("relay_url", relay)
                        .putString("token", tok)
                        .putString("relay_key", rkey)
                        .putString("node_id", node.isEmpty() ? "default" : node)
                        .putString("device_id", dev)
                        .putString("tg_token", tgTok)
                        .putString("tg_chat_id", tgChat)
                        .apply();
                connectWithBestTransport();
            }
        });
        box.addView(connect);

        scroll.addView(box);
        setContentView(scroll);
    }

    // ------------------------------------------------------- автовыбор транспорта

    private void connectWithBestTransport() {
        final int epoch = connectEpoch.incrementAndGet();
        cleanupTransportViews();

        LinearLayout waitBox = new LinearLayout(this);
        waitBox.setOrientation(LinearLayout.VERTICAL);
        waitBox.setGravity(Gravity.CENTER);
        waitBox.setBackgroundColor(Color.parseColor("#0B0A14"));
        waitBox.setPadding(dp(24), dp(24), dp(24), dp(24));

        LinearLayout waitCard = new LinearLayout(this);
        waitCard.setOrientation(LinearLayout.VERTICAL);
        waitCard.setGravity(Gravity.CENTER);
        waitCard.setBackground(makeCardBg("#151229", "#3B3468", 20, 1));
        waitCard.setPadding(dp(24), dp(26), dp(24), dp(24));

        ProgressBar spinner = new ProgressBar(this);
        spinner.setIndeterminate(true);
        waitCard.addView(spinner);

        TextView msg = makeTitle(getString(R.string.connecting), 16);
        msg.setTypeface(null, Typeface.BOLD);
        msg.setGravity(Gravity.CENTER);
        msg.setPadding(0, dp(14), 0, dp(6));
        waitCard.addView(msg);

        TextView subMsg = new TextView(this);
        subMsg.setText("Проверяем доступность домашнего ПК и релея…");
        subMsg.setTextColor(Color.parseColor("#9D9BB8"));
        subMsg.setTextSize(12);
        subMsg.setGravity(Gravity.CENTER);
        subMsg.setPadding(0, 0, 0, dp(16));
        waitCard.addView(subMsg);

        Button btnCancel = makeMiniButton("⚙ Настройки подключения");
        btnCancel.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showSetup("");
            }
        });
        waitCard.addView(btnCancel);
        waitBox.addView(waitCard);
        setContentView(waitBox);

        final String mode = prefs.getString("mode", MODE_AUTO);
        final String lanBase = NoahTransport.normalizeBaseUrl(prefs.getString("host", ""), "http", 8800);
        final String relayBase = NoahTransport.normalizeBaseUrl(prefs.getString("relay_url", ""), "https", 0);
        final String token = prefs.getString("token", "");
        final boolean paired = token.startsWith("nm_");
        final String relayKey = prefs.getString("relay_key", "");
        final String nodeId = prefs.getString("node_id", "default");
        final String deviceId = prefs.getString("device_id", "");
        final String tgToken = prefs.getString("tg_token", "");
        final String tgChat = prefs.getString("tg_chat_id", "");

        safeBgExecute(new Runnable() {
            @Override
            public void run() {
                if (epoch != connectEpoch.get()) {
                    return;
                }
                if (MODE_TG.equals(mode) && !paired) {
                    ui.post(new Runnable() {
                        @Override
                        public void run() {
                            if (epoch == connectEpoch.get()) {
                                showTelegramFallback();
                            }
                        }
                    });
                    return;
                }

                NoahTransport.ProbeResult lanRes = null;
                if ((MODE_AUTO.equals(mode) || MODE_LAN.equals(mode)) && !lanBase.isEmpty()) {
                    lanRes = NoahTransport.probeStatusDetailed(lanBase, token, "", nodeId, deviceId, 2000);
                    if (lanRes.ok) {
                        ui.post(new Runnable() {
                            @Override
                            public void run() {
                                if (epoch == connectEpoch.get()) {
                                    activeTransport = MODE_LAN;
                                    openAssistant(lanBase, token, "", nodeId, deviceId, "🟢 LAN");
                                }
                            }
                        });
                        return;
                    }
                }

                NoahTransport.ProbeResult relayRes = null;
                if ((MODE_AUTO.equals(mode) || MODE_RELAY.equals(mode)) && !relayBase.isEmpty()
                        && (!paired || "https".equals(Uri.parse(relayBase).getScheme()))) {
                    relayRes = NoahTransport.probeStatusDetailed(relayBase, token, relayKey, nodeId, deviceId, 3800);
                    if (relayRes.ok) {
                        ui.post(new Runnable() {
                            @Override
                            public void run() {
                                if (epoch == connectEpoch.get()) {
                                    activeTransport = MODE_RELAY;
                                    openAssistant(relayBase, token, relayKey, nodeId, deviceId, "🌐 VPS");
                                }
                            }
                        });
                        return;
                    }
                }

                if (!paired && MODE_AUTO.equals(mode) && !tgToken.isEmpty() && !tgChat.isEmpty()) {
                    ui.post(new Runnable() {
                        @Override
                        public void run() {
                            if (epoch == connectEpoch.get()) {
                                activeTransport = MODE_TG;
                                showTelegramFallback();
                            }
                        }
                    });
                    return;
                }

                final String reason = buildConnectErrorMessage(lanRes, relayRes);
                ui.post(new Runnable() {
                    @Override
                    public void run() {
                        if (epoch == connectEpoch.get()) {
                            showSetup(reason);
                        }
                    }
                });
            }
        });
    }

    private static String buildConnectErrorMessage(
            NoahTransport.ProbeResult lanRes, NoahTransport.ProbeResult relayRes) {
        if ((lanRes != null && lanRes.statusCode == 401) || (relayRes != null && relayRes.statusCode == 401)) {
            return "Неверный токен шины (data/noah.token) или ключ X-Relay-Key.";
        }
        if ((lanRes != null && lanRes.statusCode == 403) || (relayRes != null && relayRes.statusCode == 403)) {
            return "Устройство отклонено политикой trusted_devices на ПК (укажите device_id в настройках).";
        }
        if (relayRes != null && relayRes.statusCode == 503) {
            return "VPS-релей доступен, но ПК Ноя сейчас не в сети. Проверьте запуск Ноя на ПК или укажите Telegram Bot API.";
        }
        return "ПК Ноя не ответил ни по LAN, ни по VPS-релею. "
                + "Проверьте запуск пульта на ПК или заполните Telegram Bot API для резервного режима.";
    }

    // ------------------------------------------------------- WebView ассистент

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    private void openAssistant(
            final String baseUrl, final String token, final String relayKey,
            final String nodeId, final String deviceId, final String badgeText) {
        cleanupTransportViews();

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#0B0A14"));

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setPadding(dp(10), dp(8), dp(10), dp(8));
        bar.setBackgroundColor(Color.parseColor("#121022"));
        bar.setGravity(Gravity.CENTER_VERTICAL);

        TextView badge = new TextView(this);
        String nodeSuffix = (nodeId != null && !nodeId.isEmpty() && !"default".equals(nodeId))
                ? (" [" + nodeId + "]") : "";
        badge.setText("Ной · " + badgeText + nodeSuffix);
        badge.setTextColor(Color.parseColor("#E9E6FF"));
        badge.setTextSize(13);
        badge.setTypeface(null, Typeface.BOLD);
        badge.setBackground(makeCardBg("#1B1734", "#362F66", 99, 1));
        badge.setPadding(dp(10), dp(5), dp(10), dp(5));
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        blp.rightMargin = dp(6);
        badge.setLayoutParams(blp);
        bar.addView(badge);

        Button btnMic = makeMiniButton("🎙");
        btnMic.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                startSpeech();
            }
        });
        bar.addView(btnMic);

        Button btnReload = makeMiniButton("↻");
        btnReload.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                connectWithBestTransport();
            }
        });
        bar.addView(btnReload);

        if (!prefs.getString("tg_token", "").isEmpty()) {
            Button btnTg = makeMiniButton("✈");
            btnTg.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    showTelegramFallback();
                }
            });
            bar.addView(btnTg);
        }

        Button btnCfg = makeMiniButton("⚙");
        btnCfg.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showSetup("");
            }
        });
        bar.addView(btnCfg);

        root.addView(bar);

        View divider = new View(this);
        divider.setBackgroundColor(Color.parseColor("#242040"));
        root.addView(divider, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(1)));

        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#0B0A14"));
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setMediaPlaybackRequiresUserGesture(false);
        web.addJavascriptInterface(new NoahJsBridge(connectEpoch.get()), "NoahAndroid");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (!token.startsWith("nm_") || !request.isForMainFrame()) return false;
                return !NoahTransport.sameOrigin(baseUrl, request.getUrl().toString());
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        WebResourceError error) {
                if (request.isForMainFrame()) {
                    ui.post(new Runnable() {
                        @Override
                        public void run() {
                            handleWebTransportLoss("Связь с ПК потеряна (" + baseUrl + ").");
                        }
                    });
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request,
                                            WebResourceResponse errorResponse) {
                if (request.isForMainFrame()) {
                    final int code = errorResponse != null ? errorResponse.getStatusCode() : 0;
                    if (code == 401 || code == 403 || code >= 500) {
                        ui.post(new Runnable() {
                            @Override
                            public void run() {
                                handleWebTransportLoss("Ошибка подключения HTTP " + code + " (" + baseUrl + ").");
                            }
                        });
                    }
                }
            }

            @Override
            public void onReceivedSslError(WebView view, final SslErrorHandler handler, SslError error) {
                handler.cancel();
                if (isFinishing() || isDestroyed()) {
                    return;
                }
                ui.post(new Runnable() {
                    @Override
                    public void run() {
                        if (!isFinishing() && !isDestroyed()) {
                            showSetup("Недоверенный SSL-сертификат у VPS-релея — подключение отклонено.");
                        }
                    }
                });
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(
                    WebView webView, ValueCallback<Uri[]> filePathCallback,
                    FileChooserParams fileChooserParams) {
                if (fileCallback != null) {
                    fileCallback.onReceiveValue(null);
                }
                fileCallback = filePathCallback;
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("*/*");
                try {
                    startActivityForResult(Intent.createChooser(intent, "Выберите файл для Ноя"), REQ_FILE_CHOOSER);
                    return true;
                } catch (Exception e) {
                    fileCallback = null;
                    return false;
                }
            }

            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                if (request == null) {
                    return;
                }
                ui.post(new Runnable() {
                    @Override
                    public void run() {
                        String[] resources = request.getResources();
                        boolean needsAudio = false;
                        if (resources != null) {
                            for (String res : resources) {
                                if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(res)) {
                                    needsAudio = true;
                                }
                            }
                        }
                        if (needsAudio && checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                                != PackageManager.PERMISSION_GRANTED) {
                            if (pendingWebPermission != null) {
                                try {
                                    pendingWebPermission.deny();
                                } catch (Exception ignored) {
                                }
                            }
                            pendingWebPermission = request;
                            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_AUDIO_PERM);
                            return;
                        }
                        request.grant(resources);
                    }
                });
            }
        });

        web.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition,
                                        String mimetype, long contentLength) {
                if (url == null || url.startsWith("blob:") || url.startsWith("data:")) {
                    Toast.makeText(MainActivity.this,
                            "Используйте кнопку сохранения в интерфейсе Ноя", Toast.LENGTH_SHORT).show();
                    return;
                }
                try {
                    DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                    if (!token.isEmpty()) {
                        req.addRequestHeader("X-Noah-Token", token);
                    }
                    if (!relayKey.isEmpty()) {
                        req.addRequestHeader("X-Relay-Key", relayKey);
                    }
                    if (nodeId != null && !nodeId.isEmpty() && !"default".equals(nodeId)) {
                        req.addRequestHeader("X-Noah-Node", nodeId);
                    }
                    if (deviceId != null && !deviceId.isEmpty()) {
                        req.addRequestHeader("X-Noah-Device-Id", deviceId);
                    }
                    String fname = URLUtil.guessFileName(url, contentDisposition, mimetype);
                    req.setTitle(fname);
                    req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                    try {
                        req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, fname);
                    } catch (SecurityException se) {
                        req.setDestinationInExternalFilesDir(MainActivity.this, Environment.DIRECTORY_DOWNLOADS, fname);
                    }
                    DownloadManager dm = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
                    if (dm != null) {
                        dm.enqueue(req);
                        Toast.makeText(MainActivity.this, "Скачивание: " + fname, Toast.LENGTH_SHORT).show();
                    }
                } catch (Exception e) {
                    Toast.makeText(MainActivity.this, "Ошибка загрузки: " + e.getMessage(), Toast.LENGTH_SHORT).show();
                }
            }
        });

        root.addView(web, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        setContentView(root);

        try {
            if (token.startsWith("nm_")) {
                java.util.Map<String, String> headers = new java.util.HashMap<>();
                headers.put("X-Noah-Token", token);
                if (!relayKey.isEmpty()) headers.put("X-Relay-Key", relayKey);
                if (!nodeId.isEmpty()) headers.put("X-Noah-Node", nodeId);
                if (!deviceId.isEmpty()) headers.put("X-Noah-Device-Id", deviceId);
                web.loadUrl(baseUrl + "/", headers);
            } else {
                web.loadUrl(NoahTransport.buildWebUrl(baseUrl, token, relayKey, nodeId, deviceId));
            }
        } catch (Exception e) {
            showSetup("Неверный адрес: " + e.getMessage());
        }
    }

    private void handleWebTransportLoss(String msg) {
        if (!prefs.getString("tg_token", "").isEmpty()
                && !prefs.getString("tg_chat_id", "").isEmpty()
                && MODE_AUTO.equals(prefs.getString("mode", MODE_AUTO))) {
            showTelegramFallback();
        } else {
            showSetup(msg);
        }
    }

    // ------------------------------------------------------- JS-мост Android

    final class NoahJsBridge {
        private final int webEpoch;

        NoahJsBridge(int webEpoch) {
            this.webEpoch = webEpoch;
        }

        @JavascriptInterface
        public void reconnectPairedTransport() {
            ui.post(() -> {
                if (isFinishing() || isDestroyed() || web == null || webEpoch != connectEpoch.get()
                        || !prefs.getString("token", "").startsWith("nm_")
                        || !MODE_AUTO.equals(prefs.getString("mode", MODE_AUTO))) return;
                long now = android.os.SystemClock.elapsedRealtime();
                if (now - lastPairedReconnectMs < 30_000L) return;
                lastPairedReconnectMs = now;
                connectWithBestTransport();
            });
        }
        @JavascriptInterface
        public void startVoice() {
            ui.post(new Runnable() {
                @Override
                public void run() {
                    startSpeech();
                }
            });
        }

        @JavascriptInterface
        public void speak(final String text) {
            if (text == null || text.trim().isEmpty() || !ttsReady || tts == null) {
                return;
            }
            ui.post(new Runnable() {
                @Override
                public void run() {
                    tts.speak(text.trim(), TextToSpeech.QUEUE_FLUSH, null, "noah_tts");
                }
            });
        }

        @JavascriptInterface
        public void stopSpeak() {
            if (tts == null) {
                return;
            }
            ui.post(new Runnable() {
                @Override
                public void run() {
                    try {
                        tts.stop();
                    } catch (Exception ignored) {
                    }
                }
            });
        }

        @JavascriptInterface
        public void openSettings() {
            ui.post(new Runnable() {
                @Override
                public void run() {
                    showSetup("");
                }
            });
        }

        @JavascriptInterface
        public String getTransportMode() {
            return activeTransport;
        }

        @JavascriptInterface
        public String getNodeId() {
            return prefs.getString("node_id", "default");
        }

        @JavascriptInterface
        public String getDeviceId() {
            return prefs.getString("device_id", "");
        }

        @JavascriptInterface
        public String getAppVersion() {
            return APP_VERSION;
        }

        @JavascriptInterface
        public void saveBase64File(final String rawName, final String mimeType, final String base64Data) {
            safeBgExecute(new Runnable() {
                @Override
                public void run() {
                    final String resultMsg = writeDownloadedFile(rawName, mimeType, base64Data);
                    ui.post(new Runnable() {
                        @Override
                        public void run() {
                            Toast.makeText(MainActivity.this, resultMsg, Toast.LENGTH_SHORT).show();
                        }
                    });
                }
            });
        }
    }

    private String writeDownloadedFile(String rawName, String mimeType, String base64Data) {
        if (base64Data == null || base64Data.isEmpty()) {
            return "Пустой файл";
        }
        String safeName = (rawName == null ? "" : rawName.replaceAll("[^A-Za-zА-Яа-яЁё0-9._\\-() ]", "_")).trim();
        if (safeName.isEmpty()) {
            safeName = "noah_file_" + System.currentTimeMillis() + ".bin";
        }
        String cleanB64 = base64Data;
        int comma = cleanB64.indexOf(',');
        if (comma >= 0) {
            cleanB64 = cleanB64.substring(comma + 1);
        }
        try {
            byte[] bytes = Base64.decode(cleanB64, Base64.DEFAULT);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                ContentValues cv = new ContentValues();
                cv.put(MediaStore.Downloads.DISPLAY_NAME, safeName);
                cv.put(MediaStore.Downloads.MIME_TYPE,
                        (mimeType == null || mimeType.isEmpty()) ? "application/octet-stream" : mimeType);
                cv.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/Noah");
                Uri uri = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
                if (uri != null) {
                    try (OutputStream os = getContentResolver().openOutputStream(uri)) {
                        if (os != null) {
                            os.write(bytes);
                            return "Сохранено в Downloads/Noah: " + safeName;
                        }
                    }
                }
            }
            File dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
            if (dir == null) {
                dir = getFilesDir();
            }
            if (!dir.exists()) {
                //noinspection ResultOfMethodCallIgnored
                dir.mkdirs();
            }
            File out = new File(dir, safeName);
            try (FileOutputStream fos = new FileOutputStream(out)) {
                fos.write(bytes);
            }
            return "Сохранено: " + safeName;
        } catch (Exception e) {
            return "Ошибка сохранения файла: " + e.getMessage();
        }
    }

    // ------------------------------------------------------- резервный режим Telegram

    private void showTelegramFallback() {
        cleanupTransportViews();
        activeTransport = MODE_TG;
        final String botTok = prefs.getString("tg_token", "");
        final String chatId = prefs.getString("tg_chat_id", "");
        if (botTok.isEmpty() || chatId.isEmpty()) {
            showSetup("Укажите Telegram Bot Token и Chat ID для работы без VPS.");
            return;
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#0B0A14"));

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setPadding(dp(10), dp(8), dp(10), dp(8));
        bar.setBackgroundColor(Color.parseColor("#121022"));
        bar.setGravity(Gravity.CENTER_VERTICAL);

        TextView title = new TextView(this);
        title.setText("Ной · ✈ Telegram-мост");
        title.setTextColor(Color.parseColor("#C4B5FD"));
        title.setTextSize(14);
        title.setTypeface(null, Typeface.BOLD);
        title.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        bar.addView(title);

        Button btnSpeakLast = makeMiniButton("🔊");
        btnSpeakLast.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (lastNoahReply != null && !lastNoahReply.isEmpty() && ttsReady && tts != null) {
                    tts.speak(lastNoahReply, TextToSpeech.QUEUE_FLUSH, null, "noah_tts");
                }
            }
        });
        bar.addView(btnSpeakLast);

        Button btnRetry = makeMiniButton("↻ LAN/VPS");
        btnRetry.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                connectWithBestTransport();
            }
        });
        bar.addView(btnRetry);

        Button btnCfg = makeMiniButton("⚙");
        btnCfg.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showSetup("");
            }
        });
        bar.addView(btnCfg);
        root.addView(bar);

        HorizontalScrollView quickScroll = new HorizontalScrollView(this);
        quickScroll.setHorizontalScrollBarEnabled(false);
        LinearLayout quick = new LinearLayout(this);
        quick.setOrientation(LinearLayout.HORIZONTAL);
        quick.setPadding(dp(8), dp(8), dp(8), dp(6));
        String[] cmds = {"/status", "/sys", "/screenshot", "/files", "/confirm", "/heavy", "/help"};
        for (final String cmd : cmds) {
            Button b = makeMiniButton(cmd);
            b.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    if ("/heavy".equals(cmd) && tgInput != null) {
                        tgInput.setText("/heavy studio ");
                        tgInput.setSelection(tgInput.getText().length());
                        return;
                    }
                    sendViaTelegram(cmd);
                }
            });
            quick.addView(b);
        }
        quickScroll.addView(quick);
        root.addView(quickScroll);

        tgScroll = new ScrollView(this);
        tgLogView = new TextView(this);
        tgLogView.setTextColor(Color.parseColor("#E8ECF4"));
        tgLogView.setTextSize(14);
        tgLogView.setPadding(dp(14), dp(10), dp(14), dp(10));
        String savedLog = prefs.getString("tg_log_tail", "");
        tgLogView.setText("Резервный канал Telegram Bot API активен.\n"
                + "Отправьте сообщение, команду (/status, /screenshot, /heavy ...) или файл.\n\n"
                + savedLog);
        tgScroll.addView(tgLogView);
        root.addView(tgScroll, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        LinearLayout inputRow = new LinearLayout(this);
        inputRow.setOrientation(LinearLayout.HORIZONTAL);
        inputRow.setGravity(Gravity.CENTER_VERTICAL);
        inputRow.setBackgroundColor(Color.parseColor("#121022"));
        inputRow.setPadding(dp(8), dp(8), dp(8), dp(10));

        Button btnFile = makeMiniButton("📎");
        btnFile.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                i.addCategory(Intent.CATEGORY_OPENABLE);
                i.setType("*/*");
                try {
                    startActivityForResult(
                            Intent.createChooser(i, "Отправить файл на ПК через Telegram"), REQ_TG_FILE);
                } catch (Exception e) {
                    Toast.makeText(MainActivity.this,
                            "Нет приложения для выбора файла", Toast.LENGTH_SHORT).show();
                }
            }
        });
        inputRow.addView(btnFile);

        tgInput = new EditText(this);
        tgInput.setHint("Сообщение или /команда…");
        tgInput.setSingleLine(true);
        tgInput.setImeOptions(EditorInfo.IME_ACTION_SEND);
        tgInput.setTextColor(Color.WHITE);
        tgInput.setHintTextColor(Color.parseColor("#7D8590"));
        tgInput.setBackground(makeCardBg("#0B0A14", "#2B274A", 12, 1));
        tgInput.setPadding(dp(12), dp(8), dp(12), dp(8));
        LinearLayout.LayoutParams ilp = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        ilp.leftMargin = dp(6);
        ilp.rightMargin = dp(4);
        tgInput.setLayoutParams(ilp);
        tgInput.setOnEditorActionListener(new TextView.OnEditorActionListener() {
            @Override
            public boolean onEditorAction(TextView v, int actionId, KeyEvent event) {
                if (actionId == EditorInfo.IME_ACTION_SEND
                        || (event != null && event.getKeyCode() == KeyEvent.KEYCODE_ENTER
                        && event.getAction() == KeyEvent.ACTION_DOWN)) {
                    String txt = tgInput.getText().toString().trim();
                    if (!txt.isEmpty()) {
                        tgInput.setText("");
                        sendViaTelegram(txt);
                    }
                    return true;
                }
                return false;
            }
        });
        inputRow.addView(tgInput);

        Button btnMic = makeMiniButton("🎙");
        btnMic.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                startSpeech();
            }
        });
        inputRow.addView(btnMic);

        Button btnSend = makeMiniButton("➤");
        btnSend.setBackground(makeAccentGradBg(10));
        btnSend.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                String txt = tgInput.getText().toString().trim();
                if (!txt.isEmpty()) {
                    tgInput.setText("");
                    sendViaTelegram(txt);
                }
            }
        });
        inputRow.addView(btnSend);
        root.addView(inputRow);

        setContentView(root);
        scrollTgToBottom();
        startTelegramPolling();
    }

    private void scrollTgToBottom() {
        if (tgScroll != null) {
            tgScroll.post(new Runnable() {
                @Override
                public void run() {
                    if (tgScroll != null) {
                        tgScroll.fullScroll(View.FOCUS_DOWN);
                    }
                }
            });
        }
    }

    private void appendTgLog(final String line) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                if (tgLogView != null) {
                    tgLogView.append(line + "\n");
                    String full = tgLogView.getText().toString();
                    if (full.length() > 4000) {
                        full = full.substring(full.length() - 3500);
                    }
                    prefs.edit().putString("tg_log_tail", full).apply();
                    scrollTgToBottom();
                }
            }
        });
    }

    private void sendViaTelegram(final String text) {
        final String botTok = prefs.getString("tg_token", "");
        final String chatId = prefs.getString("tg_chat_id", "");
        appendTgLog("Я: " + text);
        safeBgExecute(new Runnable() {
            @Override
            public void run() {
                NoahTransport.TgResult res = NoahTransport.sendTelegramText(botTok, chatId, text);
                if (!res.ok) {
                    appendTgLog("⚠ Ошибка Telegram: " + res.detail);
                }
            }
        });
    }

    private void startTelegramPolling() {
        if (activityPaused) {
            return;
        }
        tgPollingActive = true;
        ui.removeCallbacks(tgPollRunnable);
        ui.postDelayed(tgPollRunnable, 1200);
    }

    private void startTelegramPollIteration() {
        if (!tgPollingActive || activityPaused) {
            return;
        }
        final String botTok = prefs.getString("tg_token", "");
        final String chatId = prefs.getString("tg_chat_id", "");
        safeBgExecute(new Runnable() {
            @Override
            public void run() {
                NoahTransport.TgResult r = NoahTransport.pollTelegramUpdates(botTok, chatId, tgOffset);
                if (r.ok) {
                    if (r.nextOffset != tgOffset) {
                        tgOffset = r.nextOffset;
                        prefs.edit().putLong("tg_offset", tgOffset).apply();
                    }
                    for (NoahTransport.TgMessage m : r.messages) {
                        if (m.fromBot) {
                            lastNoahReply = m.text;
                            appendTgLog("Ной: " + m.text);
                        }
                    }
                }
                if (tgPollingActive && !activityPaused) {
                    ui.removeCallbacks(tgPollRunnable);
                    ui.postDelayed(tgPollRunnable, 3500);
                }
            }
        });
    }

    // ------------------------------------------------------- голос и файлы

    private void startSpeech() {
        Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ru-RU");
        intent.putExtra(RecognizerIntent.EXTRA_PROMPT, getString(R.string.speech_prompt));
        try {
            startActivityForResult(intent, REQ_SPEECH);
        } catch (Exception e) {
            Toast.makeText(this, getString(R.string.speech_unavailable), Toast.LENGTH_SHORT).show();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_AUDIO_PERM && pendingWebPermission != null) {
            PermissionRequest req = pendingWebPermission;
            pendingWebPermission = null;
            boolean granted = grantResults != null && grantResults.length > 0
                    && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            if (granted) {
                req.grant(req.getResources());
            } else {
                req.deny();
            }
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);

        if (requestCode == REQ_QR_SCAN) {
            qrScanInProgress = false;
            if (data != null && !isFinishing() && !isDestroyed()) {
                if (resultCode == RESULT_OK) {
                    confirmPairingQr(data.getStringExtra(QrScannerActivity.EXTRA_QR));
                } else {
                    String error = data.getStringExtra(QrScannerActivity.EXTRA_ERROR);
                    if (error != null) showSetup(error);
                }
            }
            return;
        }

        if (requestCode == REQ_FILE_CHOOSER) {
            if (fileCallback != null) {
                Uri[] res = (resultCode == RESULT_OK && data != null && data.getData() != null)
                        ? new Uri[]{data.getData()}
                        : null;
                fileCallback.onReceiveValue(res);
                fileCallback = null;
            }
            return;
        }

        if (requestCode == REQ_TG_FILE && resultCode == RESULT_OK && data != null && data.getData() != null) {
            uploadUriViaTelegram(data.getData());
            return;
        }

        if (requestCode == REQ_SPEECH && resultCode == RESULT_OK && data != null) {
            ArrayList<String> results = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
            if (results == null || results.isEmpty() || results.get(0).trim().isEmpty()) {
                return;
            }
            String spoken = results.get(0).trim();
            if (web != null) {
                String quoted = JSONObject.quote(spoken);
                web.evaluateJavascript(
                        "(function(){if(typeof window.onNoahVoiceResult==='function'){window.onNoahVoiceResult("
                                + quoted + ");return;}var q=document.getElementById('q');if(q){q.value="
                                + quoted + ";if(typeof send==='function'){send();}}})();", null);
            } else if (MODE_TG.equals(activeTransport)) {
                sendViaTelegram(spoken);
            }
        }
    }

    private void uploadUriViaTelegram(final Uri uri) {
        final String botTok = prefs.getString("tg_token", "");
        final String chatId = prefs.getString("tg_chat_id", "");
        final String fname = queryFileName(uri);
        final long knownSize = queryFileSize(uri);
        if (knownSize > 20L * 1024L * 1024L) {
            appendTgLog("⚠ Файл «" + fname + "» больше 20 МБ (лимит Telegram Bot API).");
            return;
        }
        appendTgLog("📤 Загружаю «" + fname + "» в Telegram…");
        safeBgExecute(new Runnable() {
            @Override
            public void run() {
                try (InputStream is = getContentResolver().openInputStream(uri)) {
                    if (is == null) {
                        appendTgLog("⚠ Не удалось открыть файл.");
                        return;
                    }
                    ByteArrayOutputStream bos = new ByteArrayOutputStream();
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = is.read(buf)) > 0) {
                        bos.write(buf, 0, n);
                        if (bos.size() > 20 * 1024 * 1024) {
                            appendTgLog("⚠ Файл больше 20 МБ (лимит Telegram Bot API).");
                            return;
                        }
                    }
                    NoahTransport.TgResult r = NoahTransport.sendTelegramDocument(
                            botTok, chatId, fname, bos.toByteArray(), "PairDrop файл с телефона");
                    appendTgLog((r.ok ? "✅ " : "⚠ ") + r.detail);
                } catch (Exception e) {
                    appendTgLog("⚠ Ошибка чтения файла: " + e.getMessage());
                }
            }
        });
    }

    private String queryFileName(Uri uri) {
        Cursor c = null;
        try {
            c = getContentResolver().query(uri, null, null, null, null);
            if (c != null && c.moveToFirst()) {
                int idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    String nm = c.getString(idx);
                    if (nm != null && !nm.isEmpty()) {
                        return nm;
                    }
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (c != null) {
                c.close();
            }
        }
        return "mobile_upload.bin";
    }

    private long queryFileSize(Uri uri) {
        Cursor c = null;
        try {
            c = getContentResolver().query(uri, null, null, null, null);
            if (c != null && c.moveToFirst()) {
                int idx = c.getColumnIndex(OpenableColumns.SIZE);
                if (idx >= 0 && !c.isNull(idx)) {
                    return c.getLong(idx);
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (c != null) {
                c.close();
            }
        }
        return -1L;
    }

    // ------------------------------------------------------- UI helpers & back

    private GradientDrawable makeCardBg(String fillHex, String strokeHex, int radiusDp, int strokeDp) {
        GradientDrawable d = new GradientDrawable();
        d.setShape(GradientDrawable.RECTANGLE);
        d.setColor(Color.parseColor(fillHex));
        d.setCornerRadius(dp(radiusDp));
        if (strokeHex != null && !strokeHex.isEmpty() && strokeDp > 0) {
            d.setStroke(dp(strokeDp), Color.parseColor(strokeHex));
        }
        return d;
    }

    private GradientDrawable makeAccentGradBg(int radiusDp) {
        GradientDrawable d = new GradientDrawable(
                GradientDrawable.Orientation.LEFT_RIGHT,
                new int[]{Color.parseColor("#8B5CF6"), Color.parseColor("#6366F1")});
        d.setCornerRadius(dp(radiusDp));
        return d;
    }

    private LinearLayout makeSectionCard(String heading) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(makeCardBg("#131122", "#262344", 16, 1));
        card.setPadding(dp(14), dp(14), dp(14), dp(14));
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        clp.topMargin = dp(12);
        card.setLayoutParams(clp);

        TextView hdr = new TextView(this);
        hdr.setText(heading);
        hdr.setTextColor(Color.parseColor("#C4B5FD"));
        hdr.setTextSize(13);
        hdr.setTypeface(null, Typeface.BOLD);
        hdr.setPadding(0, 0, 0, dp(4));
        card.addView(hdr);
        return card;
    }

    private TextView makeTitle(String txt, int sp) {
        TextView tv = new TextView(this);
        tv.setText(txt);
        tv.setTextColor(Color.parseColor("#F4F3FF"));
        tv.setTextSize(sp);
        return tv;
    }

    private TextView makeLabel(String txt) {
        TextView tv = new TextView(this);
        tv.setText(txt);
        tv.setTextColor(Color.parseColor("#B8B5D0"));
        tv.setTextSize(12);
        tv.setPadding(0, dp(10), 0, dp(4));
        return tv;
    }

    private EditText addField(LinearLayout box, String label, String hint, String value) {
        box.addView(makeLabel(label));
        EditText ed = new EditText(this);
        ed.setSingleLine(true);
        ed.setHint(hint);
        ed.setText(value);
        ed.setTextColor(Color.WHITE);
        ed.setTextSize(14);
        ed.setHintTextColor(Color.parseColor("#6E6C8A"));
        ed.setBackground(makeCardBg("#0D0B18", "#2B274A", 10, 1));
        ed.setPadding(dp(12), dp(10), dp(12), dp(10));
        box.addView(ed);
        return ed;
    }

    private Button makeMiniButton(String txt) {
        Button b = new Button(this);
        b.setText(txt);
        b.setAllCaps(false);
        b.setTextSize(12);
        b.setTextColor(Color.parseColor("#F0EFF7"));
        b.setBackground(makeCardBg("#211E3A", "#36305E", 10, 1));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.leftMargin = dp(4);
        b.setLayoutParams(lp);
        b.setPadding(dp(10), dp(6), dp(10), dp(6));
        return b;
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && web != null && web.canGoBack()) {
            web.goBack();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
