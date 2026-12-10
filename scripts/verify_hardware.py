#!/usr/bin/env python3
"""Комплексная проверка Ноя на реальном ПК (GPU CUDA, PySide6 панель, Web3D Avatar,
PrismML llama-server, аудио-тракт, действия REGISTRY, навыки SKILL.md, RemoteServer, selfdev, mail).

Скрипт предназначен как для локального запуска на ПК, так и для GitHub Actions
self-hosted runner. Все настройки/БД пишутся в изолированную папку NOAH_DATA_DIR
(не трогает пользовательский конфиг в AppData / ~/.config).

Переменные окружения (опционально):
  NOAH_CI_CACHE           Папка постоянного кэша (PrismML бинарники, модели .gguf)
  VERIFY_SETUP_PRISMML    "1" (по умолч.) — скачать и проверить бинарник PrismML
  VERIFY_DOWNLOAD_BONSAI  "1" — скачать Ternary-Bonsai-2.5-27B-Q2_0.gguf (~7.67 ГБ)
                          и замерить реальный VRAM/RAM offload
  VERIFY_RUN_SERVER_TEST  "1" (по умолч.) — если в кэше есть .gguf, поднять
                          llama-server и замерить nvidia-smi + /v1/chat/completions
  VERIFY_VOLUME_STEP_PROBE "1" — временно выполнить реальный шаг громкости ±5%
                          и восстановить исходный уровень (пропускает mute)
  VERIFY_ARTIFACTS_DIR    Куда сохранять отчёт и PNG-скриншоты (по умолч. ci_artifacts)
"""
from __future__ import annotations

import base64
import inspect
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _flag(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def verify_volume_step_roundtrip(get_level, adjust_step, set_level) -> dict:
    """Проверить реальный шаг ±5 и вернуть системную громкость к исходной.

    Функция вызывается только при явном VERIFY_VOLUME_STEP_PROBE=1. Если звук
    заглушён, тест пропускается: set_volume может снять mute, и это было бы
    нежелательным побочным эффектом.
    """
    try:
        before = get_level()
    except Exception as exc:
        return {"ok": False, "error": f"не удалось прочитать исходный уровень: {exc}"}
    if not isinstance(before, dict) or not before.get("ok"):
        error = before.get("error", "не удалось прочитать") if isinstance(before, dict) else "не удалось прочитать"
        return {"ok": False, "error": f"не удалось прочитать исходный уровень: {error}"}
    try:
        original = int(before.get("level"))
    except (TypeError, ValueError, OverflowError):
        return {"ok": False, "error": "исходный уровень не является числом"}
    if not 0 <= original <= 100:
        return {"ok": False, "error": f"исходный уровень вне 0..100: {original}"}
    if bool(before.get("muted")):
        return {
            "ok": True,
            "skipped": True,
            "start": original,
            "error": "система заглушена; изменение пропущено, чтобы сохранить mute",
        }

    delta = 5 if original <= 95 else -5
    target = max(0, min(100, original + delta))
    step_ok = False
    observed = None
    step_error = ""
    try:
        result = adjust_step(delta)
        after = get_level()
        if isinstance(after, dict) and after.get("ok"):
            observed = int(after.get("level"))
        step_ok = bool(
            isinstance(result, dict)
            and result.get("ok")
            and int(result.get("level")) == target
            and observed == target
        )
        if not step_ok:
            detail = result.get("error") if isinstance(result, dict) else "нет результата шага"
            step_error = str(detail or f"ожидалось {target}%, прочитано {observed}%")
    except Exception as exc:
        step_error = f"{type(exc).__name__}: {exc}"

    restore_ok = False
    restored_level = None
    restore_error = ""
    # Даже если шаг сообщил об ошибке, он мог успеть изменить устройство;
    # поэтому безусловно восстанавливаем исходный целочисленный уровень.
    for _attempt in range(2):
        try:
            write_result = set_level(original)
            write_text = str(write_result or "").strip().lower()
            write_ok = bool(write_text) and not write_text.startswith(("ошибка", "не удалось"))
            restored = get_level()
            if isinstance(restored, dict) and restored.get("ok"):
                restored_level = int(restored.get("level"))
                if write_ok and restored_level == original:
                    restore_ok = True
                    break
            restore_error = str(
                (restored.get("error") if isinstance(restored, dict) else "")
                or write_result
                or f"уровень после восстановления: {restored_level}%"
            )
        except Exception as exc:
            restore_error = f"{type(exc).__name__}: {exc}"

    return {
        "ok": step_ok and restore_ok,
        "skipped": False,
        "start": original,
        "delta": delta,
        "target": target,
        "observed": observed,
        "restored": restore_ok,
        "restored_level": restored_level,
        "step_error": step_error,
        "restore_error": restore_error,
    }


def _run_cmd(cmd: list[str], timeout: int = 20) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
        return p.returncode, out
    except Exception as exc:
        return -1, f"{type(exc).__name__}: {exc}"


def _nvidia_smi_snapshot() -> dict:
    if not shutil.which("nvidia-smi"):
        return {"available": False, "detail": "nvidia-smi не найден в PATH"}
    rc, out = _run_cmd([
        "nvidia-smi",
        "--query-gpu=name,driver_version,memory.total,memory.used,memory.free,utilization.gpu",
        "--format=csv,noheader,nounits",
    ])
    _rc_v, out_v = _run_cmd(["nvidia-smi"])
    cuda_ver = ""
    for line in out_v.splitlines():
        if "CUDA Version:" in line:
            cuda_ver = line.split("CUDA Version:", 1)[1].split()[0].strip()
            break
    gpus = []
    if rc == 0:
        for line in out.splitlines():
            parts = [x.strip() for x in line.split(",")]
            if len(parts) >= 6:
                gpus.append({
                    "name": parts[0],
                    "driver": parts[1],
                    "vram_total_mb": parts[2],
                    "vram_used_mb": parts[3],
                    "vram_free_mb": parts[4],
                    "util_pct": parts[5],
                    "cuda_driver_max": cuda_ver,
                })
    return {"available": bool(gpus), "gpus": gpus, "raw_rc": rc, "raw": out}


def check_hardware_and_plan(lines: list[str]) -> dict:
    lines.append("## 1. Железо, GPU (CUDA) и адаптивный план (<= 8 ГБ VRAM)")
    import noah.firstrun as fr
    import noah.hardware as hw
    import noah.ipw as ipw
    import noah.llama_server as ls
    import noah.loadguard as lg

    smi = _nvidia_smi_snapshot()
    prof = hw.profile(force=True)
    backend = hw.recommend_prismml_backend(prof)
    eff_cap = hw.effective_vram_cap_gb(prof, 8.0)
    plan = ls.adaptive_launch_plan(
        "Ternary-Bonsai-2.5-27B-Q2_0.gguf",
        ctx=8192,
        vram_cap_gb=8.0,
        prof=prof,
    )
    stack_plan = fr.build_full_stack_plan(prof=prof)
    est_vram = ipw.estimate_model_vram_gb("Ternary-Bonsai-2.5-27B-Q2_0.gguf")
    snap = lg.sample()

    lines.append(f"- ОС: `{platform.system()} {platform.release()}` ({platform.machine()}) | Python `{platform.python_version()}`")
    lines.append(f"- `hardware.profile()`: GPU=`{prof.get('gpu_name') or 'none'}` ({prof.get('gpu_vram_gb')} ГБ), RAM=`{prof.get('ram_gb')} ГБ`, CPU=`{prof.get('cpu')}`")
    if smi.get("available"):
        for i, g in enumerate(smi["gpus"]):
            lines.append(
                f"- `nvidia-smi[{i}]`: `{g['name']}`, driver `{g['driver']}`, "
                f"CUDA `{g['cuda_driver_max']}`, VRAM `{g['vram_used_mb']}/{g['vram_total_mb']} MiB` (свободно `{g['vram_free_mb']} MiB`)"
            )
    else:
        lines.append(f"- `nvidia-smi`: `{smi.get('detail')}`")

    lines.append(f"- Рекомендованный PrismML бэкенд: **`{backend}`**")
    lines.append(f"- Потолок VRAM по умолчанию: `effective_vram_cap_gb(..., 8.0) = {eff_cap} ГБ`, оценка Bonsai 27B Q2_0 = `{est_vram} ГБ`")
    lines.append(f"- Адаптивный план для Bonsai 27B Q2_0: `{json.dumps(plan, ensure_ascii=False)}`")
    lines.append(
        f"- `build_full_stack_plan`: main=`{stack_plan.get('main_model')}`, "
        f"vision=`{stack_plan.get('vision_model')}`, loadguard=`{snap.get('cpu_pct', '?')}% CPU`"
    )
    lines.append("")
    return {"prof": prof, "backend": backend, "plan": plan, "smi": smi}


def check_gui_pyside6(lines: list[str], art_dir: Path) -> bool:
    lines.append("## 2. Графический интерфейс PySide6 (все разделы, Аватар, Web3D и SVG-иконки)")
    if sys.platform != "win32" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QScrollArea
        if QApplication.instance() is None and hasattr(Qt, "AA_ShareOpenGLContexts"):
            QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
        import noah.config as cfgmod
        import noah.ui.avatar as avmod
        import noah.ui.icons as uicons
        import noah.ui.panel as pmod
    except Exception as exc:
        lines.append(f"- ОШИБКА импорта PySide6/panel/avatar: `{type(exc).__name__}: {exc}`\n")
        return False

    class _DummyBus:
        def __init__(self, *a, **kw):
            self.sent = []
        def start(self):
            pass
        def stop(self):
            pass
        def send(self, msg):
            self.sent.append(msg)

    orig_bus = pmod.BusClient
    orig_enum = getattr(pmod.Panel, "_audio_enum_start", None)
    orig_build = getattr(pmod.ve.ENGINE, "build", None)
    pmod.BusClient = _DummyBus
    if orig_enum is not None:
        pmod.Panel._audio_enum_start = lambda self: None
    if orig_build is not None:
        pmod.ve.ENGINE.build = lambda *a, **kw: None

    app = QApplication.instance() or QApplication(["verify_hardware.py"])
    win = None
    av = None
    try:
        # 2a. Все SVG-иконки рендерятся без ошибок и пустых пиксмапов
        all_icons = list(uicons.icon_names())
        bad_icons = [name for name in all_icons if uicons.qicon(name).isNull()]
        lines.append(f"- SVG-иконки (`noah.ui.icons`): `{len(all_icons)}`, битых=`{len(bad_icons)}`")
        if bad_icons:
            lines.append(f"  - Битые иконки: `{bad_icons}`")

        # 2b. Открытие Panel и проверка ВСЕХ страниц панели (0..19)
        win = pmod.Panel(port=8765)
        win.resize(1240, 860)
        win.show()

        bad_pages = []
        for idx, label in win.PAGE_LABELS:
            win._switch_page(idx)
            app.processEvents()
            pw = win.stack.widget(idx)
            sz = pw.size()
            if sz.width() <= 100 or sz.height() <= 100:
                bad_pages.append(f"{idx}:{label}({sz.width()}x{sz.height()})")
            if idx == win.PAGE_HOME:
                win.grab().save(str(art_dir / "panel_home.png"))
            elif idx == win.PAGE_CHAT:
                win.grab().save(str(art_dir / "panel_chat.png"))
            elif idx == win.PAGE_MIND:
                win.grab().save(str(art_dir / "panel_mind.png"))
            elif idx == win.PAGE_SECURITY:
                win.grab().save(str(art_dir / "panel_security.png"))
            elif idx == win.PAGE_STUDIO:
                win.grab().save(str(art_dir / "panel_studio.png"))
            elif idx == win.PAGE_APPGEN:
                win.grab().save(str(art_dir / "panel_appgen.png"))
            elif idx == win.PAGE_AVATAR:
                for _ in range(8):
                    app.processEvents()
                    time.sleep(0.03)
                win.grab().save(str(art_dir / "panel_avatar_studio.png"))
        lines.append(
            f"- Все {len(win.PAGE_LABELS)} страниц панели (0..{len(win.PAGE_LABELS) - 1}): "
            f"`{'OK' if not bad_pages else 'BAD: ' + ', '.join(bad_pages)}`"
        )

        # 2c. Навыки -> hot-reload списка и плагинов без перезапуска
        win._switch_page(win.PAGE_SKILLS)
        app.processEvents()
        win._load_system_skills()
        win._reload_skills_hotplug()
        app.processEvents()

        # 2d. Настройки -> все 14 новых виджетов + автосохранение + личности
        win._switch_page(win.PAGE_SETTINGS)
        if hasattr(win, "cb_settings_simple"):
            win.cb_settings_simple.setChecked(False)
        for _ in range(5):
            app.processEvents()
            time.sleep(0.04)

        widgets = [
            "cmb_local_provider", "cmb_local_flavor", "ed_vram_cap", "btn_setup_prismml",
            "cmb_selfdev_mode", "ed_selfdev_idle", "ed_selfdev_port",
            "cb_email_on", "cmb_email_preset", "ed_email_addr", "ed_email_pass",
            "ed_email_imap", "ed_email_smtp", "ed_vt_key", "ed_relay_client_key",
        ]
        bad_geo = []
        for name in widgets:
            w = getattr(win, name, None)
            if w is None or w.size().width() <= 10 or w.size().height() <= 10:
                bad_geo.append(name)

        win.cmb_local_provider.setCurrentText("llamacpp")
        win.cmb_selfdev_mode.setCurrentIndex(0)
        win.ed_email_addr.setText("ci-check@yandex.ru")
        win._refresh_persona_combo([{"slug": "test-card", "name": "Тестовая"}], active="")
        win._save_settings(silent=True)

        saved = cfgmod.load()
        assert saved["brains"]["local"]["provider"] == "llamacpp"
        assert saved["brains"]["vram_cap_gb"] == 8.0
        assert saved["mind"]["selfdev_mode"] == "background_first"
        assert saved["email"]["address"] == "ci-check@yandex.ru"
        for kept in ("telegram", "discord", "gmail"):
            assert kept in saved, f"Потерян раздел {kept}"
        assert "virustotal" in saved.get("security", {})

        settings_page = win.stack.widget(win.PAGE_SETTINGS)
        scroll = settings_page.findChild(QScrollArea)
        if scroll is not None:
            scroll.ensureWidgetVisible(win.cmb_local_provider, 0, 140)
            app.processEvents()
            win.grab().save(str(art_dir / "panel_settings_local.png"))

            scroll.ensureWidgetVisible(win.ed_vt_key, 0, 140)
            app.processEvents()
            win.grab().save(str(art_dir / "panel_settings_selfdev_mail.png"))

        # 2e. Живость Аватара (состояния + речь + микроэмоции + скриншот)
        av = avmod.Avatar(size=180, fps=20)
        av.show()
        for st in ("idle", "listening", "thinking", "acting"):
            av.set_state(st)
            av._tick()
            app.processEvents()
        av.set_speaking(True, 0.85)
        av.set_emotion("happy", duration_s=3.0)
        for _ in range(4):
            av._tick()
            app.processEvents()
        snap = av.animation_snapshot()
        av.grab().save(str(art_dir / "avatar_speaking.png"))
        av.set_speaking(False)
        av._tick()
        snap_idle = av.animation_snapshot()
        av.shutdown_web3d()

        qpa = app.platformName()
        lines.append(f"- Qt platform plugin: **`{qpa}`** | Геометрия {len(widgets)} виджетов Настроек: `{'OK' if not bad_geo else 'BAD: ' + ','.join(bad_geo)}`")
        lines.append(
            f"- `Avatar` живость: renderer=`{snap.get('renderer')}`, speaking=`{snap.get('speaking')}`, emotion=`{snap.get('emotion')}`, "
            f"after_stop=`{snap_idle.get('speaking')}` (скриншоты: `panel_home.png`, `panel_settings_*.png`, `panel_mind.png`, `avatar_speaking.png`)"
        )
        lines.append("- Автосохранение настроек в изолированный `NOAH_DATA_DIR`: **OK**\n")
        return not bad_icons and not bad_pages and not bad_geo and bool(snap.get("speaking")) and not bool(snap_idle.get("speaking"))
    except Exception as exc:
        import traceback
        lines.append(f"- ОШИБКА GUI-проверки: `{type(exc).__name__}: {exc}`\n```\n{traceback.format_exc()[-1200:]}\n```\n")
        return False
    finally:
        if av is not None:
            try:
                av._timer.stop()
                av.close()
            except Exception:
                pass
        if win is not None:
            try:
                win._really_quit = True
                for tname in ("_home_timer", "_sensor_timer", "_rem_sync_timer", "_boot_timer", "_sessions_refresh"):
                    t = getattr(win, tname, None)
                    if t is not None:
                        t.stop()
                win.close()
            except Exception:
                pass
        app.processEvents()
        pmod.BusClient = orig_bus
        if orig_enum is not None:
            pmod.Panel._audio_enum_start = orig_enum
        if orig_build is not None:
            pmod.ve.ENGINE.build = orig_build


def check_prismml_and_server(lines: list[str], cache_dir: Path, hw_info: dict) -> bool:
    lines.append("## 3. PrismML llama.cpp (релиз GitHub, GPU CUDA и реальная инференс-проверка)")
    import noah.llama_server as ls
    import noah.modelstore as ms

    exe_name = ls._server_exe_name()
    bin_prism = ROOT / "bin" / "prismml"
    cache_prism = cache_dir / "prismml"

    if not (bin_prism / exe_name).exists() and (cache_prism / exe_name).exists():
        bin_prism.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(cache_prism, bin_prism, dirs_exist_ok=True)
        lines.append(f"- Восстановлен кэш PrismML из `{cache_prism}`")

    setup_prism = _flag("VERIFY_SETUP_PRISMML", "1")
    exe_path: Path | None = None
    if setup_prism or (bin_prism / exe_name).exists():
        try:
            exe_path = ls.download_prismml_server(force=not (bin_prism / exe_name).exists())
            sz_b = exe_path.stat().st_size
            sz_str = f"{sz_b / (1024 * 1024):.1f} МБ" if sz_b >= (1 << 20) else f"{sz_b // 1024} КБ"
            lines.append(f"- Бинарник PrismML готов: `{exe_path}` ({sz_str})")
            cache_prism.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(
                exe_path.parent,
                cache_prism,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("_archives"),
            )
        except Exception as exc:
            lines.append(f"- ОШИБКА скачивания/подготовки PrismML: `{type(exc).__name__}: {exc}`\n")
            return False

    if exe_path is None or not exe_path.exists():
        lines.append("- PrismML бинарник не скачивался (`VERIFY_SETUP_PRISMML=0`)\n")
        return True

    rc_ver, out_ver = _run_cmd([str(exe_path), "--version"], timeout=15)
    lines.append(f"- `{exe_path.name} --version` (rc={rc_ver}): `{out_ver.splitlines()[0] if out_ver else '-'}`")
    if rc_ver != 0:
        lines.append(f"- ОШИБКА запуска бинарника (отсутствует CUDA/VCRuntime DLL?): `{out_ver[:400]}`\n")
        return False

    rc_dev, out_dev = _run_cmd([str(exe_path), "--list-devices"], timeout=20)
    if rc_dev == 0 and out_dev:
        dev_preview = "; ".join([ln.strip() for ln in out_dev.splitlines() if ln.strip()][:6])
        lines.append(f"- Устройства GPU внутри `llama-server --list-devices`: `{dev_preview}`")

    models_dir = cache_dir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    gguf_files = sorted(models_dir.glob("*.gguf"))

    if _flag("VERIFY_DOWNLOAD_BONSAI", "0"):
        spec = ms.spec_for_model("bonsai-2.5-27b-q2")
        if spec:
            target_gguf = models_dir / spec.filename
            if not target_gguf.exists() or target_gguf.stat().st_size < 1_000_000_000:
                lines.append(f"- Скачивание `{spec.filename}` (~{spec.size_gb} ГБ) с HuggingFace (Range-докачка)...")
                from noah import dlman
                _last_log = [0.0]

                def _dl_progress(pct: float, note: str) -> None:
                    now = time.time()
                    if now - _last_log[0] >= 15.0 or pct >= 0.99:
                        _last_log[0] = now
                        print(f"[download] {pct * 100:.1f}% — {note}", flush=True)

                def _dl_done(_key: str, ok: bool, note: str) -> None:
                    print(f"[download] done ok={ok}: {note}", flush=True)

                dlman.download(
                    spec.id,
                    spec.url,
                    target_gguf,
                    min_size=1_000_000_000,
                    progress=_dl_progress,
                    on_done=_dl_done,
                    max_retries=12,
                )
            gguf_files = sorted(models_dir.glob("*.gguf"))

    if not gguf_files and _flag("VERIFY_DOWNLOAD_TEST_MODEL", "0"):
        spec_small = ms.spec_for_model("smolvlm-500m-vision")
        if spec_small:
            target_small = models_dir / spec_small.filename
            if not target_small.exists() or target_small.stat().st_size < 200_000_000:
                lines.append(f"- Скачивание компактной тестовой GGUF `{spec_small.filename}` (~0.44 ГБ) в кэш для живой CUDA-проверки...")
                from noah import dlman
                _last_log_s = [0.0]

                def _dl_progress_s(pct: float, note: str) -> None:
                    now = time.time()
                    if now - _last_log_s[0] >= 10.0 or pct >= 0.99:
                        _last_log_s[0] = now
                        print(f"[download] {pct * 100:.1f}% — {note}", flush=True)

                def _dl_done_s(_key: str, ok: bool, note: str) -> None:
                    print(f"[download] done ok={ok}: {note}", flush=True)

                dlman.download(
                    spec_small.id,
                    spec_small.url,
                    target_small,
                    min_size=200_000_000,
                    progress=_dl_progress_s,
                    on_done=_dl_done_s,
                    max_retries=8,
                )
            gguf_files = sorted(models_dir.glob("*.gguf"))

    if gguf_files and _flag("VERIFY_RUN_SERVER_TEST", "1"):
        gguf = gguf_files[0]
        smi_before = _nvidia_smi_snapshot()
        free_mb = 0.0
        if smi_before.get("gpus"):
            try:
                free_mb = float(smi_before["gpus"][0].get("vram_free_mb") or 0)
            except Exception:
                free_mb = 0.0
        free_gb = round(free_mb / 1024.0, 2) if free_mb > 0 else 8.0
        live_cap = min(8.0, max(2.5, round(free_gb - 0.8, 2))) if free_mb > 0 else 8.0

        plan = ls.adaptive_launch_plan(str(gguf), ctx=4096, vram_cap_gb=live_cap, prof=hw_info["prof"])
        lines.append(
            f"- Запуск `noah.llama_server.start()` с `{gguf.name}` "
            f"(свободно VRAM `{free_gb} ГБ` -> live_cap=`{live_cap} ГБ`, "
            f"ngl=`{plan.get('n_gpu_layers')}`, mode=`{plan.get('mode')}`, kv=`{plan.get('cache_type_k')}`)"
        )
        port = _free_port()
        ok_up = False
        try:
            ls.start(
                gguf,
                port=port,
                ctx=int(plan.get("ctx", 4096)),
                n_gpu_layers=plan.get("n_gpu_layers", "auto"),
                flavor=plan.get("flavor", "auto"),
                cache_type_k=plan.get("cache_type_k"),
                cache_type_v=plan.get("cache_type_v"),
                flash_attn=bool(plan.get("flash_attn", True)),
            )
            import requests
            deadline = time.time() + 180
            while time.time() < deadline:
                try:
                    r = requests.get(f"http://127.0.0.1:{port}/health", timeout=2)
                    if r.status_code == 200:
                        ok_up = True
                        break
                except Exception:
                    pass
                time.sleep(1.5)

            smi_after = _nvidia_smi_snapshot()
            if ok_up:
                m_resp = requests.get(f"http://127.0.0.1:{port}/v1/models", timeout=10)
                t0 = time.monotonic()
                resp = requests.post(
                    f"http://127.0.0.1:{port}/v1/chat/completions",
                    json={
                        "model": gguf.name,
                        "messages": [{"role": "user", "content": "Ответь ровно одним русским словом: Работает."}],
                        "max_tokens": 32,
                    },
                    timeout=90,
                )
                dt = time.monotonic() - t0
                txt = ""
                if resp.status_code == 200:
                    txt = resp.json()["choices"][0]["message"]["content"].strip()
                used_b = smi_before.get("gpus", [{}])[0].get("vram_used_mb", "?")
                used_a = smi_after.get("gpus", [{}])[0].get("vram_used_mb", "?")
                lines.append(f"- `llama-server` health=200, `/v1/models` rc={m_resp.status_code}, ответ за `{dt:.1f}с`: `{txt[:140]}`")
                lines.append(f"- Замер VRAM на GPU: до `{used_b} MiB` -> после загрузки модели `{used_a} MiB`")
                # Многопортовая изоляция (main + selfdev одновременно без конфликта портов)
                if gguf.stat().st_size < 1_500_000_000:
                    port2 = _free_port()
                    if port2 == port:
                        port2 = _free_port()
                    try:
                        ls.start(
                            gguf,
                            port=port2,
                            ctx=512,
                            n_gpu_layers=plan.get("n_gpu_layers", "auto"),
                            flavor=plan.get("flavor", "auto"),
                        )
                        up1 = ls.is_up(port, timeout=1.0)
                        up2 = ls.is_up(port2, timeout=2.0)
                        lines.append(f"- Два одновременных `llama-server`: port1=`{port}` ({up1}), port2=`{port2}` ({up2})")
                        if not (up1 and up2):
                            return False
                    finally:
                        ls.stop_port(port2)
            else:
                lines.append("- ОШИБКА: `llama-server` не вышел в `health=200` за 180с")
                return False
        except Exception as exc:
            lines.append(f"- ОШИБКА запуска `llama_server.start()`: `{type(exc).__name__}: {exc}`")
            return False
        finally:
            ls.stop_port(port)
            _ = ls.is_up(port, timeout=0.4)
    elif not _flag("VERIFY_RUN_SERVER_TEST", "1"):
        lines.append("- Загрузка модели в `llama-server` на GPU пропущена (`VERIFY_RUN_SERVER_TEST=0` — защита активного обучения на видеокарте).")
    else:
        lines.append("- Локальных `.gguf` моделей в кэше пока нет — серверная загрузка пропущена (включите `download_bonsai_27b=true` в `workflow_dispatch`).")

    lines.append("")
    return True


def check_audio_and_voice(lines: list[str]) -> bool:
    lines.append("## 4. Голосовой тракт (аудио-устройства ПК, BlueTTS v3, RuG2P и VoiceDirector)")
    from noah import accents, voice as noah_voice, voice_director as vd, voice_engine as ve
    from noah.g2p_ru import RuG2P

    in_devs = []
    out_devs = []
    sd_err = ""
    try:
        import sounddevice as sd
        for d in sd.query_devices():
            if int(d.get("max_input_channels") or 0) > 0:
                in_devs.append(str(d.get("name") or "?"))
            if int(d.get("max_output_channels") or 0) > 0:
                out_devs.append(str(d.get("name") or "?"))
    except Exception as exc:
        sd_err = f"{type(exc).__name__}: {exc}"

    volume_step_ok = True
    try:
        from noah.media_control import adjust_volume, get_volume_level
        volume = get_volume_level()
        if volume.get("ok"):
            volume_probe = (
                f"OK ({volume.get('backend') or 'default backend'}, "
                f"{volume.get('level')}%, muted={bool(volume.get('muted'))})"
            )
        else:
            volume_probe = (
                f"недоступно ({volume.get('backend') or 'no backend'}: "
                f"{str(volume.get('error') or 'не удалось прочитать')[:100]})"
            )
        if _flag("VERIFY_VOLUME_STEP_PROBE"):
            from noah.actions.system import set_volume

            step = verify_volume_step_roundtrip(get_volume_level, adjust_volume, set_volume)
            if step.get("skipped"):
                lines.append(f"- Живой шаг громкости ±5%: пропущен — `{step.get('error')}`")
            elif step.get("ok"):
                lines.append(
                    f"- Живой шаг громкости: `{step['start']}% {step['delta']:+d} → "
                    f"{step['observed']}%`, исходный уровень восстановлен (`{step['restored_level']}%`)."
                )
            else:
                volume_step_ok = False
                lines.append(
                    f"- Живой шаг громкости: **FAIL**; start=`{step.get('start')}`, "
                    f"delta=`{step.get('delta')}`, observed=`{step.get('observed')}`, "
                    f"restored=`{step.get('restored_level')}`; "
                    f"step_error=`{step.get('step_error')}`, restore_error=`{step.get('restore_error')}`"
                )
    except Exception as exc:
        volume_probe = f"ошибка чтения: {type(exc).__name__}: {exc}"
        if _flag("VERIFY_VOLUME_STEP_PROBE"):
            volume_step_ok = False
            lines.append(f"- Живой шаг громкости: **FAIL** — `{type(exc).__name__}: {exc}`")

    g2p = RuG2P()
    ipa, _misses = g2p.phonemize("Привет, меня зовут Ной. На связи проверка!")
    acc = accents.apply_accents("Привет, меня зовут Ной. На связи проверка.")
    segs = ve.BlueMouth._split_prosody_segments(
        "Первое предложение! Пауза 15 сек. и список: 1. Пункт один.", 0.36
    )
    vd_segs = vd.parse_speech_script("[радостно] Привет мир!")
    clean_speech = noah_voice.clean_for_speech("Текст\n```python\nprint(1)\n```\nГотово!")

    if sd_err:
        lines.append(f"- `sounddevice`: `{sd_err}`")
    else:
        lines.append(f"- Аудио ПК (`sounddevice`): входов `{len(in_devs)}` (`{', '.join(in_devs[:2])}`), выходов `{len(out_devs)}` (`{', '.join(out_devs[:2])}`)")
    lines.append(f"- Проверка чтения мастер-громкости: `{volume_probe}`")
    lines.append(f"- `RuG2P` + `accents`: `'{acc}'` -> IPA `{ipa!r}`")
    lines.append(f"- `BlueMouth` нарезка={len(segs)}, `VoiceDirector`={len(vd_segs)}, фильтр ```код```=`'{clean_speech}'`\n")
    return bool(ipa and acc and len(segs) >= 2 and "print(1)" not in clean_speech and volume_step_ok)


def check_all_subsystems(lines: list[str], data_dir: Path) -> bool:
    import noah.actions as A
    from noah.skills import _registry as sk_reg, reload_registry as sk_reload
    act_cnt = len(A.REGISTRY)
    sk_cnt = len(sk_reg().list_skills())
    lines.append(f"## 5. Полная проверка умений ({act_cnt}), навыков ({sk_cnt}), пульта, саморазвития, шлюза и почты")
    import requests
    import noah.actions.email_imap as em
    import noah.config as cfgmod
    from noah import backup, personas, supervisor
    from noah.core import NoahCore
    from noah.gateway import GatewayRouter, sign_a2a_envelope, verify_a2a_envelope
    from noah.mind.evolution import EvolutionEngine
    from noah.remote import RemoteServer

    ok = True

    # 5a. Selftest Разума (34 модуля)
    rep = data_dir / "selftest_report.txt"
    rc_st, out_st = _run_cmd([sys.executable, "-m", "noah.mind.selftest", "--report", str(rep)], timeout=120)
    tail_st = [ln.strip() for ln in out_st.splitlines() if "ИТОГ:" in ln or "OK " in ln]
    summary_st = tail_st[-1] if tail_st else (out_st.splitlines()[-1] if out_st else "-")
    lines.append(f"- `noah.mind.selftest` (rc=`{rc_st}`): `{summary_st}`")
    if rc_st != 0:
        ok = False

    # 5b. Паритет умений REGISTRY (схема параметров <-> сигнатура Python)
    mismatches = []
    for name, act in A.REGISTRY.items():
        sig = inspect.signature(act.func)
        params = sig.parameters
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        props = set((act.parameters or {}).get("properties", {}).keys())
        req = set((act.parameters or {}).get("required", []))
        if not has_varkw and (props - set(params.keys())):
            mismatches.append(f"{name}:{props - set(params.keys())}")
        for pname, p in params.items():
            if p.default is inspect.Parameter.empty and pname not in req and p.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
                mismatches.append(f"{name}:missing_req:{pname}")
    lines.append(f"- Паритет схемы {len(A.REGISTRY)} умений `REGISTRY`: несоответствий=`{len(mismatches)}`")
    if mismatches:
        lines.append(f"  - `{mismatches[:5]}`")
        ok = False

    # 5c. Изолированное выполнение ключевых умений: appgen, personas, sandbox, office, cleanup, sync, finetune, studio_text
    app_out = A.execute("appgen_generate", {"name": "hw-web", "kind": "web", "description": "Тест превью"})
    st_out = A.execute("appgen_style", {"slug": "hw-web", "theme": "ocean"})
    p_json = data_dir / "card.json"
    p_json.write_text(json.dumps({"spec": "chara_card_v2", "data": {"name": "Ари", "description": "Помощница"}}), encoding="utf-8")
    p_imp = A.execute("persona_import", {"path": str(p_json)})
    p_set = A.execute("persona_set", {"slug": personas.list_personas()[0]["slug"]})
    p_off = A.execute("persona_off", {})
    sb_out = A.execute("sandbox_python", {"code": "print(6 * 7)"})
    ft_out = A.execute("brain_finetune_prepare", {})
    top_out = A.execute("cleanup_disk_top", {"path": str(data_dir), "top_n": 5})
    dup_out = A.execute("cleanup_duplicates", {"path": str(data_dir)})
    sync_out = A.execute("sync_prepare_bundle", {"share": True})
    studio_txt = A.execute("studio_text", {"prompt": "Проверка"})
    assert "42" in sb_out, sb_out
    assert "dataset.jsonl" in ft_out and "train_unsloth.py" in ft_out, ft_out
    assert "[ошибка]" not in studio_txt.lower() and (
        "готово" in studio_txt.lower()
        or "недоступен" in studio_txt.lower()
        or "не настроен" in studio_txt.lower()
    ), studio_txt
    lines.append(
        f"- Умения (Appgen/Personas/Sandbox/Finetune/Cleanup/Sync/Studio): "
        f"appgen=`{'OK' if 'hw-web' in app_out and 'применены' in st_out.lower() else 'FAIL'}`, "
        f"persona=`{'OK' if 'Ари' in p_imp or 'persona' in p_imp else 'FAIL'}`, "
        f"sandbox=`42`, sync=`{'OK' if '.zip' in sync_out.lower() else 'FAIL'}`"
    )
    _ = (p_set, p_off, top_out, dup_out)

    # 5d. Навыки SKILL.md + hot-plug плагина без перезапуска
    reg = sk_reg()
    base_cnt = len(reg.list_skills())
    plug_dir = data_dir / "hw-plug"
    (plug_dir / "skills" / "hw-plug-skill").mkdir(parents=True, exist_ok=True)
    (plug_dir / "plugin.json").write_text(json.dumps({"name": "hw-plug", "version": "1.0.0", "description": "Тест"}), encoding="utf-8")
    (plug_dir / "skills" / "hw-plug-skill" / "SKILL.md").write_text("---\nname: hw-plug-skill\ndescription: Навык плагина\n---\nТекст", encoding="utf-8")
    ok_i, _ = reg.install_plugin(str(plug_dir))
    ok_d, _ = reg.set_enabled("hw-plug", False)
    ok_e, _ = reg.set_enabled("hw-plug", True)
    reg2 = sk_reload()
    has_sk = reg2.get_skill("hw-plug-skill") is not None
    ok_u, _ = reg2.uninstall_plugin("hw-plug")
    if not (ok_i and ok_d and ok_e and has_sk and ok_u):
        ok = False
    lines.append(f"- `SkillRegistry`: `{base_cnt}` системных навыков + hot-plug цикл install/toggle/reload/uninstall=`{'OK' if (ok_i and has_sk and ok_u) else 'FAIL'}`")

    # 5e. Веб-пульт RemoteServer (SameSite-cookie /app/, PairDrop + запрет .exe, /v1/models)
    tok = "hw_verify_tok_987"
    rport = _free_port()
    srv = RemoteServer(port=rport, bus_url=f"ws://127.0.0.1:{_free_port()}", token=tok)
    srv.start()
    try:
        for _ in range(25):
            try:
                if requests.get(f"http://127.0.0.1:{rport}/api/status", timeout=1).status_code == 401:
                    break
            except Exception:
                time.sleep(0.1)
        hdrs = {"Authorization": f"Bearer {tok}"}
        sess = requests.Session()
        r_idx = sess.get(f"http://127.0.0.1:{rport}/app/hw-web/index.html?token={tok}", timeout=3)
        r_css = sess.get(f"http://127.0.0.1:{rport}/app/hw-web/style.css", timeout=3)
        r_mod = requests.get(f"http://127.0.0.1:{rport}/v1/models", headers=hdrs, timeout=3)
        r_bad = requests.post(f"http://127.0.0.1:{rport}/api/share/upload", headers=hdrs, json={"name": "bad.exe", "content_b64": "AA=="}, timeout=3)
        r_up = requests.post(f"http://127.0.0.1:{rport}/api/share/upload", headers=hdrs, json={"name": "hw.txt", "content_b64": base64.b64encode(b"hw").decode()}, timeout=3)
        r_del = requests.post(f"http://127.0.0.1:{rport}/api/share/delete", headers=hdrs, json={"name": "hw.txt"}, timeout=3)
        r_pair = requests.get(f"http://127.0.0.1:{rport}/api/pairing", headers=hdrs, timeout=3)
        pair_ok = (r_pair.status_code == 200 and str(r_pair.json().get("uri", "")).startswith("noah://connect?"))
        remote_ok = (r_idx.status_code == 200 and r_css.status_code == 200 and r_mod.status_code == 200 and r_bad.status_code in (400, 403) and r_up.status_code == 200 and r_del.status_code == 200 and pair_ok)
        if not remote_ok:
            ok = False
        lines.append(f"- `RemoteServer`: SameSite-cookie `/app/`=`{r_css.status_code}`, `/v1/models`=`{r_mod.status_code}`, `/api/pairing`=`{pair_ok}`, PairDrop (.exe block + upload + delete)=`{'OK' if remote_ok else 'FAIL'}`")
    finally:
        srv.stop()

    # 5f. Надзиратель (DLP, check_url, reverse_audit) + Шлюз A2A HMAC + Гостевая изоляция NoahCore
    dlp_res = supervisor.inspect_outgoing_text("карта 4276 3800 1234 5678")
    url_res = A.execute("check_url", {"url": "https://github.com/hanoric11-ops/Noah", "online": False})
    rev_res = A.execute("reverse_audit", {"path": str(ROOT / "noah" / "core.py"), "deep": True})
    pkt = sign_a2a_envelope({"task": "ping"}, secret="sec_hw", from_node="pc1", kind="task.request")
    ok_sig, _ = verify_a2a_envelope(pkt, secret="sec_hw")
    bad_pkt = json.loads(json.dumps(pkt))
    bad_pkt["payload"]["task"] = "tampered"
    bad_sig, _ = verify_a2a_envelope(bad_pkt, secret="sec_hw")
    gw_st = GatewayRouter().status()

    core = NoahCore(port=_free_port())
    try:
        core.handle_message({"type": "chat", "content": "запомни, что секретный код проверки 99881"})
        owner_mem = str(core.handle_message({"type": "chat", "content": "что ты помнишь?"}))
        guest_mem = str(core.handle_message({"type": "chat", "content": "что ты помнишь?", "channel": "telegram", "sender_id": "stranger_777"}))
        iso_ok = ("99881" in owner_mem) and ("99881" not in guest_mem)
        if not iso_ok:
            ok = False
    finally:
        core.stop()

    # 5g. Саморазвитие (pause < 180с), бэкап и Почта IMAP/SMTP (выкл / DLP)
    ev = EvolutionEngine(data_dir / "ev_test", cfg={
        "selfdev_mode": "background_first",
        "idle_wait_sec": 180,
        "background_interval_min": 60,
        "night_secondary_enabled": True,
    })
    ev.set_evolve(True)
    ev.mark_user_activity(1000.0)
    ev_blocked = ev.pulse(now=1050.0) is None
    bkp = backup.create_backup(data_dir, tag="hw")

    em_default = em.mail("status")
    cfg_now = cfgmod.load() or {}
    cfg_now["email"] = {"enabled": False, "address": "test@yandex.ru", "password": "secret"}
    cfgmod.save(cfg_now)
    em_off = em.mail("list")
    cfg_now["email"]["enabled"] = True
    cfgmod.save(cfg_now)
    em_dlp = em.mail("send", to="x@yandex.ru", subject="s", text="карта 4276 1234 5678 9012")
    mail_ok = ("выключен" in em_off.lower() or "включите" in em_off.lower()) and ("заблок" in em_dlp.lower() or "dlp" in em_dlp.lower())

    sec_ok = (dlp_res is not None and not dlp_res[0] and ok_sig and not bad_sig and isinstance(gw_st, dict) and url_res and rev_res and ev_blocked and bkp.is_file() and mail_ok)
    if not sec_ok:
        ok = False
    lines.append(f"- Безопасность / Шлюз / Изоляция / Саморазвитие / Почта: DLP+audit=`OK`, A2A HMAC=`{ok_sig and not bad_sig}`, изоляция=`{iso_ok}`, EvolutionEngine=`{ev_blocked}`, Mail off+DLP=`{mail_ok}`")
    lines.append(f"- `mail('status')` по умолчанию: `{em_default}`\n")
    return ok


def _wait_web3d_api_ready(view, app, timeout_s: float = 8.0) -> str:
    """Дождаться инициализации window.NoahAvatarAPI + WebGL внутри QtWebEngine."""
    if view is None:
        return "no_view"
    page = view.page()
    deadline = time.time() + max(1.0, float(timeout_s))
    last_state = "pending"
    while time.time() < deadline:
        done = [False]
        val_box = [""]

        def _on_check(val, _done=done, _box=val_box):
            _box[0] = str(val or "")
            _done[0] = True

        page.runJavaScript(
            "(() => { try { return window.NoahAvatarAPI ? (window.NoahAvatarAPI.hasWebGL() ? 'ready' : 'nogl') : 'pending'; } catch (e) { return 'err:' + String(e); } })()",
            _on_check,
        )
        t_cb = time.time() + 0.6
        while not done[0] and time.time() < t_cb:
            app.processEvents()
            time.sleep(0.02)
        if done[0] and val_box[0]:
            last_state = val_box[0]
            if last_state in ("ready", "nogl") or last_state.startswith("err:"):
                return last_state
        time.sleep(0.08)
    return last_state


def check_stage5_subsystems(lines: list[str], data_dir: Path, art_dir: Path) -> bool:
    lines.append("## 6. Web3D VRM, VoiceDirector + Qwen3-TTS, Консолидация и UpdateRecovery")
    from noah.memory import Memory
    from noah.mind.evolution import EvolutionEngine, UpdateRecovery
    from noah.mind.memory import KnowledgeStore, MemoryConsolidator
    from noah.ui import avatar as avmod, avatar_lib as alib
    from noah.voice_director import Qwen3TTSStudio, VoiceLatencyProfiler

    ok = True
    # 6a. Web3D Asset Server + QtWebEngine
    web3d_ready = alib.web3d_ready()
    srv = alib.Web3DAssetServer()
    port = srv.start()
    try:
        import requests
        r_idx = requests.get(f"http://127.0.0.1:{port}/index.html", timeout=2)
        r_vrm = requests.get(f"http://127.0.0.1:{port}/vendor/three-vrm.module.min.js", timeout=2)
        web_srv_ok = (r_idx.status_code == 200 and r_vrm.status_code == 200)
    finally:
        srv.stop()

    has_we = bool(getattr(avmod, "_HAS_WEBENGINE", False))
    lines.append(f"- `Web3DAssetServer` (Three.js/VRM offline): `{'OK' if web3d_ready and web_srv_ok else 'FAIL'}` | `QtWebEngineWidgets` доступен: `{has_we}`")
    if not (web3d_ready and web_srv_ok):
        ok = False

    if has_we:
        try:
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QApplication
            if QApplication.instance() is None and hasattr(Qt, "AA_ShareOpenGLContexts"):
                QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
            app = QApplication.instance() or QApplication(["verify_hardware.py"])
            av3 = avmod.Avatar(size=180, fps=20, renderer="auto")
            av3.set_style("aria-3d")
            av3.show()
            deadline = time.time() + 6.0
            while time.time() < deadline:
                app.processEvents()
                if av3._web_ready or av3._web_failed:
                    break
                time.sleep(0.05)
            api_st = _wait_web3d_api_ready(av3._web_view, app, timeout_s=6.0) if not av3._web_failed else "failed"
            # Дать WebEngine прогнать _probe_webgl_and_sync и первый кадр сферы
            settle_until = time.time() + 0.45
            while time.time() < settle_until:
                app.processEvents()
                if av3._web_failed:
                    break
                time.sleep(0.03)
            av3.set_emotion("happy", duration_s=2.0)
            av3.set_speaking(True, 0.8)
            for _ in range(8):
                app.processEvents()
                time.sleep(0.03)
            av3.grab().save(str(art_dir / "avatar_web3d.png"))
            lines.append(f"- Live `Avatar(aria-3d)` на GPU: mode=`{av3.renderer_mode()}`, web_ready=`{av3._web_ready}`, api=`{api_st}`, web_failed=`{av3._web_failed}`")
            av3.shutdown_web3d()
            av3.close()
        except Exception as exc:
            lines.append(f"- Live `Avatar(aria-3d)` предупреждение: `{type(exc).__name__}: {exc}`")

    # 6b. VoiceDirector Latency + Qwen3TTSStudio
    lp = VoiceLatencyProfiler()
    lp.begin_turn()
    lp.mark("stt_done")
    lp.mark("llm_first_token")
    lp.mark("tts_start")
    rec = lp.mark("first_audio")
    qw = Qwen3TTSStudio(data_dir=data_dir / "qwen3").check_qwen3_setup()
    lines.append(f"- `VoiceLatencyProfiler`: E2E=`{rec.get('e2e_first_audio_ms') if rec else '?'} мс` | `Qwen3TTSStudio`: status=`{qw.get('status')}`, ready=`{qw.get('ready')}`")

    # 6c. Inverted dialogue index + MemoryConsolidator + UpdateRecovery
    mem = Memory(data_dir / "s5_mem.db", profile="hw")
    mem.add("user", "Купили новую видеокарту NVIDIA GTX 1080 Ti для Ноя", session="s1")
    hits = mem.search_dialogues("видеокарту", limit=5)
    mem.close()

    ks = KnowledgeStore(str(data_dir / "s5_know.db"), profile="hw")
    ks.remember("Тестовый факт этапа 5", topic="stage5", kind="факт", importance=3, profile="hw")
    cons = MemoryConsolidator().consolidate(ks)
    ks.close()

    ur = UpdateRecovery(EvolutionEngine(data_dir / "s5_ev"))
    boot_st = ur.startup_begin_boot()
    s5_ok = bool(hits) and (cons.get("status") == "ok") and (boot_st.get("status") == "clean")
    if not s5_ok:
        ok = False
    lines.append(f"- Память и самовосстановление: search_hits=`{len(hits)}`, consolidate=`{cons.get('status')}`, recovery=`{boot_st.get('status')}`\n")
    return ok


def _build_probe_humanoid_glb() -> bytes:
    """Собрать компактный валидный glTF 2.0 (.glb) с человекоподобным мешем (>= 200 вершин)."""
    import struct

    boxes = [
        # (cx, cy, cz, sx, sy, sz) — высота ~1.72, A-поза рук, 8*36 = 288 вершин
        (0.0, 1.56, 0.0, 0.22, 0.24, 0.22),      # голова
        (0.0, 1.40, 0.0, 0.09, 0.10, 0.09),      # шея
        (0.0, 1.12, 0.0, 0.34, 0.48, 0.20),      # торс
        (0.29, 1.06, 0.02, 0.12, 0.50, 0.12),    # левая рука (+X)
        (-0.29, 1.06, 0.02, 0.12, 0.50, 0.12),   # правая рука (-X)
        (0.11, 0.44, 0.0, 0.14, 0.84, 0.16),     # левая нога (+X)
        (-0.11, 0.44, 0.0, 0.14, 0.84, 0.16),    # правая нога (-X)
        (0.0, 1.58, 0.11, 0.16, 0.06, 0.03),     # визор
    ]
    cube_faces = [
        # (+Z, -Z, +X, -X, +Y, -Y), 2 треугольника на грань
        ((0, 0, 1), [(-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, -1, 1), (1, 1, 1), (-1, 1, 1)]),
        ((0, 0, -1), [(1, -1, -1), (-1, -1, -1), (-1, 1, -1), (1, -1, -1), (-1, 1, -1), (1, 1, -1)]),
        ((1, 0, 0), [(1, -1, 1), (1, -1, -1), (1, 1, -1), (1, -1, 1), (1, 1, -1), (1, 1, 1)]),
        ((-1, 0, 0), [(-1, -1, -1), (-1, -1, 1), (-1, 1, 1), (-1, -1, -1), (-1, 1, 1), (-1, 1, -1)]),
        ((0, 1, 0), [(-1, 1, 1), (1, 1, 1), (1, 1, -1), (-1, 1, 1), (1, 1, -1), (-1, 1, -1)]),
        ((0, -1, 0), [(-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, -1), (1, -1, 1), (-1, -1, 1)]),
    ]

    pos_floats: list[float] = []
    nrm_floats: list[float] = []
    min_v = [1e9, 1e9, 1e9]
    max_v = [-1e9, -1e9, -1e9]
    for cx, cy, cz, sx, sy, sz in boxes:
        hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
        for nrm, corners in cube_faces:
            for vx, vy, vz in corners:
                px = cx + vx * hx
                py = cy + vy * hy
                pz = cz + vz * hz
                pos_floats.extend((px, py, pz))
                nrm_floats.extend((float(nrm[0]), float(nrm[1]), float(nrm[2])))
                min_v[0] = min(min_v[0], px)
                min_v[1] = min(min_v[1], py)
                min_v[2] = min(min_v[2], pz)
                max_v[0] = max(max_v[0], px)
                max_v[1] = max(max_v[1], py)
                max_v[2] = max(max_v[2], pz)

    n_verts = len(pos_floats) // 3
    pos_bin = struct.pack(f"<{len(pos_floats)}f", *pos_floats)
    nrm_bin = struct.pack(f"<{len(nrm_floats)}f", *nrm_floats)
    bin_raw = pos_bin + nrm_bin
    while len(bin_raw) % 4 != 0:
        bin_raw += b"\x00"

    gltf = {
        "asset": {"version": "2.0", "generator": "NoahVerifyProbe"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "NoahProbeHumanoid"}],
        "meshes": [{
            "primitives": [{
                "attributes": {"POSITION": 0, "NORMAL": 1},
                "material": 0,
            }],
        }],
        "materials": [{
            "name": "NoahAccent",
            "pbrMetallicRoughness": {
                "baseColorFactor": [0.36, 0.72, 0.98, 1.0],
                "metallicFactor": 0.25,
                "roughnessFactor": 0.42,
            },
        }],
        "buffers": [{"byteLength": len(bin_raw)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bin), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos_bin), "byteLength": len(nrm_bin), "target": 34962},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": n_verts,
                "type": "VEC3",
                "min": [round(x, 5) for x in min_v],
                "max": [round(x, 5) for x in max_v],
            },
            {
                "bufferView": 1,
                "componentType": 5126,
                "count": n_verts,
                "type": "VEC3",
            },
        ],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_raw)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    json_hdr = struct.pack("<II", len(json_bytes), 0x4E4F534A)
    bin_hdr = struct.pack("<II", len(bin_raw), 0x004E4942)
    return header + json_hdr + json_bytes + bin_hdr + bin_raw


def check_extended_pc_and_portable(lines: list[str], data_dir: Path, art_dir: Path) -> bool:
    lines.append("## 7. Чистый старт portable-сборки, Stage 2 (без мутаций), Web3D-орбита и аудио-зонд")
    import hashlib
    import zipfile
    import noah.actions as A
    from noah.ui import avatar_lib as alib
    from scripts.prepare_release import pack_portable_release

    ok = True

    # 7a. Чистый старт portable-архива БЕЗ исходников репозитория
    pack_out = data_dir / "pack_out"
    unpack_dir = data_dir / "portable_clean"
    port_app_data = data_dir / "portable_appdata"
    try:
        zip_path, sums_path, files_cnt = pack_portable_release(out_dir=pack_out)
        expected_sha = sums_path.read_text(encoding="utf-8").split()[0].strip()
        actual_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        assert expected_sha == actual_sha, "SHA256 mismatch in portable ZIP"

        unpack_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(unpack_dir)
        roots = [p for p in unpack_dir.iterdir() if p.is_dir() and p.name.startswith("Noah-v")]
        assert roots, f"Не найдена папка Noah-v* внутри {unpack_dir}"
        p_root = roots[0].resolve()

        port_app_data.mkdir(parents=True, exist_ok=True)
        probe_code = "\n".join([
            "import json, os, sys",
            "from pathlib import Path",
            f"pr = Path({str(p_root)!r}).resolve()",
            f"repo = Path({str(ROOT.resolve())!r}).resolve()",
            "def _keep(p):",
            "    if not p:",
            "        return False",
            "    try:",
            "        return Path(p).resolve() != repo",
            "    except Exception:",
            "        return True",
            "sys.path[:] = [str(pr)] + [p for p in sys.path if _keep(p)]",
            "import noah, noah.config as cfgmod, noah.paths as pmod, noah.skills as sk, noah.ui.avatar_lib as alib",
            "from noah.memory import Memory",
            "assert Path(noah.__file__).resolve().is_relative_to(pr), noah.__file__",
            "cfg = json.loads((pr / 'config.json').read_text(encoding='utf-8'))",
            "assert cfg.get('user_name', '') == ''",
            "assert ((cfg.get('email') or {}).get('address') or '') == ''",
            "assert (((cfg.get('remote') or {}).get('relay') or {}).get('secret') or '') == ''",
            "assert (cfg.get('telegram') or {}).get('chat_id', '') == ''",
            "assert alib.web3d_ready() is True",
            "skills_n = len(sk._registry().list_skills())",
            "assert skills_n >= 390, skills_n",
            "dd = pmod.app_data_dir()",
            "assert Path(dd).resolve() == Path(os.environ['NOAH_DATA_DIR']).resolve(), dd",
            "m = Memory(Path(dd) / 'portable_mem.db', profile='default')",
            "m.add('user', 'portable clean start ok', session='p1')",
            "assert len(m.search_dialogues('portable')) >= 1",
            "m.close()",
            "print(json.dumps({'skills': skills_n, 'data_dir': str(dd), 'web3d': True}))",
        ])
        penv = dict(os.environ)
        penv["NOAH_DATA_DIR"] = str(port_app_data)
        penv["NOAH_SKIP_AUTO_DOWNLOAD"] = "1"
        penv["PYTHONPATH"] = str(p_root)
        proc = subprocess.run(
            [sys.executable, "-c", probe_code],
            cwd=str(p_root),
            env=penv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if proc.returncode != 0:
            ok = False
            lines.append(f"- Portable чистый старт: **FAIL** (rc={proc.returncode})\n```\n{(proc.stdout + proc.stderr)[-800:]}\n```")
        else:
            meta = json.loads(proc.stdout.strip().splitlines()[-1])
            lines.append(
                f"- Portable чистый старт (`{zip_path.name}`, {files_cnt} файлов, SHA256 OK): "
                f"**OK** (`skills={meta.get('skills')}`, `web3d={meta.get('web3d')}`, секретов=0, `app_data_dir` изолирован)"
            )
    except Exception as exc:
        ok = False
        lines.append(f"- Portable чистый старт: ОШИБКА `{type(exc).__name__}: {exc}`")
    finally:
        shutil.rmtree(pack_out, ignore_errors=True)
        shutil.rmtree(unpack_dir, ignore_errors=True)
        shutil.rmtree(port_app_data, ignore_errors=True)

    # 7b. Неразрушающие системные проверки Этапа 2 (без изменений темы/реестра ПК)
    try:
        rc_svc, out_svc = _run_cmd(
            [sys.executable, str(ROOT / "scripts" / "install_service.py"), "--data-dir", str(data_dir / "svc"), "--dry-run", "--install"],
            timeout=20,
        )
        svc_ok = (rc_svc == 0 and '"dry_run": true' in out_svc.lower())
        wsb_msg = A.execute("sandbox_files", {"action": "wsb"})
        wsb_path = data_dir / "sandbox" / "files" / "noah_sandbox.wsb"
        wsb_ok = ("noah_sandbox.wsb" in wsb_msg) and wsb_path.is_file() and "<Configuration>" in wsb_path.read_text(encoding="utf-8")
        sb_tree = A.execute(
            "sandbox_python",
            {"code": "import subprocess, sys; r = subprocess.run([sys.executable, '-c', 'print(123)'], capture_output=True, text=True); print('CHILD:', r.stdout.strip())"},
        )
        sb_tree_ok = ("CHILD: 123" in sb_tree)
        left_res = A.execute("cleanup_leftovers_scan", {})
        left_ok = isinstance(left_res, str) and len(left_res.strip()) > 0
        gs_res = A.execute("game_saves", {"action": "scan"})
        gs_ok = isinstance(gs_res, str) and len(gs_res.strip()) > 0
        osb_res = A.execute("os_backup", {"action": "list"})
        osb_ok = isinstance(osb_res, str) and len(osb_res.strip()) > 0
        st2_ok = svc_ok and wsb_ok and sb_tree_ok and left_ok and gs_ok and osb_ok
        if not st2_ok:
            ok = False
        lines.append(
            f"- Stage 2 (без мутаций ОС): `install_service --dry-run`={svc_ok}, `.wsb`={wsb_ok}, "
            f"`sandbox_python`={sb_tree_ok}, `cleanup_leftovers_scan`={left_ok}, `game_saves(scan)`={gs_ok}, `os_backup(list)`={osb_ok}"
        )
    except Exception as exc:
        ok = False
        lines.append(f"- Stage 2 проверки: ОШИБКА `{type(exc).__name__}: {exc}`")

    # 7c. Глубокая проверка Web3D в QtWebEngine: 360° орбита, сброс и загрузка .glb с авто-ригом
    try:
        from noah.ui import avatar as avmod
    except Exception as exc:
        avmod = None
        lines.append(f"- Web3D QtWebEngine проверка пропущена (нет GUI/OpenGL библиотек: `{type(exc).__name__}: {exc}`).")

    if avmod is not None and bool(getattr(avmod, "_HAS_WEBENGINE", False)):
        av_ext = None
        probe_dir = alib.AVATARS_DIR / "probe-humanoid"
        try:
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QApplication
            if QApplication.instance() is None and hasattr(Qt, "AA_ShareOpenGLContexts"):
                QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
            app = QApplication.instance() or QApplication(["verify_hardware.py"])

            probe_dir.mkdir(parents=True, exist_ok=True)
            glb_path = probe_dir / "probe-humanoid.glb"
            glb_path.write_bytes(_build_probe_humanoid_glb())

            av_ext = avmod.Avatar(size=220, fps=20, renderer="auto", embedded=True)
            av_ext.set_style("android")
            av_ext.show()

            deadline = time.time() + 8.0
            while time.time() < deadline:
                app.processEvents()
                if av_ext._web_ready or av_ext._web_failed:
                    break
                time.sleep(0.05)

            api_st = _wait_web3d_api_ready(av_ext._web_view, app, timeout_s=8.0) if not av_ext._web_failed else "failed"
            for _ in range(8):
                app.processEvents()
                time.sleep(0.03)

            aria_path = alib.resolve_3d_model_path("aria-3d")
            aria_url = av_ext._web_server.model_url_for_path(aria_path) if (av_ext._web_server and aria_path) else ""

            def _run_web3d_probe(js_body: str, key: str = "__noahProbeRes") -> dict:
                if av_ext._web_view is None or av_ext._web_failed or api_st != "ready":
                    return {}
                full_js = (
                    f"window.{key} = '';"
                    "(async () => {"
                    "try {"
                    + js_body +
                    "} catch (e) {"
                    f"window.{key} = JSON.stringify({{done: true, loadOk: false, error: String(e)}});"
                    "}"
                    "})();"
                )
                av_ext._web_view.page().runJavaScript(full_js)
                t_js = time.time() + 12.0
                while time.time() < t_js:
                    cur_done = [False]
                    raw_box = [""]

                    def _on_probe(val, _done=cur_done, _raw=raw_box):
                        _raw[0] = str(val or "")
                        _done[0] = True

                    av_ext._web_view.page().runJavaScript(f"window.{key} || ''", _on_probe)
                    t_cb = time.time() + 0.6
                    while not cur_done[0] and time.time() < t_cb:
                        app.processEvents()
                        time.sleep(0.02)
                    if raw_box[0]:
                        try:
                            parsed = json.loads(raw_box[0])
                        except Exception:
                            parsed = {}
                        if isinstance(parsed, dict) and parsed.get("done"):
                            return parsed
                    time.sleep(0.05)
                return {}

            _run_web3d_probe(
                f"const r = await window.NoahAvatarAPI.setStyle('aria-3d', {json.dumps(aria_url)});"
                "const st = window.NoahAvatarAPI.getStats();"
                "window.__noahProbeRes = JSON.stringify({done:true, loadOk:Boolean(r&&r.ok), mode:st.mode});"
            )
            av_ext._push_web3d_orbit(42.0, -14.0)
            for _ in range(10):
                app.processEvents()
                time.sleep(0.04)
            av_ext.grab().save(str(art_dir / "avatar_web3d_orbit.png"))
            av_ext.reset_orbit()

            # 7c.1: Aria perch + shake + sleep
            aria_stats = _run_web3d_probe(
                f"const r = await window.NoahAvatarAPI.setStyle('aria-3d', {json.dumps(aria_url)});"
                "window.NoahAvatarAPI.setPerched(true);"
                "window.NoahAvatarAPI.triggerShake(0.85);"
                "window.NoahAvatarAPI.setSleeping(true);"
                "window.NoahAvatarAPI.setHovered(true);"
                "const st = window.NoahAvatarAPI.getStats();"
                "window.__noahProbeRes = JSON.stringify({done:true, loadOk:Boolean(r&&r.ok), mode:st.mode, springCount:st.springCount, arch:st.archetypeDetected});"
            )
            for _ in range(8):
                app.processEvents()
                time.sleep(0.04)
            av_ext.grab().save(str(art_dir / "avatar_web3d_aria_perch_sleep.png"))

            # 7c.2: seed-san.vrm -> hasRoboArm + secondary springs + hover
            seed_path = alib.resolve_3d_model_path("seed-san")
            seed_url = av_ext._web_server.model_url_for_path(seed_path) if (av_ext._web_server and seed_path) else ""
            seed_stats = _run_web3d_probe(
                f"const r = await window.NoahAvatarAPI.setStyle('seed-san', {json.dumps(seed_url)});"
                "window.NoahAvatarAPI.setPerched(false);"
                "window.NoahAvatarAPI.setSleeping(false);"
                "window.NoahAvatarAPI.setHovered(true);"
                "window.NoahAvatarAPI.setSpeaking(true, 0.85);"
                "const st = window.NoahAvatarAPI.getStats();"
                "window.__noahProbeRes = JSON.stringify({done:true, loadOk:Boolean(r&&r.ok), mode:st.mode, hasRoboArm:st.hasRoboArm, springCount:st.springCount, arch:st.archetypeDetected});"
            )
            for _ in range(8):
                app.processEvents()
                time.sleep(0.04)
            av_ext.grab().save(str(art_dir / "avatar_web3d_seed_san.png"))

            # 7c.3: .obj парсер + авто-архетип на реальной GPU WebEngine
            obj_path = probe_dir / "octa.obj"
            obj_path.write_text(
                "o Octa\n"
                "v 0 1 0\nv 0 -1 0\nv 1 0 0\nv -1 0 0\nv 0 0 1\nv 0 0 -1\n"
                "f 1 5 3\nf 1 3 6\nf 1 6 4\nf 1 4 5\n"
                "f 2 3 5\nf 2 6 3\nf 2 4 6\nf 2 5 4\n",
                encoding="utf-8",
            )
            obj_url = av_ext._web_server.model_url_for_path(obj_path) if av_ext._web_server else ""
            obj_stats = _run_web3d_probe(
                f"const r = await window.NoahAvatarAPI.setStyle('probe-obj', {json.dumps(obj_url)});"
                "const st = window.NoahAvatarAPI.getStats();"
                "window.__noahProbeRes = JSON.stringify({done:true, loadOk:Boolean(r&&r.ok), mode:st.mode, triangles:st.triangles, arch:st.archetypeDetected});"
            )
            for _ in range(8):
                app.processEvents()
                time.sleep(0.04)
            av_ext.grab().save(str(art_dir / "avatar_web3d_obj.png"))

            # Загрузка процедурного .glb + проверка autoRigStaticHumanoid через NoahAvatarAPI
            stats_box: dict = {}
            if av_ext._web_view is not None and av_ext._web_server is not None and not av_ext._web_failed and api_st == "ready":
                murl = av_ext._web_server.model_url_for_path(glb_path)
                stats_box = _run_web3d_probe(
                    "if (!window.NoahAvatarAPI || !window.NoahAvatarAPI.setStyle) {"
                    "window.__noahProbeGlbJson = JSON.stringify({done: true, loadOk: false, error: 'NoahAvatarAPI missing'});"
                    "return;"
                    "}"
                    f"const r = await window.NoahAvatarAPI.setStyle('probe-humanoid', {json.dumps(murl)});"
                    "const st = window.NoahAvatarAPI.getStats();"
                    "window.__noahProbeGlbJson = JSON.stringify({"
                    "done: true, loadOk: Boolean(r && r.ok), mode: st.mode, webgl: st.webgl, "
                    "hasBones: st.hasBones, autoRigged: st.autoRigged, triangles: st.triangles, "
                    "error: (r && r.error) ? String(r.error) : ''"
                    "});",
                    key="__noahProbeGlbJson",
                )
                for _ in range(6):
                    app.processEvents()
                    time.sleep(0.03)
                av_ext.grab().save(str(art_dir / "avatar_web3d_glb.png"))

            round2_ok = (
                bool(seed_stats.get("loadOk"))
                and bool(seed_stats.get("hasRoboArm"))
                and int(seed_stats.get("springCount") or 0) > 0
                and int(aria_stats.get("springCount") or 0) > 0
                and bool(obj_stats.get("loadOk"))
                and obj_stats.get("mode") == "obj"
                and int(obj_stats.get("triangles") or 0) >= 8
            )
            probe_ok = (
                not av_ext._web_failed
                and api_st == "ready"
                and bool(stats_box)
                and bool(stats_box.get("loadOk"))
                and bool(stats_box.get("webgl"))
                and stats_box.get("mode") == "glb"
                and bool(stats_box.get("hasBones"))
                and bool(stats_box.get("autoRigged"))
                and int(stats_box.get("triangles") or 0) > 0
                and round2_ok
            )
            lines.append(
                f"- Web3D орбита и GLB+AutoRig: web_ready=`{av_ext._web_ready}`, api=`{api_st}`, "
                f"stats=`{json.dumps({k: stats_box.get(k) for k in ('loadOk', 'mode', 'webgl', 'hasBones', 'autoRigged', 'triangles', 'error')}, ensure_ascii=False)}`"
            )
            lines.append(
                f"- Web3D Round2 (seed-san roboArm/springs, aria perch/sleep, .obj parser): "
                f"seed=`{json.dumps(seed_stats, ensure_ascii=False)}`, aria=`{json.dumps(aria_stats, ensure_ascii=False)}`, obj=`{json.dumps(obj_stats, ensure_ascii=False)}`"
            )
            if not probe_ok:
                ok = False
        except Exception as exc:
            ok = False
            lines.append(f"- Web3D углублённая проверка: ОШИБКА `{type(exc).__name__}: {exc}`")
        finally:
            if av_ext is not None:
                try:
                    av_ext.shutdown_web3d()
                    av_ext.close()
                except Exception:
                    pass
            shutil.rmtree(probe_dir, ignore_errors=True)

    # 7d. Неблокирующий зонд реального аудио-входа (без распознавания речи)
    try:
        import sounddevice as sd
        in_idx = None
        in_sr = 16000
        for i, d in enumerate(sd.query_devices()):
            if int(d.get("max_input_channels") or 0) > 0:
                in_idx = i
                in_sr = int(float(d.get("default_samplerate") or 16000))
                break
        if in_idx is not None:
            buf = sd.rec(max(160, int(0.12 * in_sr)), samplerate=in_sr, channels=1, dtype="float32", device=in_idx)
            sd.wait()
            peak = float(abs(buf).max()) if getattr(buf, "size", 0) else 0.0
            lines.append(f"- Зонд аудио-входа (`device={in_idx}`, `sr={in_sr}`): **OK** (frames={len(buf)}, peak={peak:.5f})")
        else:
            lines.append("- Зонд аудио-входа: входные аудиоустройства не обнаружены (пропущено).")
    except Exception as exc:
        lines.append(f"- Зонд аудио-входа: предупреждение `{type(exc).__name__}: {exc}`")

    lines.append("")
    return ok


def main() -> int:
    art_dir = Path(os.environ.get("VERIFY_ARTIFACTS_DIR") or (ROOT / "ci_artifacts")).resolve()
    art_dir.mkdir(parents=True, exist_ok=True)

    # Всегда своя отдельная папка данных, чтобы тестовые карточки/приложения
    # verify_hardware.py не протекали в общую NOAH_DATA_DIR перед запуском pytest.
    tmp_data = Path(tempfile.mkdtemp(prefix="noah_hw_verify_")).resolve()
    os.environ["NOAH_DATA_DIR"] = str(tmp_data)

    import noah.config as cfgmod
    import noah.paths as pmod_paths
    iso_cfg = tmp_data / "config.json"
    if (ROOT / "config.json").is_file():
        shutil.copy2(ROOT / "config.json", iso_cfg)
    cfgmod.CONFIG_PATH = iso_cfg
    pmod_paths.set_data_dir_override(str(tmp_data))

    default_cache = Path(os.environ.get("RUNNER_TOOL_CACHE") or tempfile.gettempdir()) / "_noah_ci_cache"
    cache_dir = Path(os.environ.get("NOAH_CI_CACHE") or default_cache).resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)

    lines: list[str] = [
        "# Отчёт проверки «Ноя» на реальном ПК",
        f"- Ветка/коммит: `{os.environ.get('GITHUB_REF_NAME', 'local')}` @ `{os.environ.get('GITHUB_SHA', 'working-tree')[:10]}`",
        "",
    ]

    ok_all = True
    hw_info = {"prof": {}}
    try:
        try:
            hw_info = check_hardware_and_plan(lines)
        except Exception as exc:
            ok_all = False
            lines.append(f"- ОШИБКА раздела 1 (железо): `{type(exc).__name__}: {exc}`\n")
        try:
            if not check_gui_pyside6(lines, art_dir):
                ok_all = False
        except Exception as exc:
            ok_all = False
            lines.append(f"- ОШИБКА раздела 2 (GUI): `{type(exc).__name__}: {exc}`\n")
        try:
            if not check_prismml_and_server(lines, cache_dir, hw_info):
                ok_all = False
        except Exception as exc:
            ok_all = False
            lines.append(f"- ОШИБКА раздела 3 (PrismML): `{type(exc).__name__}: {exc}`\n")
        try:
            if not check_audio_and_voice(lines):
                ok_all = False
        except Exception as exc:
            ok_all = False
            lines.append(f"- ОШИБКА раздела 4 (голос): `{type(exc).__name__}: {exc}`\n")
        try:
            if not check_all_subsystems(lines, tmp_data):
                ok_all = False
        except Exception as exc:
            ok_all = False
            lines.append(f"- ОШИБКА раздела 5 (подсистемы): `{type(exc).__name__}: {exc}`\n")
        try:
            if not check_stage5_subsystems(lines, tmp_data, art_dir):
                ok_all = False
        except Exception as exc:
            ok_all = False
            lines.append(f"- ОШИБКА раздела 6 (Web3D / VoiceDirector): `{type(exc).__name__}: {exc}`\n")
        try:
            if not check_extended_pc_and_portable(lines, tmp_data, art_dir):
                ok_all = False
        except Exception as exc:
            ok_all = False
            lines.append(f"- ОШИБКА раздела 7 (Portable / Stage 2 / Web3D / Аудио): `{type(exc).__name__}: {exc}`\n")
    finally:
        report_path = art_dir / "verify_report.md"
        report_path.write_text("\n".join(lines), encoding="utf-8")
        print("\n".join(lines))
        try:
            shutil.rmtree(tmp_data, ignore_errors=True)
        except Exception:
            pass
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
