"""Зрение Ной (Фаза 4): наблюдение за экраном — локально и экономно.

Как это работает (как у «живых» ассистентов):
  • каждые watch_interval_sec секунд делаем КАРЛИКОВЫЙ снимок экрана
    (уменьшенная чёрно-белая миниатюра ~320 px) и сравниваем с предыдущим;
  • если картинка изменилась сильнее порога — фиксируем событие и обновляем
    «последний вид экрана» (data/screen/latest.jpg, уменьшенный, для памяти);
  • к мозгу наблюдатель НИКОГДА не обращается сам — он только «глаз».
    Анализ (что на экране) запускается только когда вы спросили
    («что тут?», «что на экране?»), и происходит СТРОГО локально:
    Ollama-модель зрения (moondream / llava / minicpm-v) или встроенный
    OCR Windows как запасной вариант. Ни один пиксель не покидает компьютер.

Нагрузка: один карликовый снимок раз в ~20 секунд — доли процента CPU,
без обращений к нейросети в простое.
"""
import base64
import logging
import sys
import threading
import time
from collections import deque
from pathlib import Path

log = logging.getLogger("noah.screensense")

# «Что на экране?» — фразы, по которым ядро включает зрение, не дожидаясь,
# пока мозг решит вызвать действие (надёжный быстрый путь).
SCREEN_INTENT_RE = None  # компилируется в core.py (импорт здесь — циклический)

DEFAULTS = {
    "enabled": True,
    "watch_interval_sec": 20,     # период «взгляда» на экран
    "change_threshold": 8.0,      # 0..100: насколько должна смениться картинка
    "max_events": 60,             # сколько последних изменений помнить
    "vision_enabled": True,       # анализ через локальную модель зрения
    "vision_model": "auto",       # auto (под железо: qwen25-vl-3b-vision / smolvlm-500m-vision) или конкретная модель
}


class ScreenWatcher:
    """Фоновый «глаз»: следит, меняется ли картинка на экране."""

    def __init__(self, cfg: dict, data_dir: Path, on_change=None):
        sc_cfg = dict(DEFAULTS)
        sc_cfg.update((cfg or {}).get("screensense") or {})
        self.cfg = sc_cfg
        self.enabled = bool(sc_cfg.get("enabled", True))
        self.interval = max(5, int(sc_cfg.get("watch_interval_sec", 20)))
        self.threshold = float(sc_cfg.get("change_threshold", 8.0))
        self.max_events = int(sc_cfg.get("max_events", 60))

        self.data_dir = Path(data_dir)
        self.screen_dir = self.data_dir / "screen"
        self.on_change = on_change  # callback(ts: float, diff: float)

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._prev_thumb = None            # PIL Image (L) предыдущего взгляда
        self._events: deque[float] = deque(maxlen=self.max_events)  # ts изменений
        self._total_changes = 0
        self._last_change_ts = 0.0
        self._failed = False               # True, если снимки недоступны

    # ------------------------------------------------------------ управление
    def start(self) -> None:
        if not self.enabled:
            log.info("Зрение выключено в настройках (screensense.enabled=false)")
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._failed = False
        self._thread = threading.Thread(target=self._loop, daemon=True, name="screen-watcher")
        self._thread.start()
        log.info("Наблюдатель экрана запущен (каждые %d с, порог %.1f)", self.interval, self.threshold)

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        """Non-secret runtime snapshot for diagnostics."""
        thread = getattr(self, "_thread", None)
        running = bool(thread is not None and thread.is_alive())
        failed = bool(getattr(self, "_failed", False))
        enabled = bool(getattr(self, "enabled", False))
        return {
            "name": "screenwatcher",
            "kind": "component",
            "running": running,
            "ready": bool(enabled and not failed),
            "enabled": enabled,
            "last_error": "unavailable" if failed else None,
        }

    # ------------------------------------------------------------ цикл взгляда
    def _loop(self) -> None:
        try:
            import PIL.Image as _pil_img  # noqa: F401
            del _pil_img
        except Exception as e:
            log.warning("Зрение недоступно (нет Pillow): %s", e)
            self._failed = True
            return

        # первый взгляд сразу, дальше — по интервалу; не умираем из-за единичного сбоя захвата (UAC/блокировка)
        consec_fails = 0
        while not self._stop.is_set():
            try:
                thumb = self._capture_thumb()
                if thumb is not None:
                    consec_fails = 0
                    self._failed = False
                    with self._lock:
                        prev = self._prev_thumb
                        self._prev_thumb = thumb
                    if prev is not None:
                        diff = images_diff(prev, thumb)
                        if diff >= self.threshold:
                            now = time.time()
                            with self._lock:
                                self._events.append(now)
                                self._total_changes += 1
                                self._last_change_ts = now
                            self._save_latest()
                            log.debug("Экран изменился (diff=%.1f)", diff)
                            if self.on_change:
                                try:
                                    self.on_change(now, diff)
                                except Exception:
                                    pass
                else:
                    consec_fails += 1
                    if consec_fails >= 3:
                        self._failed = True
            except Exception:
                consec_fails += 1
                if consec_fails == 1:
                    log.exception("Сбой взгляда на экран — повторю позже")
                if consec_fails >= 3:
                    self._failed = True
            self._stop.wait(self.interval)

    def _tick(self) -> None:
        thumb = self._capture_thumb()
        if thumb is None:
            return
        with self._lock:
            prev = self._prev_thumb
            self._prev_thumb = thumb
        if prev is None:
            return  # первая точка сравнения — просто запомнили
        diff = images_diff(prev, thumb)
        if diff >= self.threshold:
            now = time.time()
            with self._lock:
                self._events.append(now)
                self._total_changes += 1
                self._last_change_ts = now
            # обновляем «последний вид экрана» (уменьшенный JPEG) — только на изменении
            self._save_latest()
            log.debug("Экран изменился (diff=%.1f)", diff)
            if self.on_change:
                try:
                    self.on_change(now, diff)
                except Exception:
                    pass

    # ------------------------------------------------------------ съёмка
    @staticmethod
    def _grab_pil_image():
        """Снять экран через mss, либо fallback на PIL.ImageGrab."""
        from PIL import Image
        try:
            import mss
            with (getattr(mss, "MSS", None) or mss.mss)() as sct:
                mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                raw = sct.grab(mon)
                return Image.frombytes("RGB", raw.size, raw.rgb)
        except Exception:
            pass
        try:
            from PIL import ImageGrab
            return ImageGrab.grab()
        except Exception:
            return None

    def _capture_thumb(self):
        """Карликовый ч/б снимок экрана (для сравнения). None, если не вышло."""
        try:
            img = self._grab_pil_image()
        except Exception as e:
            if not self._failed:
                log.warning("Не удалось снять экран: %s", e)
            return None
        if img is None:
            return None
        self._failed = False
        return to_thumb(img)

    def _capture_full(self, save_path: Path) -> Path | None:
        """Полный снимок экрана в файл (JPEG, уменьшенный до 1280 px по ширине)."""
        img = None
        try:
            img = self._grab_pil_image()
        except Exception as e:
            log.debug("screen capture failed: %s", e)
            img = None
        if img is None and sys.platform != "win32":
            import shutil as _sh
            import subprocess as _sp
            tmp_png = save_path.with_suffix(".tmp.png")
            save_path.parent.mkdir(parents=True, exist_ok=True)
            for cmd in (
                ["grim", str(tmp_png)],
                ["gnome-screenshot", "-f", str(tmp_png)],
                ["scrot", str(tmp_png)],
            ):
                if _sh.which(cmd[0]):
                    try:
                        _sp.run(cmd, capture_output=True, timeout=15)
                        if tmp_png.exists():
                            from PIL import Image
                            img = Image.open(tmp_png).convert("RGB")
                            break
                    except Exception:
                        pass
            try:
                tmp_png.unlink(missing_ok=True)
            except Exception:
                pass
        if img is None:
            return None
        if img.width > 1280:
            h = int(img.height * 1280 / img.width)
            img = img.resize((1280, h))
        save_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            img.convert("RGB").save(save_path, "JPEG", quality=85)
        except Exception:
            save_path = save_path.with_suffix(".png")
            img.save(save_path)
        return save_path

    def _save_latest(self) -> None:
        try:
            self._capture_full(self.screen_dir / "latest.jpg")
        except Exception:
            pass

    # ------------------------------------------------------------ информация
    def snapshot_info(self) -> dict:
        """Сводка для панели/статистики."""
        hour_ago = time.time() - 3600
        with self._lock:
            per_hour = sum(1 for ts in self._events if ts >= hour_ago)
            last = self._last_change_ts
        watching = self.enabled and self._thread is not None and not self._failed
        return {
            "enabled": self.enabled,
            "watching": watching,
            "changes_per_hour": per_hour,
            "total_changes": self._total_changes,
            "last_change_ts": last,
            "interval_sec": self.interval,
        }

    def activity_profile(self, now_ts: float | None = None) -> dict:
        """Лёгкий профиль экранной активности для проактивной заботы (без LLM)."""
        now = float(now_ts if now_ts is not None else time.time())
        hour_ago = now - 3600.0
        five_min_ago = now - 300.0
        with self._lock:
            per_hour = sum(1 for ts in self._events if ts >= hour_ago)
            per_5m = sum(1 for ts in self._events if ts >= five_min_ago)
            last = float(self._last_change_ts or 0.0)
            total = int(self._total_changes or 0)
        stagnant_min = int(max(0.0, (now - last) // 60.0)) if (last > 0.0 and total > 0) else 0
        if per_5m >= 12:
            state = "burst"
        elif stagnant_min >= 45:
            state = "stagnant"
        elif per_hour > 0:
            state = "steady"
        else:
            state = "idle"
        return {
            "state": state,
            "changes_per_hour": per_hour,
            "changes_last_5m": per_5m,
            "stagnant_min": stagnant_min,
            "total_changes": total,
            "watching": bool(self.enabled and not self._failed),
        }

    # ------------------------------------------------------------ анализ экрана
    def describe_image(self, image_path: str | Path, question: str = "",
                       base_url: str = "http://localhost:11434") -> str:
        """Локальный анализ выбранного файла изображения (VLM или OCR)."""
        path = Path(str(image_path or "")).expanduser()
        if not path.is_file():
            return "Файл изображения не найден."
        if self.cfg.get("vision_enabled", True):
            answer = self._vision_local_llamacpp(path, question)
            if answer:
                return answer
            answer = self._vision(path, question, base_url)
            if answer:
                return answer
        ocr = self._ocr(path)
        if ocr:
            return "Текст, распознанный на изображении (локальный OCR):\n" + ocr
        return "Изображение приложено, но локальная модель зрения не загружена и текст на нём не распознан."

    def describe(self, question: str = "", base_url: str = "http://localhost:11434") -> str:
        """«Что на экране?» — снимок + ЛОКАЛЬНЫЙ анализ.

        Порядок:
          1) локальный VLM-сервер Ноя (llama-server с --mmproj на базе
             Qwen2.5-VL-3B или SmolVLM-500M — автоподъём без Ollama);
          2) внешний/локальный сервер Ollama (если указан и отвечает);
          3) встроенный OCR (WinRT OCR / tesseract).
        """
        now_png = self.screen_dir / "now.jpg"
        path = self._capture_full(now_png)
        if path is None or not path.exists():
            return ("Не удалось снять экран прямо сейчас "
                    "(возможно, нет доступа к рабочему столу).")

        if self.cfg.get("vision_enabled", True):
            answer = self._vision_local_llamacpp(path, question)
            if answer:
                return answer
            answer = self._vision(path, question, base_url)
            if answer:
                return answer
        ocr = self._ocr(path)
        if ocr:
            head = "Вот что я прочитал на экране (локальный OCR):\n"
            return head + ocr
        return (
            "Пока не могу разобрать экран: локальная модель зрения ещё не "
            "загружена, а текст через OCR не найден.\n"
            "Ной может сам скачать компактную модель зрения под ваше железо "
            "(SmolVLM 500M или Qwen2.5-VL 3B) — откройте Настройки → Модели "
            "или нажмите «Подобрать и скачать всё»."
        )

    def _vision_local_llamacpp(self, img_path: Path, question: str) -> str:
        """Локальный VLM через встроенный llama-server (--mmproj)."""
        try:
            from noah.llama_server import ensure_vision_server
            res = ensure_vision_server(str(self.cfg.get("vision_model", "") or ""))
            if not res.get("ok") or not res.get("base_url"):
                return ""
            return self._vision_openai_v1(
                img_path,
                question,
                base_url=str(res["base_url"]),
                model=str(res.get("model") or "vision"),
            )
        except Exception:
            return ""

    def _vision_openai_v1(self, img_path: Path, question: str, *, base_url: str, model: str) -> str:
        try:
            import requests
        except Exception:
            return ""
        prompt = (question or "").strip() or (
            "Опиши по-русски, что сейчас на экране компьютера: какие окна или программы "
            "открыты, что на них видно. Кратко, 2-4 предложения, по делу."
        )
        try:
            b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
        except Exception:
            return ""
        oa_url = base_url.rstrip("/")
        if not oa_url.endswith("/chat/completions"):
            if oa_url.endswith("/v1"):
                oa_url += "/chat/completions"
            else:
                oa_url += "/v1/chat/completions"
        oa_payload = {
            "model": model,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            }],
            "stream": False,
            "temperature": 0.4,
            "max_tokens": 512,
        }
        try:
            r2 = requests.post(oa_url, json=oa_payload, timeout=180)
            if r2.status_code == 200:
                choices = r2.json().get("choices") or []
                if choices:
                    return str((choices[0].get("message") or {}).get("content") or "").strip()
        except Exception:
            return ""
        return ""

    # --- локальная модель зрения (Ollama или локальный OpenAI-compatible сервер) ---
    def _vision(self, img_path: Path, question: str, base_url: str) -> str:
        try:
            import requests
        except Exception:
            return ""
        model = str(self.cfg.get("vision_model", "moondream") or "moondream").strip()
        if model == "auto":
            model = "moondream"
        prompt = (question or "").strip() or (
            "Опиши по-русски, что сейчас на экране компьютера: какие окна или программы "
            "открыты, что на них видно. Кратко, 2-4 предложения, по делу."
        )
        try:
            b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
        except Exception:
            return ""
        url = base_url.rstrip("/") + "/api/chat"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt, "images": [b64]}],
            "stream": False,
            "options": {"num_ctx": 2048, "temperature": 0.4},
        }
        try:
            r = requests.post(url, json=payload, timeout=180)
            if r.status_code == 200:
                txt = (r.json().get("message") or {}).get("content", "").strip()
                if txt:
                    return txt
            if r.status_code in (404, 405):
                return self._vision_openai_v1(img_path, question, base_url=base_url, model=model)
        except Exception:
            return ""  # локальный сервер не запущен — тихо уходим к OCR
        return ""

    # --- встроенный OCR (Windows WinRT OCR или Linux tesseract) ---
    @staticmethod
    def _prepare_ocr_image(img_path: Path) -> tuple[Path, bool]:
        """Подготовить снимок для точного OCR: авто-инверсия тёмного фона, контраст, 2x апскейл."""
        try:
            from PIL import Image, ImageEnhance, ImageOps, ImageStat
            with Image.open(img_path) as im:
                gray = im.convert("L")
                mean_luma = float(ImageStat.Stat(gray).mean[0])
                # Темная тема (белый текст на тёмном фоне): WinRT/Tesseract на порядок точнее на светлом фоне
                if mean_luma < 135.0:
                    gray = ImageOps.invert(gray)
                gray = ImageOps.autocontrast(gray, cutoff=1)
                w, h = gray.size
                if max(w, h) < 2200:
                    scale = 2.0 if max(w, h) < 1200 else 1.5
                    resamp = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
                    gray = gray.resize((max(1, int(w * scale)), max(1, int(h * scale))), resamp)
                gray = ImageEnhance.Sharpness(gray).enhance(1.8)
                tmp = img_path.with_name(f".ocr_prep_{img_path.stem}.png")
                gray.save(tmp, "PNG")
                return tmp, True
        except Exception:
            return img_path, False

    def _ocr(self, img_path: Path) -> str:
        import shutil
        import subprocess
        import sys
        prep_path, is_tmp = self._prepare_ocr_image(img_path)
        try:
            if sys.platform != "win32":
                tess = shutil.which("tesseract")
                if not tess:
                    return ""
                for langs in ("rus+eng", "eng"):
                    try:
                        r = subprocess.run(
                            [tess, str(prep_path), "stdout", "-l", langs, "--psm", "6"],
                            capture_output=True, timeout=45,
                        )
                        if r.returncode == 0:
                            txt = r.stdout.decode("utf-8", errors="replace").strip()
                            if txt:
                                return txt[:4000]
                    except Exception:
                        pass
                return ""
            ps = r'''
$ErrorActionPreference = 'Stop'
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
  $null = [Windows.Storage.StorageFile,Windows.Foundation,ContentType=WindowsRuntime]
  $null = [Windows.Globalization.Language,Windows.Foundation,ContentType=WindowsRuntime]
  $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
      $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
      $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
  function Await($op, $type) {
    $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $t.Wait(-1) | Out-Null
    $t.Result
  }
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
  if (-not $engine) { Write-Output 'OCR_ENGINE_MISSING'; exit }
  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('%PATH%')) ([Windows.Storage.StorageFile])
  $stream = Await ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
  $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bmp = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
  $lines = ($res.Lines | ForEach-Object { $_.Text }) -join "`n"
  if ($lines) { Write-Output $lines } else { Write-Output $res.Text }
} catch {
  Write-Output ('OCR_ERROR: ' + $_.Exception.Message)
}
'''.replace("%PATH%", str(prep_path).replace("'", "''"))
            try:
                r = subprocess.run(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                    capture_output=True, timeout=60,
                )
                out = r.stdout.decode("utf-8", errors="replace").strip()
            except Exception as e:
                log.warning("OCR не удался: %s", e)
                return ""
            if not out or out.startswith("OCR_ENGINE_MISSING") or out.startswith("OCR_ERROR"):
                return ""
            return out[:4000]
        finally:
            if is_tmp:
                try:
                    prep_path.unlink(missing_ok=True)
                except Exception:
                    pass


# ------------------------------------------------------------------ утилиты
def to_thumb(img, width: int = 320):
    """Миниатюра для сравнения: ч/б, ширина 320 px."""
    if img.width > width:
        h = max(1, int(img.height * width / img.width))
        img = img.resize((width, h))
    return img.convert("L")


def images_diff(a, b) -> float:
    """Средняя разница двух ч/б миниатюр, приведённая к шкале 0..100."""
    from PIL import ImageChops, ImageStat
    if a.size != b.size:
        b = b.resize(a.size)
    diff = ImageChops.difference(a, b)
    mean = sum(ImageStat.Stat(diff).mean) / len(ImageStat.Stat(diff).mean)
    return mean / 255.0 * 100.0
