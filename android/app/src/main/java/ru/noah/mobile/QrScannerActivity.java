package ru.noah.mobile;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.os.Bundle;
import android.util.Log;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.google.zxing.BarcodeFormat;
import com.journeyapps.barcodescanner.CameraPreview;
import com.journeyapps.barcodescanner.DecoratedBarcodeView;
import com.journeyapps.barcodescanner.DefaultDecoderFactory;

import java.util.Collections;

/** Camera-only QR capture. Pairing validation and consent stay in MainActivity. */
public final class QrScannerActivity extends Activity {
    static final String EXTRA_QR = "ru.noah.mobile.SCANNED_QR";
    static final String EXTRA_ERROR = "ru.noah.mobile.SCAN_ERROR";
    private static final int REQ_CAMERA = 1;
    private static final String TAG = "NoahQrScanner";

    private DecoratedBarcodeView scanner;
    private TextView status;
    private boolean resumed;
    private boolean requestingPermission;
    private boolean completed;
    private boolean cameraStarted;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setResult(RESULT_CANCELED);
        requestingPermission = state != null && state.getBoolean("requestingCamera");
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (!getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            fail("На телефоне нет доступной камеры.", null);
            return;
        }
        try {
            LinearLayout layout = new LinearLayout(this);
            layout.setOrientation(LinearLayout.VERTICAL);
            layout.setBackgroundColor(Color.parseColor("#0B0A14"));
            status = new TextView(this);
            status.setTextColor(Color.WHITE);
            status.setTextSize(17);
            int pad = (int) (16 * getResources().getDisplayMetrics().density + .5f);
            status.setPadding(pad, pad, pad, pad);
            status.setText("Открываем камеру Ноя…");
            layout.addView(status, new LinearLayout.LayoutParams(-1, -2));
            scanner = new DecoratedBarcodeView(this);
            scanner.setStatusText("");
            scanner.setDecoderFactory(new DefaultDecoderFactory(Collections.singleton(BarcodeFormat.QR_CODE)));
            layout.addView(scanner, new LinearLayout.LayoutParams(-1, 0, 1));
            Button cancel = new Button(this);
            cancel.setText("Отмена сканирования");
            cancel.setAllCaps(false);
            cancel.setOnClickListener(v -> finish());
            layout.addView(cancel, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, -2));
            scanner.getBarcodeView().addStateListener(new CameraPreview.StateListener() {
                @Override public void previewSized() { }
                @Override public void previewStarted() {
                    if (!completed && resumed) status.setText("Наведите камеру на QR на экране Ноя");
                }
                @Override public void previewStopped() { }
                @Override public void cameraClosed() { }
                @Override public void cameraError(Exception error) {
                    if (resumed) fail("Не удалось открыть камеру. Закройте другие приложения с камерой и попробуйте снова.", error);
                }
            });
            setContentView(layout);
        } catch (RuntimeException error) {
            fail("Не удалось запустить сканер QR.", error);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        if (completed || isFinishing() || scanner == null) return;
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            openCamera();
        } else if (!requestingPermission) {
            requestingPermission = true;
            try {
                requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA);
            } catch (RuntimeException error) {
                fail("Не удалось запросить доступ к камере.", error);
            }
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        out.putBoolean("requestingCamera", requestingPermission);
        super.onSaveInstanceState(out);
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request != REQ_CAMERA || isFinishing()) return;
        requestingPermission = false;
        if (results.length == 0 || results[0] != PackageManager.PERMISSION_GRANTED) {
            fail("Чтобы сканировать QR, разрешите Ною доступ к камере в настройках Android.", null);
        } else if (resumed) {
            openCamera();
        }
    }

    private void openCamera() {
        if (scanner == null || completed || isFinishing() || cameraStarted) return;
        cameraStarted = true;
        try {
            scanner.decodeSingle(result -> {
                if (completed || !resumed || isFinishing() || result == null) return;
                String value = result.getText();
                if (value == null || value.isEmpty()) {
                    fail("Не удалось прочитать QR. Попробуйте снова.", null);
                    return;
                }
                completed = true;
                setResult(RESULT_OK, new Intent().putExtra(EXTRA_QR, value));
                finish();
            });
            scanner.resume();
        } catch (RuntimeException error) {
            fail("Не удалось открыть камеру для QR.", error);
        }
    }

    @Override
    protected void onPause() {
        resumed = false;
        cameraStarted = false;
        if (scanner != null) {
            try {
                scanner.pauseAndWait();
            } catch (RuntimeException error) {
                if (!isFinishing()) fail("Не удалось освободить камеру. Попробуйте снова.", error);
            }
        }
        super.onPause();
    }

    private void fail(String message, Exception error) {
        if (completed || isFinishing()) return;
        completed = true;
        if (error != null) Log.w(TAG, "Capture failed: " + error.getClass().getSimpleName());
        setResult(RESULT_CANCELED, new Intent().putExtra(EXTRA_ERROR, message));
        finish();
    }
}
