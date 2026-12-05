package ru.noah.mobile;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;
import android.speech.RecognizerIntent;
import android.speech.tts.TextToSpeech;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Ассистент Ной на Android (Этап 4: полная синхронизация с ПК).
 *
 * Поддерживает три канала связи с автоматическим переключением:
 *  1. LAN — прямое подключение к ПК (http://<ip>:8800).
 *  2. VPS-релей — зашифрованный доступ вне дома без белого IP (https://<домен>).
 *  3. Telegram Bot API — резервный канал без VPS и без домашнего IP
 *     (команды /status, /sys, /screenshot, /files, /getfile, /heavy, отправка файлов).
 *
 * Также реализует нативный JS-мост window.NoahAndroid (TTS + голосовой ввод),
 * системный выбор файлов для PairDrop и загрузку артефактов/файлов.
 */
public class MainActivity extends Activity implements TextToSpeech.OnInitListener {

    private static final int REQ_SPEECH = 42;
    private static final int REQ_FILE_CHOOSER = 43;
    private static final int REQ_TG_FILE = 44;

    private static final String MODE_AUTO = "auto";
    private static final String MODE_LAN = "lan";
    private static final String MODE_RELAY = "relay";
    private static final String MODE_TG = "telegram";

    private SharedPreferences prefs;
    private WebView web;
    private TextToSpeech tts;
    private boolean ttsReady = false;
    private ValueCallback<Uri[]> fileCallback;
    private final ExecutorService bg = Executors.newCachedThreadPool();
    private final Handler ui = new Handler(Looper.getMainLooper());

    private String activeTransport = MODE_AUTO;
    private boolean tgPollingActive = false;
    private long tgOffset = 0L;
    private TextView tgLogView;
    private EditText tgInput;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("noah", MODE_PRIVATE);
        tts = new TextToSpeech(this, this);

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
    public void onInit(int status) {
        if (status == TextToSpeech.SUCCESS) {
            int res = tts.setLanguage(new Locale("ru", "RU"));
            ttsReady = (res != TextToSpeech.LANG_MISSING_DATA && res != TextToSpeech.LANG_NOT_SUPPORTED);
        }
    }

    @Override
    protected void onDestroy() {
        tgPollingActive = false;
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

    // ------------------------------------------------------- экран настройки

    private void showSetup(String error) {
        tgPollingActive = false;
        web = null;

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(Color.parseColor("#0F1420"));

        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(18);
        box.setPadding(pad, pad, pad, pad);

        TextView title = makeTitle(getString(R.string.title_setup), 20);
        box.addView(title);

        if (error != null && !error.isEmpty()) {
            TextView err = new TextView(this);
            err.setText(error);
            err.setTextColor(Color.parseColor("#F87171"));
            err.setPadding(0, dp(8), 0, dp(4));
            box.addView(err);
        }

        box.addView(makeLabel(getString(R.string.hint_mode)));
        final Spinner modeSpin = new Spinner(this);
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
        box.addView(modeSpin);

        final EditText edLan = addField(box, getString(R.string.hint_address),
                "192.168.1.5:8800", prefs.getString("host", ""));
        final EditText edRelay = addField(box, getString(R.string.hint_relay),
                "https://relay.example", prefs.getString("relay_url", ""));
        final EditText edToken = addField(box, getString(R.string.hint_token),
                "токен из data/noah.token", prefs.getString("token", ""));
        final EditText edRelayKey = addField(box, getString(R.string.hint_relay_key),
                "необязательно", prefs.getString("relay_key", ""));
        final EditText edTgToken = addField(box, getString(R.string.hint_tg_token),
                "123456:ABC...", prefs.getString("tg_token", ""));
        final EditText edTgChat = addField(box, getString(R.string.hint_tg_chat),
                "ваш numeric chat_id", prefs.getString("tg_chat_id", ""));

        Button connect = new Button(this);
        connect.setText(getString(R.string.connect));
        connect.setBackgroundColor(Color.parseColor("#4DABF7"));
        connect.setTextColor(Color.parseColor("#08111F"));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(16);
        connect.setLayoutParams(lp);
        connect.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                String lan = edLan.getText().toString().trim();
                String relay = edRelay.getText().toString().trim();
                String tok = edToken.getText().toString().trim();
                String rkey = edRelayKey.getText().toString().trim();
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
        LinearLayout waitBox = new LinearLayout(this);
        waitBox.setOrientation(LinearLayout.VERTICAL);
        waitBox.setGravity(Gravity.CENTER);
        waitBox.setBackgroundColor(Color.parseColor("#0F1420"));
        waitBox.setPadding(dp(24), dp(24), dp(24), dp(24));

        TextView msg = makeTitle(getString(R.string.connecting), 16);
        msg.setGravity(Gravity.CENTER);
        waitBox.addView(msg);

        Button btnCancel = makeMiniButton("⚙ Настройки");
        btnCancel.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                showSetup("");
            }
        });
        waitBox.addView(btnCancel);
        setContentView(waitBox);

        final String mode = prefs.getString("mode", MODE_AUTO);
        final String lanBase = NoahTransport.normalizeBaseUrl(prefs.getString("host", ""), "http", 8800);
        final String relayBase = NoahTransport.normalizeBaseUrl(prefs.getString("relay_url", ""), "https", 0);
        final String token = prefs.getString("token", "");
        final String relayKey = prefs.getString("relay_key", "");
        final String nodeId = prefs.getString("node_id", "default");
        final String tgToken = prefs.getString("tg_token", "");
        final String tgChat = prefs.getString("tg_chat_id", "");

        bg.execute(new Runnable() {
            @Override
            public void run() {
                if (MODE_TG.equals(mode)) {
                    ui.post(new Runnable() {
                        @Override
                        public void run() {
                            showTelegramFallback();
                        }
                    });
                    return;
                }

                if ((MODE_AUTO.equals(mode) || MODE_LAN.equals(mode)) && !lanBase.isEmpty()) {
                    if (NoahTransport.probeStatus(lanBase, token, "", nodeId, 1800)) {
                        ui.post(new Runnable() {
                            @Override
                            public void run() {
                                activeTransport = MODE_LAN;
                                openAssistant(lanBase, token, "", nodeId, "🟢 LAN");
                            }
                        });
                        return;
                    }
                }

                if ((MODE_AUTO.equals(mode) || MODE_RELAY.equals(mode)) && !relayBase.isEmpty()) {
                    if (NoahTransport.probeStatus(relayBase, token, relayKey, nodeId, 3500)) {
                        ui.post(new Runnable() {
                            @Override
                            public void run() {
                                activeTransport = MODE_RELAY;
                                openAssistant(relayBase, token, relayKey, nodeId, "🌐 VPS");
                            }
                        });
                        return;
                    }
                }

                if (MODE_AUTO.equals(mode) && !tgToken.isEmpty() && !tgChat.isEmpty()) {
                    ui.post(new Runnable() {
                        @Override
                        public void run() {
                            activeTransport = MODE_TG;
                            showTelegramFallback();
                        }
                    });
                    return;
                }

                // Если проверка не прошла (например самоподписанный сертификат или ПК спит),
                // в режиме прямого LAN/VPS пробуем открыть либо возвращаем ошибку
                ui.post(new Runnable() {
                    @Override
                    public void run() {
                        showSetup("ПК Ноя не ответил ни по LAN, ни по VPS-релею. "
                                + "Проверьте запуск пульта на ПК или заполните Telegram Bot API для резервного режима.");
                    }
                });
            }
        });
    }

    // ------------------------------------------------------- WebView ассистент

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    private void openAssistant(
            final String baseUrl, final String token, final String relayKey,
            final String nodeId, final String badgeText) {
        tgPollingActive = false;

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#0F1420"));

        // Верхняя компактная панель транспорта и быстрых действий
        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setPadding(dp(8), dp(6), dp(8), dp(6));
        bar.setBackgroundColor(Color.parseColor("#161D2E"));
        bar.setGravity(Gravity.CENTER_VERTICAL);

        TextView badge = new TextView(this);
        badge.setText("Ной · " + badgeText);
        badge.setTextColor(Color.parseColor("#4DABF7"));
        badge.setTextSize(14);
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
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

        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(true);
        web.addJavascriptInterface(new NoahJsBridge(), "NoahAndroid");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        WebResourceError error) {
                if (request.isForMainFrame()) {
                    ui.post(new Runnable() {
                        @Override
                        public void run() {
                            if (!prefs.getString("tg_token", "").isEmpty()
                                    && !prefs.getString("tg_chat_id", "").isEmpty()
                                    && MODE_AUTO.equals(prefs.getString("mode", MODE_AUTO))) {
                                showTelegramFallback();
                            } else {
                                showSetup("Связь с ПК потеряна (" + baseUrl + ").");
                            }
                        }
                    });
                }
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
        });

        web.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition,
                                        String mimetype, long contentLength) {
                try {
                    DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                    if (!token.isEmpty()) {
                        req.addRequestHeader("X-Noah-Token", token);
                    }
                    if (!relayKey.isEmpty()) {
                        req.addRequestHeader("X-Relay-Key", relayKey);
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
            web.loadUrl(NoahTransport.buildWebUrl(baseUrl, token, relayKey, nodeId));
        } catch (Exception e) {
            showSetup("Неверный адрес: " + e.getMessage());
        }
    }

    // ------------------------------------------------------- JS-мост Android

    final class NoahJsBridge {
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
    }

    // ------------------------------------------------------- резервный режим Telegram

    private void showTelegramFallback() {
        web = null;
        activeTransport = MODE_TG;
        final String botTok = prefs.getString("tg_token", "");
        final String chatId = prefs.getString("tg_chat_id", "");
        if (botTok.isEmpty() || chatId.isEmpty()) {
            showSetup("Укажите Telegram Bot Token и Chat ID для работы без VPS.");
            return;
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#0F1420"));

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setPadding(dp(10), dp(8), dp(10), dp(8));
        bar.setBackgroundColor(Color.parseColor("#161D2E"));
        bar.setGravity(Gravity.CENTER_VERTICAL);

        TextView title = new TextView(this);
        title.setText("Ной · ✈ Telegram-мост");
        title.setTextColor(Color.parseColor("#34D399"));
        title.setTextSize(14);
        title.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        bar.addView(title);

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

        // Кнопки быстрых команд владельца
        LinearLayout quick = new LinearLayout(this);
        quick.setOrientation(LinearLayout.HORIZONTAL);
        quick.setPadding(dp(8), dp(6), dp(8), dp(4));
        String[] cmds = {"/status", "/sys", "/screenshot", "/files", "/confirm"};
        for (final String cmd : cmds) {
            Button b = makeMiniButton(cmd);
            b.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    sendViaTelegram(cmd);
                }
            });
            quick.addView(b);
        }
        root.addView(quick);

        ScrollView logScroll = new ScrollView(this);
        tgLogView = new TextView(this);
        tgLogView.setTextColor(Color.parseColor("#E8ECF4"));
        tgLogView.setTextSize(14);
        tgLogView.setPadding(dp(12), dp(8), dp(12), dp(8));
        tgLogView.setText("Резервный канал Telegram Bot API активен.\n"
                + "Отправьте сообщение, команду (/status, /screenshot, /heavy ...) или файл в PairDrop.\n\n");
        logScroll.addView(tgLogView);
        root.addView(logScroll, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        LinearLayout inputRow = new LinearLayout(this);
        inputRow.setOrientation(LinearLayout.HORIZONTAL);
        inputRow.setPadding(dp(8), dp(6), dp(8), dp(8));

        Button btnFile = makeMiniButton("📎");
        btnFile.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                i.addCategory(Intent.CATEGORY_OPENABLE);
                i.setType("*/*");
                startActivityForResult(Intent.createChooser(i, "Отправить файл на ПК через Telegram"), REQ_TG_FILE);
            }
        });
        inputRow.addView(btnFile);

        tgInput = new EditText(this);
        tgInput.setHint("Сообщение или /команда…");
        tgInput.setTextColor(Color.WHITE);
        tgInput.setHintTextColor(Color.parseColor("#7D8590"));
        tgInput.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        inputRow.addView(tgInput);

        Button btnMic = makeMiniButton("🎙");
        btnMic.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                startSpeech();
            }
        });
        inputRow.addView(btnMic);

        Button btnSend = makeMiniButton("Отпр.");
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
        startTelegramPolling();
    }

    private void appendTgLog(final String line) {
        ui.post(new Runnable() {
            @Override
            public void run() {
                if (tgLogView != null) {
                    tgLogView.append(line + "\n");
                }
            }
        });
    }

    private void sendViaTelegram(final String text) {
        final String botTok = prefs.getString("tg_token", "");
        final String chatId = prefs.getString("tg_chat_id", "");
        appendTgLog("Я: " + text);
        bg.execute(new Runnable() {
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
        tgPollingActive = true;
        ui.postDelayed(new Runnable() {
            @Override
            public void run() {
                startTelegramPollIteration();
            }
        }, 1200);
    }

    private void startTelegramPollIteration() {
        if (!tgPollingActive) {
            return;
        }
        final String botTok = prefs.getString("tg_token", "");
        final String chatId = prefs.getString("tg_chat_id", "");
        bg.execute(new Runnable() {
            @Override
            public void run() {
                NoahTransport.TgResult r = NoahTransport.pollTelegramUpdates(botTok, chatId, tgOffset);
                if (r.ok) {
                    tgOffset = r.nextOffset;
                    for (NoahTransport.TgMessage m : r.messages) {
                        if (m.fromBot) {
                            appendTgLog("Ной: " + m.text);
                        }
                    }
                }
                if (tgPollingActive) {
                    ui.postDelayed(new Runnable() {
                        @Override
                        public void run() {
                            startTelegramPollIteration();
                        }
                    }, 3500);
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
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);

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
        appendTgLog("📤 Загружаю «" + fname + "» в Telegram…");
        bg.execute(new Runnable() {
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

    // ------------------------------------------------------- UI helpers & back

    private TextView makeTitle(String txt, int sp) {
        TextView tv = new TextView(this);
        tv.setText(txt);
        tv.setTextColor(Color.parseColor("#E8ECF4"));
        tv.setTextSize(sp);
        return tv;
    }

    private TextView makeLabel(String txt) {
        TextView tv = new TextView(this);
        tv.setText(txt);
        tv.setTextColor(Color.parseColor("#A5B4CF"));
        tv.setTextSize(13);
        tv.setPadding(0, dp(12), 0, dp(4));
        return tv;
    }

    private EditText addField(LinearLayout box, String label, String hint, String value) {
        box.addView(makeLabel(label));
        EditText ed = new EditText(this);
        ed.setSingleLine(true);
        ed.setHint(hint);
        ed.setText(value);
        ed.setTextColor(Color.WHITE);
        ed.setHintTextColor(Color.parseColor("#6B7280"));
        ed.setBackgroundColor(Color.parseColor("#0B1119"));
        ed.setPadding(dp(10), dp(10), dp(10), dp(10));
        box.addView(ed);
        return ed;
    }

    private Button makeMiniButton(String txt) {
        Button b = new Button(this);
        b.setText(txt);
        b.setAllCaps(false);
        b.setTextSize(12);
        b.setTextColor(Color.parseColor("#E8ECF4"));
        b.setBackgroundColor(Color.parseColor("#25314D"));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.leftMargin = dp(4);
        b.setLayoutParams(lp);
        b.setPadding(dp(8), dp(4), dp(8), dp(4));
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
