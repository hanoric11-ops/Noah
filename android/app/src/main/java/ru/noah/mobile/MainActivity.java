package ru.noah.mobile;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Bundle;
import android.speech.RecognizerIntent;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.net.URLEncoder;
import java.util.ArrayList;

/**
 * Ассистент Ной на Android (v0.36.0).
 *
 * Мобильное окно Ноя: WebView открывает страницу пульта noah/remote,
 * запущенную на ПК (python -m noah.remote, порт 8800 по умолчанию).
 * Чат, быстрые команды, общая память и действия работают через страницу;
 * голосовой ввод — системное распознавание Android, сказанное
 * подставляется в поле чата страницы и отправляется Ною.
 *
 * Первый запуск: экран настройки — адрес ПК (IP:порт) и токен шины
 * (data/noah.token на ПК). Токен передаётся в URL (?token=...) — так
 * страница получает его и сама подписывает запросы заголовком
 * X-Noah-Token (сервер принимает оба варианта; header — основной).
 */
public class MainActivity extends Activity {

    private static final int REQ_SPEECH = 42;

    private SharedPreferences prefs;
    private WebView web;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("noah", MODE_PRIVATE);
        String host = prefs.getString("host", "");
        String token = prefs.getString("token", "");
        if (host.isEmpty()) {
            showSetup("");
        } else {
            openAssistant(host, token);
        }
    }

    // ------------------------------------------------------- экран настройки

    private void showSetup(String error) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(20);
        box.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText(getString(R.string.title_setup));
        title.setTextSize(20);
        box.addView(title);

        TextView hintAddress = new TextView(this);
        hintAddress.setText(getString(R.string.hint_address));
        hintAddress.setPadding(0, dp(16), 0, dp(4));
        box.addView(hintAddress);

        final EditText address = new EditText(this);
        address.setSingleLine(true);
        address.setHint("192.168.1.5:8800");
        address.setText(prefs.getString("host", ""));
        box.addView(address);

        TextView hintToken = new TextView(this);
        hintToken.setText(getString(R.string.hint_token));
        hintToken.setPadding(0, dp(16), 0, dp(4));
        box.addView(hintToken);

        final EditText token = new EditText(this);
        token.setSingleLine(true);
        token.setHint("токен");
        token.setText(prefs.getString("token", ""));
        box.addView(token);

        TextView err = new TextView(this);
        if (error != null && !error.isEmpty()) {
            err.setText(error);
            err.setTextColor(Color.parseColor("#c62828"));
            err.setPadding(0, dp(12), 0, 0);
            box.addView(err);
        }

        Button connect = new Button(this);
        connect.setText(getString(R.string.connect));
        connect.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                String host = address.getText().toString().trim();
                String tok = token.getText().toString().trim();
                if (host.isEmpty()) {
                    Toast.makeText(MainActivity.this,
                            getString(R.string.err_empty_address), Toast.LENGTH_SHORT).show();
                    return;
                }
                // голый IP → порт пульта по умолчанию (DEFAULT_PORT в noah/remote)
                if (!host.contains(":")) {
                    host = host + ":8800";
                }
                prefs.edit().putString("host", host).putString("token", tok).apply();
                openAssistant(host, tok);
            }
        });
        box.addView(connect);

        setContentView(box);
    }

    // ------------------------------------------------------- ассистент

    @SuppressLint("SetJavaScriptEnabled")
    private void openAssistant(String host, String token) {
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        WebResourceError error) {
                // сетевая ошибка (ПК выключен / не тот IP) — вернёмся к настройке
                if (request.isForMainFrame()) {
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            web = null;
                            showSetup("Не удалось связаться с Ноем по адресу "
                                    + prefs.getString("host", "") + ". Проверьте, что "
                                    + "на ПК запущен пульт: python -m noah.remote");
                        }
                    });
                }
            }
        });
        setContentView(web, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        try {
            String url = "http://" + host + "/?token="
                    + URLEncoder.encode(token, "UTF-8");
            web.loadUrl(url);
        } catch (Exception e) {
            web = null;
            showSetup("Неверный адрес: " + e.getMessage());
        }
    }

    // ------------------------------------------------------- голосовой ввод

    private void startSpeech() {
        if (web == null) {
            return;
        }
        Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ru-RU");
        intent.putExtra(RecognizerIntent.EXTRA_PROMPT,
                getString(R.string.speech_prompt));
        try {
            startActivityForResult(intent, REQ_SPEECH);
        } catch (Exception e) {
            Toast.makeText(this, getString(R.string.speech_unavailable),
                    Toast.LENGTH_SHORT).show();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_SPEECH || resultCode != RESULT_OK || data == null) {
            return;
        }
        ArrayList<String> results = data.getStringArrayListExtra(
                RecognizerIntent.EXTRA_RESULTS);
        if (results == null || results.isEmpty() || results.get(0).trim().isEmpty()) {
            return;
        }
        String text = JSONObject.quote(results.get(0).trim());
        // подставляем сказанное в поле чата мобильной страницы и отправляем
        web.evaluateJavascript(
                "(function(){var q=document.getElementById('q');"
                        + "if(q){q.value=" + text + ";"
                        + "if(typeof send==='function'){send();}}})();", null);
    }

    // ------------------------------------------------------- навигация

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
