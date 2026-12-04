#!/usr/bin/env python3
"""Безопасная диагностика Ноя на реальном ПК (GPU, GUI PySide6, PrismML, selfdev, mail).

Скрипт предназначен как для локального запуска на ПК, так и для GitHub Actions
self-hosted runner. Все настройки/БД пишутся в изолированную папку NOAH_DATA_DIR
(не трогает пользовательский конфиг в AppData / ~/.config).

Переменные окружения (опционально):
  NOAH_CI_CACHE           Папка постоянного кэша (PrismML бинарники, модели .gguf)
  VERIFY_SETUP_PRISMML    "1" (по умолч.) — скачать и проверить бинарник PrismML
  VERIFY_DOWNLOAD_BONSAI  "1" — скачать Ternary-Bonsai-2.5-27B-Q2_0.gguf (~7.67 ГБ)
                          и замерить реальный VRAM/RAM offload
  VERIFY_RUN_SERVER_TEST  "1" (по умолч.) — если в кэше есть .gguf, поднять
                          llama-server и замерить nvidia-smi + /v1/models
  VERIFY_ARTIFACTS_DIR    Куда сохранять отчёт и PNG-скриншоты (по умолч. ci_artifacts)
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _flag(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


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
    rc_v, out_v = _run_cmd(["nvidia-smi"])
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
    import noah.hardware as hw
    import noah.ipw as ipw
    import noah.llama_server as ls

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
    est_vram = ipw.estimate_model_vram_gb("Ternary-Bonsai-2.5-27B-Q2_0.gguf")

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
    lines.append("")
    return {"prof": prof, "backend": backend, "plan": plan, "smi": smi}


def check_gui_pyside6(lines: list[str], art_dir: Path) -> bool:
    lines.append("## 2. Графический интерфейс PySide6 (noah/ui/panel.py)")
    # Если без дисплея на Linux — автоматически используем offscreen
    if sys.platform != "win32" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    try:
        from PySide6.QtWidgets import QApplication, QScrollArea
        import noah.ui.panel as pmod
        import noah.config as cfgmod
    except Exception as exc:
        lines.append(f"- ОШИБКА импорта PySide6/panel: `{type(exc).__name__}: {exc}`\n")
        return False

    class _DummyBus:
        def __init__(self, *a, **kw):
            pass
        def start(self):
            pass
        def stop(self):
            pass
        def send(self, msg):
            pass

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
    try:
        win = pmod.Panel(port=8765)
        win.resize(1240, 860)
        win.show()
        win._switch_page(win.PAGE_SETTINGS)
        if hasattr(win, "cb_settings_simple"):
            win.cb_settings_simple.setChecked(False)
        for _ in range(5):
            app.processEvents()
            time.sleep(0.05)

        widgets = [
            "cmb_local_provider", "cmb_local_flavor", "ed_vram_cap", "btn_setup_prismml",
            "cmb_selfdev_mode", "ed_selfdev_idle", "ed_selfdev_port",
            "cb_email_on", "cmb_email_preset", "ed_email_addr", "ed_email_pass",
            "ed_email_imap", "ed_email_smtp", "ed_vt_key",
        ]
        bad_geo = []
        for name in widgets:
            w = getattr(win, name, None)
            if w is None or w.size().width() <= 10 or w.size().height() <= 10:
                bad_geo.append(name)

        win.cmb_local_provider.setCurrentText("llamacpp")
        win.cmb_selfdev_mode.setCurrentIndex(0)
        win.ed_email_addr.setText("ci-check@yandex.ru")
        win._save_settings(silent=True)

        saved = cfgmod.load()
        assert saved["brains"]["local"]["provider"] == "llamacpp"
        assert saved["brains"]["vram_cap_gb"] == 8.0
        assert saved["mind"]["selfdev_mode"] == "background_first"
        assert saved["email"]["address"] == "ci-check@yandex.ru"
        for kept in ("telegram", "discord", "gmail"):
            assert kept in saved, f"Потерян раздел {kept}"
        assert "virustotal" in saved.get("security", {})

        # Сохраняем 2 скриншота страницы настроек в артефакты
        settings_page = win.stack.widget(win.PAGE_SETTINGS)
        scroll = settings_page.findChild(QScrollArea)
        if scroll is not None:
            scroll.ensureWidgetVisible(win.cmb_local_provider, 0, 140)
            app.processEvents()
            p1 = art_dir / "panel_settings_local.png"
            win.grab().save(str(p1))

            scroll.ensureWidgetVisible(win.ed_vt_key, 0, 140)
            app.processEvents()
            p2 = art_dir / "panel_settings_selfdev_mail.png"
            win.grab().save(str(p2))
            lines.append(f"- Скриншоты сохранены: `{p1.name}`, `{p2.name}` (размер окна `{win.width()}x{win.height()}`)")

        qpa = app.platformName()
        lines.append(f"- Qt platform plugin: **`{qpa}`** | Геометрия 14 новых виджетов: `{'OK' if not bad_geo else 'BAD: ' + ','.join(bad_geo)}`")
        lines.append("- Автосохранение настроек в изолированный `NOAH_DATA_DIR`: **OK** (все разделы сохранены)\n")
        return not bad_geo
    except Exception as exc:
        import traceback
        lines.append(f"- ОШИБКА GUI-проверки: `{type(exc).__name__}: {exc}`\n```\n{traceback.format_exc()[-1200:]}\n```\n")
        return False
    finally:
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
    lines.append("## 3. PrismML llama.cpp (релиз GitHub, бинарник на GPU и сервер)")
    import noah.llama_server as ls
    import noah.modelstore as ms

    exe_name = ls._server_exe_name()
    bin_prism = ROOT / "bin" / "prismml"
    cache_prism = cache_dir / "prismml"

    # Восстанавливаем из постоянного кэша раннера, если уже скачан ранее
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
            # Сохраняем в кэш вне git checkout (без _archives)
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

    # Пробный запуск самого бинарника на железе ПК (без весов)
    rc_ver, out_ver = _run_cmd([str(exe_path), "--version"], timeout=15)
    lines.append(f"- `{exe_path.name} --version` (rc={rc_ver}): `{out_ver.splitlines()[0] if out_ver else '-'}`")
    if rc_ver != 0:
        lines.append(f"- ОШИБКА запуска бинарника (отсутствует CUDA/VCRuntime DLL?): `{out_ver[:400]}`\n")
        return False

    # Проверяем, какие GPU-устройства видит llama-server (--list-devices)
    rc_dev, out_dev = _run_cmd([str(exe_path), "--list-devices"], timeout=20)
    if rc_dev == 0 and out_dev:
        dev_preview = "; ".join([ln.strip() for ln in out_dev.splitlines() if ln.strip()][:6])
        lines.append(f"- Устройства GPU внутри `llama-server --list-devices`: `{dev_preview}`")

    # Ищем .gguf в кэше (или качаем Bonsai 27B Q2_0, только если явно включено)
    models_dir = cache_dir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    gguf_files = sorted(models_dir.glob("*.gguf"))

    if _flag("VERIFY_DOWNLOAD_BONSAI", "0"):
        spec = ms.spec_for_model("bonsai-2.5-27b-q2")
        if spec:
            target_gguf = models_dir / spec.filename
            if not target_gguf.exists():
                lines.append(f"- Скачивание `{spec.filename}` (~{spec.size_gb} ГБ) с HuggingFace...")
                from noah import dlman
                _last_log = [0.0]

                def _dl_progress(pct: float, note: str) -> None:
                    now = time.time()
                    if now - _last_log[0] >= 10.0 or pct >= 0.99:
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
                )
            gguf_files = [target_gguf]

    if gguf_files and _flag("VERIFY_RUN_SERVER_TEST", "1"):
        gguf = gguf_files[0]
        smi_before = _nvidia_smi_snapshot()
        lines.append(f"- Тестовый подъём `llama-server` на модели `{gguf.name}` (порт 8080, vram_cap=8.0 ГБ)...")
        plan = ls.adaptive_launch_plan(str(gguf), ctx=4096, vram_cap_gb=8.0, prof=hw_info["prof"])
        port = 18080  # не конфликтуем с живым 8080 если он вдруг занят на ПК
        cmd = [
            str(exe_path),
            "-m", str(gguf),
            "--host", "127.0.0.1",
            "--port", str(port),
            "-c", str(plan.get("ctx", 4096)),
            "--n-gpu-layers", str(plan.get("n_gpu_layers", "auto")),
            "--cache-type-k", str(plan.get("cache_type_k", "q8_0")),
            "--cache-type-v", str(plan.get("cache_type_v", "q8_0")),
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        try:
            import requests
            ok_up = False
            deadline = time.time() + 180
            while time.time() < deadline:
                if proc.poll() is not None:
                    break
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
                resp = requests.post(
                    f"http://127.0.0.1:{port}/v1/chat/completions",
                    json={"model": gguf.name, "messages": [{"role": "user", "content": "Ответь одним словом: Работает."}], "max_tokens": 24},
                    timeout=60,
                )
                txt = ""
                if resp.status_code == 200:
                    txt = resp.json()["choices"][0]["message"]["content"].strip()
                used_b = smi_before.get("gpus", [{}])[0].get("vram_used_mb", "?")
                used_a = smi_after.get("gpus", [{}])[0].get("vram_used_mb", "?")
                lines.append(f"- Сервер поднялся (`health=200`), тестовый ответ: `{txt[:120]}`")
                lines.append(f"- Замер VRAM на GPU: до `{used_b} MiB` -> после загрузки модели `{used_a} MiB`")
            else:
                out_tail = proc.stdout.read(2000) if proc.stdout else ""
                lines.append(f"- ОШИБКА: `llama-server` не поднялся за 180с (rc={proc.poll()}): `{out_tail[-500:]}`")
                return False
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=10)
            except Exception:
                proc.kill()
    else:
        lines.append("- Локальных `.gguf` моделей в кэше пока нет — серверная загрузка пропущена (можно включить `download_bonsai_27b=true` в `workflow_dispatch`).")

    lines.append("")
    return True


def check_mind_and_mail(lines: list[str], data_dir: Path) -> bool:
    lines.append("## 4. Саморазвитие (selfdev), Разум и Почта IMAP/SMTP")
    import noah.actions.email_imap as em
    from noah.mind.evolution import EvolutionEngine

    rep = data_dir / "selftest_report.txt"
    rc_st, out_st = _run_cmd([sys.executable, "-m", "noah.mind.selftest", "--report", str(rep)], timeout=120)
    tail_st = [ln.strip() for ln in out_st.splitlines() if "ИТОГ:" in ln or "OK " in ln]
    summary_st = tail_st[-1] if tail_st else (out_st.splitlines()[-1] if out_st else "-")
    lines.append(f"- `noah.mind.selftest` (rc=`{rc_st}`): `{summary_st}`")

    ev = EvolutionEngine(data_dir / "ev_test", cfg={
        "selfdev_mode": "background_first",
        "idle_wait_sec": 180,
        "background_interval_min": 60,
        "night_secondary_enabled": True,
    })
    ev.set_evolve(True)
    ev.mark_user_activity(1000.0)
    blocked = ev.pulse(now=1050.0) is None
    lines.append(f"- `EvolutionEngine` (пауза при активном пользователе < 180с): `{'OK' if blocked else 'FAIL'}`")
    lines.append(f"- `mail('status')` по умолчанию: `{em.mail('status')}`\n")
    return rc_st == 0 and blocked


def main() -> int:
    art_dir = Path(os.environ.get("VERIFY_ARTIFACTS_DIR") or (ROOT / "ci_artifacts")).resolve()
    art_dir.mkdir(parents=True, exist_ok=True)

    # Изолированная data_dir для проверки (не трогает пользовательскую БД/конфиг!)
    tmp_data = Path(os.environ.get("NOAH_DATA_DIR") or tempfile.mkdtemp(prefix="noah_verify_data_")).resolve()
    tmp_data.mkdir(parents=True, exist_ok=True)
    os.environ["NOAH_DATA_DIR"] = str(tmp_data)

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
            if not check_mind_and_mail(lines, tmp_data):
                ok_all = False
        except Exception as exc:
            ok_all = False
            lines.append(f"- ОШИБКА раздела 4 (selfdev/mail): `{type(exc).__name__}: {exc}`\n")
    finally:
        report_path = art_dir / "verify_report.md"
        report_path.write_text("\n".join(lines), encoding="utf-8")
        print("\n".join(lines))
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
