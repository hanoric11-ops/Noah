#!/usr/bin/env python3
"""Safely start and verify already-installed Studio engines on the Windows runner.

This does not install packages unless the workflow's explicit dependency-install
input is enabled. It never submits MoneyPrinterTurbo generation requests (that
endpoint may call paid/external providers). A tiny ComfyUI image smoke test is
optional and uses only the local ComfyUI API and an existing model.
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DEFAULT_URLS = {
    "comfyui": "http://127.0.0.1:8188",
    "moneyprinter": "http://127.0.0.1:8085",
}
ENGINE_FOLDERS = {
    "comfyui": ("ComfyUI", "ComfyUI_windows_portable/ComfyUI"),
    "moneyprinter": ("MoneyPrinterTurbo",),
}


def _artifact_dir() -> Path:
    path = Path(os.environ.get("VERIFY_ARTIFACTS_DIR") or ROOT / "ci_artifacts").resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _redact_text(value: object) -> str:
    text = str(value or "")
    for raw_root in (str(Path.home()), os.environ.get("USERPROFILE", "")):
        if raw_root:
            text = re.sub(re.escape(raw_root), "%USERPROFILE%", text, flags=re.IGNORECASE)
    text = re.sub(r"(?i)[A-Z]:\\Users\\[^\\\s]+", r"%USERPROFILE%", text)
    text = re.sub(r"(?i)(api[_ -]?key|access[_ -]?token|refresh[_ -]?token|client[_ -]?secret|password|secret)\s*([:=])\s*([^\s,;]+)", r"\1\2<redacted>", text)
    text = re.sub(r"(?i)(authorization\s*:\s*bearer\s+)[^\s]+", r"\1<redacted>", text)
    text = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{16,}", "Bearer <redacted>", text)
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}\b", "<redacted-token>", text)
    return text


def _explicit_engine_dir(engine: str) -> str:
    direct = os.environ.get(f"NOAH_STUDIO_{engine.upper()}_DIR", "").strip()
    if direct:
        return direct
    raw = os.environ.get("STUDIO_ENGINE_PATHS", "").strip()
    if not raw:
        return ""
    try:
        paths = json.loads(raw)
        value = paths.get(engine, "") if isinstance(paths, dict) else ""
        return str(value).strip() if isinstance(value, str) else ""
    except Exception:
        return ""


def _path_candidates(engine: str) -> list[Path]:
    """Search only conventional Noah/engine folders; do not recursively crawl disks."""
    found: list[Path] = []

    def add(path: Path) -> None:
        try:
            resolved = path.resolve(strict=False)
        except Exception:
            resolved = path
        if all(os.path.normcase(str(resolved)) != os.path.normcase(str(p)) for p in found):
            found.append(resolved)

    direct_env = _explicit_engine_dir(engine)
    if direct_env:
        add(Path(direct_env).expanduser())

    roots: list[Path] = []

    def add_root(path: Path | str | None) -> None:
        if not path:
            return
        try:
            p = Path(path).expanduser()
        except (TypeError, ValueError):
            return
        if all(os.path.normcase(str(p)) != os.path.normcase(str(x)) for x in roots):
            roots.append(p)

    home = Path.home()
    program_data = Path(os.environ.get("PROGRAMDATA") or r"C:\ProgramData")
    local_app_data = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    roaming_app_data = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    custom_data = os.environ.get("NOAH_DIAG_USER_DATA_DIR", "").strip()
    if custom_data:
        add_root(Path(custom_data).expanduser())

    for root in (
        home,
        home / "Documents",
        home / "Desktop",
        ROOT,
        ROOT / "data",
        program_data,
        program_data / "Noah",
        local_app_data,
        local_app_data / "Noah",
        local_app_data / "Programs",
        local_app_data / "Programs" / "Noah",
        roaming_app_data,
        roaming_app_data / "Noah",
        Path("C:/"),
        Path("C:/Program Files"),
        Path("C:/Program Files/Noah"),
        Path("C:/Program Files (x86)/Noah"),
        Path("C:/Noah"),
        Path("D:/"),
        Path("D:/Noah"),
    ):
        add_root(root)

    # The self-hosted Actions service may run as NetworkService, so also inspect
    # fixed Noah locations inside user profiles without enumerating their files.
    users_root = Path("C:/Users")
    try:
        profiles = sorted((p for p in users_root.iterdir() if p.is_dir()), key=lambda p: str(p).lower())
    except OSError:
        profiles = []
    for profile in profiles:
        for root in (
            profile,
            profile / "Documents",
            profile / "Desktop",
            profile / "AppData" / "Local",
            profile / "AppData" / "Local" / "Noah",
            profile / "AppData" / "Local" / "Programs",
            profile / "AppData" / "Local" / "Programs" / "Noah",
            profile / "AppData" / "Roaming",
            profile / "AppData" / "Roaming" / "Noah",
        ):
            add_root(root)

    # An explicit shared engines root is useful for custom installs; per-engine
    # *_DIR overrides above take precedence for their respective engine.
    shared_root = os.environ.get("NOAH_STUDIO_ENGINES_DIR", "").strip()
    if shared_root:
        add_root(Path(shared_root).expanduser())

    for root in roots:
        for relative in (
            Path(""),
            Path("studio") / "engines",
            Path("data") / "studio" / "engines",
            Path("Noah") / "studio" / "engines",
            Path("Noah") / "data" / "studio" / "engines",
        ):
            base = root / relative
            for folder in ENGINE_FOLDERS[engine]:
                add(base / Path(folder))

    # Include current directory only as a final development-install fallback.
    add(ROOT / "data" / "studio" / "engines" / "ComfyUI") if engine == "comfyui" else add(ROOT / "data" / "studio" / "engines" / "MoneyPrinterTurbo")
    return found


def _is_engine_dir(engine: str, path: Path) -> bool:
    return (path / "main.py").is_file() if engine == "comfyui" else ((path / "main.py").is_file() or (path / "webui.py").is_file())


def _find_engine(engine: str) -> Path | None:
    for path in _path_candidates(engine):
        try:
            if _is_engine_dir(engine, path):
                return path
        except OSError:
            continue
    return None


def _config_candidates() -> list[Path]:
    paths: list[Path] = []

    def add(path: Path | str | None) -> None:
        if not path:
            return
        p = Path(path).expanduser()
        if all(os.path.normcase(str(p)) != os.path.normcase(str(x)) for x in paths):
            paths.append(p)

    explicit = os.environ.get("NOAH_CONFIG_PATH", "").strip()
    if explicit:
        add(explicit)
    custom_data = os.environ.get("NOAH_DIAG_USER_DATA_DIR", "").strip()
    if custom_data:
        add(Path(custom_data).expanduser() / "config.json")

    home = Path.home()
    local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    program_data = Path(os.environ.get("PROGRAMDATA") or r"C:\ProgramData")
    app_roots = (
        program_data / "Noah",
        local / "Noah",
        local / "Programs" / "Noah",
        roaming / "Noah",
        Path("C:/Program Files/Noah"),
        Path("C:/Program Files (x86)/Noah"),
        Path("C:/Noah"),
        Path("D:/Noah"),
        home,
    )
    for root in app_roots:
        add(root / "config.json")
        add(root / "data" / "config.json")
    try:
        profiles = sorted((p for p in Path("C:/Users").iterdir() if p.is_dir()), key=lambda p: str(p).lower())
    except OSError:
        profiles = []
    for profile in profiles:
        for root in (
            profile,
            profile / "AppData" / "Local" / "Noah",
            profile / "AppData" / "Local" / "Programs" / "Noah",
            profile / "AppData" / "Roaming" / "Noah",
        ):
            add(root / "config.json")
            add(root / "data" / "config.json")
    add(ROOT / "config.json")
    return paths


def _load_studio_settings() -> tuple[dict, str]:
    """Read only Studio URLs/model; never emit or serialize other config fields."""
    for path in _config_candidates():
        try:
            if not path.is_file():
                continue
            raw = json.loads(path.read_text(encoding="utf-8"))
            sec = raw.get("studio") if isinstance(raw, dict) else None
            if not isinstance(sec, dict):
                continue
            return ({
                "comfy": str(sec.get("comfy_url") or raw.get("studio_comfy_url") or DEFAULT_URLS["comfyui"]).rstrip("/"),
                "moneyprinter": str(sec.get("moneyprinter_url") or raw.get("studio_moneyprinter_url") or DEFAULT_URLS["moneyprinter"]).rstrip("/"),
                "model": str(sec.get("model") or raw.get("studio_model") or "").strip(),
                "video_model": str(sec.get("video_model") or raw.get("studio_video_model") or "").strip(),
                "timeout": 60,
                "mp_custom": bool(str(sec.get("moneyprinter_url") or raw.get("studio_moneyprinter_url") or "").strip()),
            }, _redact_text(path))
        except Exception:
            continue
    return ({
        "comfy": DEFAULT_URLS["comfyui"],
        "moneyprinter": DEFAULT_URLS["moneyprinter"],
        "model": "",
        "video_model": "",
        "timeout": 60,
        "mp_custom": False,
    }, "built-in loopback defaults")


def _local_endpoint(engine: str, raw_url: str) -> tuple[str | None, str]:
    try:
        parsed = urlsplit(str(raw_url or ""))
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "http" or host not in {"127.0.0.1", "localhost", "::1"} or parsed.username or parsed.password:
            return None, "configured endpoint is not a plain loopback HTTP URL; not contacted"
        port = parsed.port or (8188 if engine == "comfyui" else 8085)
        # Retain a URL path if one was configured; APIs below are appended to it.
        base = f"http://{host}:{port}{parsed.path.rstrip('/')}"
        return base, f"loopback:{port}"
    except Exception:
        return None, "configured endpoint is invalid; not contacted"


def _gpu_summary() -> str:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return "not detected by nvidia-smi"
    try:
        result = subprocess.run(
            [exe, "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=8, check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return _redact_text("; ".join(result.stdout.strip().splitlines())[:500])
    except Exception:
        pass
    return "nvidia-smi found, query failed"


@contextlib.contextmanager
def _diagnostic_engine_python(engine_path: Path | None, studio):
    """Use CI's selected interpreter only when the install has no usable Python."""
    previous = os.environ.get("NOAH_ENGINE_PYTHON")
    runner_python = str(os.environ.get("NOAH_PY") or "").strip()
    if not previous and engine_path and runner_python and Path(runner_python).is_file():
        try:
            installed_python = studio._engine_python(engine_path)
        except Exception:
            installed_python = ""
        if not installed_python:
            os.environ["NOAH_ENGINE_PYTHON"] = runner_python
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("NOAH_ENGINE_PYTHON", None)
        else:
            os.environ["NOAH_ENGINE_PYTHON"] = previous


@contextlib.contextmanager
def _clean_engine_environment():
    """Avoid inheriting CI secrets and import paths into installed engine processes."""
    original = dict(os.environ)
    secret_markers = ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "API_KEY", "ACCESS_KEY")
    ci_prefixes = ("GITHUB_", "ACTIONS_", "RUNNER_", "GH_")
    remove = []
    for key in os.environ:
        upper = key.upper()
        if upper.startswith(ci_prefixes) or any(marker in upper for marker in secret_markers):
            remove.append(key)
    remove.extend((
        "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "NOAH_CONFIG_PATH", "NOAH_PY",
        "NOAH_CI_CACHE", "NOAH_DIAG_CONFIG_BACKUP", "NOAH_DIAG_USER_DATA_DIR",
        "STUDIO_ENGINE_PATHS", "STUDIO_INSTALL_ENGINE_DEPENDENCIES", "VERIFY_ARTIFACTS_DIR",
    ))
    for key in set(remove):
        os.environ.pop(key, None)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(original)


def _install_moneyprinter_dependencies(path: Path | None, settings: dict, studio) -> dict:
    """Install a requested MoneyPrinterTurbo requirements file and restore config.toml."""
    if path is None:
        return {"ok": False, "message": "MoneyPrinterTurbo install path was not found."}
    url, note = _local_endpoint("moneyprinter", settings["moneyprinter"])
    if not url:
        return {"ok": False, "message": note}
    engine_cfg = dict(settings)
    engine_cfg["moneyprinter"] = url
    try:
        if studio._engine_api_ready("moneyprinter", engine_cfg):
            return {
                "ok": True,
                "skipped": True,
                "message": "MoneyPrinterTurbo API is already ready; dependency install skipped.",
            }
    except Exception:
        pass

    config_path = path / "config.toml"
    snapshot = _snapshot_file(config_path)
    if snapshot is None:
        return {
            "ok": False,
            "config_restore": "FAILED to back up config.toml",
            "message": "Dependency install skipped because config.toml could not be safely backed up.",
        }
    try:
        with _clean_engine_environment():
            outcome = studio.studio_engine_install(engine="moneyprinter", target_dir=str(path))
    except Exception as exc:
        outcome = {"ok": False, "message": f"Install exception: {type(exc).__name__}: {_redact_text(exc)}"}
    restored = _restore_file(config_path, snapshot)
    outcome = dict(outcome) if isinstance(outcome, dict) else {"ok": False, "message": str(outcome)}
    outcome["config_restore"] = "restored" if restored else "FAILED to restore original config.toml"
    if not restored:
        outcome["ok"] = False
        outcome["message"] = f"{outcome.get('message', 'Dependency install finished')}; config.toml restore failed."
    return outcome


def _snapshot_file(path: Path) -> tuple[bool, bytes, tuple[int, int, int] | None] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return False, b"", None
    except OSError:
        return None
    try:
        return True, path.read_bytes(), (st.st_mode, st.st_atime_ns, st.st_mtime_ns)
    except OSError:
        # Unknown file state is not equivalent to a missing file: refuse a
        # potentially destructive restore rather than deleting an unreadable config.
        return None


def _restore_file(path: Path, snapshot: tuple[bool, bytes, tuple[int, int, int] | None]) -> bool:
    existed, contents, stat_values = snapshot
    try:
        if existed:
            if path.is_file() and path.read_bytes() == contents:
                return True
            path.write_bytes(contents)
            if stat_values:
                mode, atime_ns, mtime_ns = stat_values
                path.chmod(mode)
                os.utime(path, ns=(atime_ns, mtime_ns))
        else:
            path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _tail(path: Path, limit: int = 5000) -> str:
    try:
        return _redact_text(path.read_text(encoding="utf-8", errors="replace")[-limit:].strip())
    except OSError:
        return ""


def _engine_run(engine: str, path: Path | None, settings: dict, studio, *, keep_alive: bool = False) -> dict:
    label = "ComfyUI" if engine == "comfyui" else "MoneyPrinterTurbo"
    setting_key = "comfy" if engine == "comfyui" else "moneyprinter"
    url, endpoint_note = _local_endpoint(engine, settings[setting_key])
    result = {
        "label": label,
        "path": _redact_text(path) if path else "not found in conventional install locations",
        "endpoint": endpoint_note,
        "started_by_diagnostic": False,
        "api_ready": False,
        "message": "",
        "log": "",
        "config_restore": "not modified",
        "checkpoints": [],
        "generation": "not requested",
    }
    if not url:
        result["message"] = endpoint_note
        return result

    engine_cfg = dict(settings)
    for key, name in (("comfy", "comfyui"), ("moneyprinter", "moneyprinter")):
        local_url, _ = _local_endpoint(name, settings[key])
        engine_cfg[key] = local_url or "http://127.0.0.1:1"
    engine_cfg[setting_key] = url
    studio._cfg = lambda: engine_cfg
    studio._find_installed_engine_dir = lambda requested: str(path) if requested == engine and path else ""

    # The Manager's packaged-app mode chooses the system Python (or an engine
    # venv), matching the actual frozen Noah install rather than CI's test venv.
    had_frozen = hasattr(sys, "frozen")
    previous_frozen = getattr(sys, "frozen", None)
    sys.frozen = True
    before_proc = studio._STUDIO_PROCS.get(engine)
    config_snapshot = None
    config_path = None
    ensure_called = False
    original_ensure = studio._ensure_moneyprinter_port
    unsafe_config = False
    if engine == "moneyprinter" and path and not studio._engine_api_ready(engine, engine_cfg):
        config_path = path / "config.toml"
        config_snapshot = _snapshot_file(config_path)
        if config_snapshot is None:
            unsafe_config = True
        else:
            def _tracked_ensure(engine_path, port):
                nonlocal ensure_called
                ensure_called = True
                return original_ensure(engine_path, port)
            studio._ensure_moneyprinter_port = _tracked_ensure
    try:
        if unsafe_config:
            result["message"] = "MoneyPrinterTurbo start skipped: config.toml could not be safely backed up; no file was changed."
        else:
            with _diagnostic_engine_python(path, studio):
                with _clean_engine_environment():
                    start_result = studio.studio_engine_control(
                        engine=engine, command="start", auto_unload_llm=False,
                    )
            proc = studio._STUDIO_PROCS.get(engine)
            result["started_by_diagnostic"] = before_proc is None and proc is not None
            result["message"] = _redact_text(start_result.get("message", start_result))
            result["api_ready"] = bool(start_result.get("ok") and start_result.get("api_ready", start_result.get("ok")))

            # Reconfirm through the same real HTTP health endpoint after start returned.
            current = studio.discover_studio_engines()[engine]
            result["api_ready"] = bool(current.get("api_ready", current.get("running", False)))

            if engine == "comfyui" and result["api_ready"]:
                listed, checkpoints = studio._comfy_list_checkpoints(engine_cfg)
                result["checkpoints"] = checkpoints if listed else []
    except Exception as exc:
        result["message"] = f"Diagnostic exception: {type(exc).__name__}: {_redact_text(exc)}"
    finally:
        studio._ensure_moneyprinter_port = original_ensure
        keep_owned_process = bool(keep_alive and result["started_by_diagnostic"] and result["api_ready"])
        result["kept_alive"] = keep_owned_process
        if result["started_by_diagnostic"] and not keep_owned_process:
            try:
                with _clean_engine_environment():
                    stop_result = studio.studio_engine_control(engine=engine, command="stop", auto_unload_llm=False)
                result["stop"] = _redact_text(stop_result.get("message", stop_result))
            except Exception as exc:
                result["stop"] = f"stop error: {type(exc).__name__}: {_redact_text(exc)}"
        if not keep_owned_process:
            try:
                studio._STUDIO_PROCS.pop(engine, None)
            except Exception:
                pass
        if ensure_called and config_path is not None and config_snapshot is not None:
            restored = _restore_file(config_path, config_snapshot)
            result["config_restore"] = "restored" if restored else "FAILED to restore original config.toml"
        log_path = Path(studio._engines_dir()) / f"{engine}.log"
        result["log"] = _tail(log_path)
        if had_frozen:
            sys.frozen = previous_frozen
        else:
            try:
                delattr(sys, "frozen")
            except AttributeError:
                pass
    return result


def _stop_diagnostic_engine(engine: str, outcome: dict, studio) -> None:
    """Stop only the child process this diagnostic itself created and kept alive."""
    if not outcome.get("kept_alive"):
        return
    try:
        with _clean_engine_environment():
            stop_result = studio.studio_engine_control(engine=engine, command="stop", auto_unload_llm=False)
        outcome["stop"] = _redact_text(stop_result.get("message", stop_result))
    except Exception as exc:
        outcome["stop"] = f"stop error: {type(exc).__name__}: {_redact_text(exc)}"
    finally:
        try:
            studio._STUDIO_PROCS.pop(engine, None)
        except Exception:
            pass
        outcome["log"] = _tail(Path(studio._engines_dir()) / f"{engine}.log")
        outcome["kept_alive"] = False


def _run_comfy_smoke(studio, settings: dict, artifacts: Path, engine_path: Path | None) -> tuple[bool | None, str, Path | None]:
    """Generate one 256px, one-step local image and remove its server-side test file."""
    cfg = dict(settings)
    comfy_url, note = _local_endpoint("comfyui", settings["comfy"])
    if not comfy_url:
        return None, note, None
    cfg["comfy"] = comfy_url
    listed, checkpoints = studio._comfy_list_checkpoints(cfg)
    if not listed:
        return None, "could not enumerate checkpoints; generation skipped", None
    if not checkpoints:
        return None, "no local checkpoint model is installed; generation skipped", None
    queue_ok, queue = studio._api(cfg, "GET", "/queue")
    if not queue_ok or not isinstance(queue, dict):
        return None, "ComfyUI queue state unavailable; generation skipped to avoid interfering with existing work", None
    if queue.get("queue_running") or queue.get("queue_pending"):
        return None, "ComfyUI already has queued/running work; generation skipped", None
    if not engine_path:
        return None, "ComfyUI install path is unknown; generation skipped to avoid leaving an unmanaged output file", None
    model, model_error = studio._resolve_comfy_checkpoint(cfg, kind="image")
    if model_error or not model:
        return None, _redact_text(model_error or "no usable checkpoint; generation skipped"), None

    history = Path(studio._history_dir())
    before = {p.resolve() for p in history.rglob("*") if p.is_file()} if history.exists() else set()
    history_path = Path(studio._history_path())
    old_prompt_ids: set[str] = set()
    try:
        for line in history_path.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            old_prompt_ids.add(str(item.get("prompt_id") or ""))
    except Exception:
        pass

    prefix = f"noah_diag_{os.getpid()}_{os.urandom(4).hex()}"
    workflow = studio._build_workflow(
        "Local software diagnostic: a simple blue circle on a white background, no text.",
        model,
        steps=1,
        width=256,
        height=256,
    )
    workflow["7"]["inputs"]["filename_prefix"] = prefix
    message = studio._run_workflow(cfg, workflow, "диагностика", wait_rounds=40, wait_sec=2)

    after = sorted(
        (p for p in history.rglob("*") if p.is_file() and p.resolve() not in before and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}),
        key=lambda p: p.stat().st_mtime,
    ) if history.exists() else []
    saved = None
    if after:
        saved = artifacts / f"comfyui-smoke{after[-1].suffix.lower()}"
        shutil.copy2(after[-1], saved)

    removed_server_output = False
    try:
        records = []
        for line in history_path.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            if str(item.get("prompt_id") or "") not in old_prompt_ids and item.get("kind") == "диагностика":
                records.append(item)
        if engine_path and records:
            record = records[-1]
            filename = Path(str(record.get("file") or "")).name
            subfolder = Path(str(record.get("subfolder") or ""))
            if filename.startswith(prefix) and filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                for output_root in (engine_path / "output", engine_path.parent / "output"):
                    root = output_root.resolve(strict=False)
                    target = (root / subfolder / filename).resolve(strict=False)
                    if target.is_relative_to(root) and target.is_file() and target.name.startswith(prefix):
                        target.unlink()
                        removed_server_output = True
                        break
    except Exception:
        pass

    lower = str(message).lower()
    ok = bool(saved) and "готово" in lower and not any(marker in lower for marker in ("не удалось", "отклонил", "не завершилась", "ошибка"))
    details = _redact_text(message)
    if saved:
        details += f"; artifact={saved.name}"
    if removed_server_output:
        details += "; temporary server-side image removed"
    elif saved:
        details += "; server-side output cleanup was not confirmed"
    return ok, details, saved


def main() -> int:
    artifacts = _artifact_dir()
    install_dependencies = (
        str(os.environ.get("STUDIO_INSTALL_ENGINE_DEPENDENCIES", "0")).strip().lower()
        not in {"0", "false", "no"}
    )
    scope = (
        "- Scope: existing installs only; no engine dependencies/models downloaded; no MoneyPrinter generation job submitted."
        if not install_dependencies else
        "- Scope: explicitly requested MoneyPrinterTurbo requirements install (engine .venv preferred); no models downloaded or generation jobs submitted."
    )
    report: list[str] = [
        "# Studio engine runtime diagnosis",
        "",
        f"- Time (UTC): {_dt.datetime.now(_dt.timezone.utc).isoformat(timespec='seconds')}",
        f"- Runner: {os.environ.get('RUNNER_OS') or platform.system()} / {platform.machine()}",
        f"- GPU: {_gpu_summary()}",
        scope,
    ]
    settings, config_source = _load_studio_settings()
    report.extend([f"- Studio settings source: {_redact_text(config_source)} (only loopback endpoints are contacted)", ""])

    try:
        from noah.actions import studio
    except Exception as exc:
        report.append(f"## Import failure\n\n`{type(exc).__name__}: {_redact_text(exc)}`")
        output = "\n".join(report) + "\n"
        (artifacts / "studio_engine_diagnostic.md").write_text(output, encoding="utf-8")
        print(output)
        return 1

    engine_paths = {engine: _find_engine(engine) for engine in ("comfyui", "moneyprinter")}
    dependency_install = None
    if install_dependencies:
        dependency_install = _install_moneyprinter_dependencies(
            engine_paths["moneyprinter"], settings, studio,
        )
        install_status = (
            "SKIPPED" if dependency_install.get("skipped")
            else ("PASS" if dependency_install.get("ok") else "FAIL")
        )
        report.extend([
            "## Optional MoneyPrinterTurbo dependency install",
            "",
            f"- Result: **{install_status}** — {_redact_text(dependency_install.get('message', 'no install result'))}",
            f"- config.toml: {_redact_text(dependency_install.get('config_restore', 'not modified'))}",
            "",
        ])
    run_generation = (
        str(os.environ.get("STUDIO_RUN_SMOKE_GENERATION", "1")).strip().lower()
        not in {"0", "false", "no"}
    )
    report.append("## Startup and API health")
    outcomes: dict[str, dict] = {}
    for engine in ("comfyui", "moneyprinter"):
        # Keep only a diagnostic-started ComfyUI alive long enough to exercise
        # one local image workflow. MoneyPrinter is always stopped after health.
        outcome = _engine_run(
            engine, engine_paths[engine], settings, studio,
            keep_alive=(engine == "comfyui" and run_generation),
        )
        outcomes[engine] = outcome

        if engine == "comfyui":
            if run_generation and outcome["api_ready"]:
                try:
                    smoke_ok, smoke_note, smoke_path = _run_comfy_smoke(
                        studio, settings, artifacts, engine_paths["comfyui"],
                    )
                except Exception as exc:
                    smoke_ok, smoke_note, smoke_path = False, f"{type(exc).__name__}: {_redact_text(exc)}", None
                outcome["generation"] = "PASS" if smoke_ok is True else ("FAIL" if smoke_ok is False else "SKIPPED")
            elif run_generation:
                smoke_ok, smoke_note, smoke_path = None, "ComfyUI API is not ready", None
                outcome["generation"] = "SKIPPED"
            else:
                smoke_ok, smoke_note, smoke_path = None, "disabled by workflow input", None
                outcome["generation"] = "SKIPPED"
            _stop_diagnostic_engine(engine, outcome, studio)

        report.extend([
            f"### {outcome['label']}",
            f"- Install path: `{outcome['path']}`",
            f"- Endpoint: `{outcome['endpoint']}`",
            f"- API health: **{'READY' if outcome['api_ready'] else 'NOT READY'}**",
            f"- Start result: {_redact_text(outcome['message']) or 'no start result'}",
        ])
        if outcome.get("started_by_diagnostic"):
            report.append(f"- Cleanup: {_redact_text(outcome.get('stop', 'diagnostic process stopped'))}")
        if engine == "moneyprinter":
            report.append(f"- config.toml: {_redact_text(outcome.get('config_restore', 'not modified'))}")
        if engine == "comfyui":
            checkpoints = outcome.get("checkpoints") or []
            report.append(f"- ComfyUI checkpoints: {len(checkpoints)}" + (" (model names omitted)" if checkpoints else " (none)"))
            if smoke_ok is True:
                smoke_status = "PASS"
            elif smoke_ok is False:
                smoke_status = "FAIL"
            else:
                smoke_status = "SKIPPED"
            report.append(f"- Image-generation smoke test: **{smoke_status}** — {_redact_text(smoke_note)}")
            if smoke_path:
                report.append(f"- Generated image artifact: `{smoke_path.name}`")
        if outcome.get("log"):
            report.append("- Startup log tail (secrets and user-profile paths redacted):\n```text\n" + outcome["log"][-5000:] + "\n```")
        else:
            report.append("- Startup log tail: empty or unavailable")
        report.append("")

    report.extend([
        "",
        "## MoneyPrinterTurbo generation",
        "",
        "**Not submitted.** Its video-generation route may invoke configured external LLM, TTS, or media providers and create billable jobs. Startup and the read-only `/api/v1/config` health check are the safe boundary used here.",
        "",
    ])

    healthy = [value["api_ready"] for value in outcomes.values()]
    overall_ok = all(healthy) and all(value["endpoint"] != "configured endpoint is invalid; not contacted" for value in outcomes.values())
    if any(value["endpoint"].startswith("configured endpoint is not") for value in outcomes.values()):
        overall_ok = False
    if outcomes["comfyui"].get("generation") == "FAIL":
        overall_ok = False
    if outcomes["moneyprinter"].get("config_restore", "").startswith("FAILED"):
        overall_ok = False
    if dependency_install is not None and not dependency_install.get("ok"):
        overall_ok = False
    report.append(f"## Overall\n\n**{'PASS' if overall_ok else 'FAIL / INCOMPLETE'}** — both configured loopback APIs must answer; ComfyUI generation is reported separately when a local checkpoint exists.")

    output = "\n".join(report) + "\n"
    (artifacts / "studio_engine_diagnostic.md").write_text(output, encoding="utf-8")
    print(output)
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
