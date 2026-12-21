"""Менеджер загрузок Ной (v0.9.13) — скачал ОДИН раз, помнил ВСЕГДА.

╔══════════════════════════════════════════════════════════════════╗
║  ЗАКОН ЗАГРУЗОК (действует с v0.9.14 навсегда, просьба хозяина)   ║
║  «мы будем много загружать данных извне» — поэтому ЛЮБАЯ загрузка ║
║  в Ной ОБЯЗАНА:                                                   ║
║   1) показать полоску в панели (панель: dl_strip под шапкой);     ║
║   2) написать начало и итог в ЧАТ (⬇/✔/✖) — история не теряется;  ║
║   3) НИКОГДА не выбрасывать прогресс — паттерн                    ║
║      «progress=lambda p, note: None» ЗАПРЕЩЁН и ловится тестом.   ║
║  Новый источник загрузок → прокинь progress/on_done в панель      ║
║  через panel._dl_emit(...) — как это сделано у студии/пайпера/    ║
║  Silero/Vosk. Молчаливых скачиваний больше не делать.             ║
╚══════════════════════════════════════════════════════════════════╝


Почему появился (отчёт хозяина): модель студии (~1,9 ГБ) скачивалась,
но после перезапуска (exe → bat) Ной начинал качать заново — состояние
загрузок жило только в памяти процесса. Теперь:

  • журнал downloads.json в общей папке данных: по каждому файлу —
    адрес, путь, статус (done/downloading/error), размер, время;
  • если файл уже скачан (журнал «done» + файл на месте нужного размера)
    — НЕ качаем второй раз, даже после перезапуска и смены exe↔bat;
  • незнакомый, но живой файл на месте усыновляется (старые версии тоже
    считаются: не заставляем перекачивать из-за отсутствия журнала);
  • докачка в файл .part, потом атомарное переименование — обрыв связи
    не оставляет «недокачанный мусор» под настоящим именем;
  • на каждый ключ — свой замок: два потока не качают один файл вдвоём;
  • безусловная загрузка (force=True) — по явной просьбе кнопки
    «Установить заново», когда хозяин хочет переп поставить с нуля.

progress(доля 0..1, сообщение) и on_done(ключ, ок, сообщение) — колбэки
для панели (прогресс у аватара/тостом) и для «что сейчас скачивается».
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
import http.client
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

_ORIG_URLOPEN = urlopen

from noah import journal
from noah.paths import downloads_state_file

log_lock = threading.Lock()
_key_locks: dict[str, threading.Lock] = {}
_key_locks_guard = threading.Lock()

UA = "Noah/0.20.0"

# ---------------------------------------------------------------- v0.26.1: шина
# Пункт 1 ЗАКОНА ЗАГРУЗОК («показать полоску в панели») держался на честном
# слове: каждый вызывающий сам прокидывал progress в panel._dl_emit. Пайпер и
# уши так не делали (слали только в journal) — полоска загрузок исчезла, хотя
# dl_strip в панели жив и здоров. Теперь шина внутри dlman: панель ставит sink
# ОДИН раз, и любая загрузка (включая будущие) показывает полоску и пишет
# начало/итог в чат без участия вызывающего.
_sink = None
_sink_lock = threading.Lock()


def set_sink(fn) -> None:
    """Панель регистрирует свой _dl_emit — единственная точка показа загрузок."""
    global _sink
    with _sink_lock:
        _sink = fn


def emit(kind: str, title: str = "", p=None, note: str = "") -> None:
    """Сообщить о загрузке в панель — из любого потока, никогда не бросает."""
    with _sink_lock:
        fn = _sink
    if fn is None:
        return
    try:
        fn(kind, title=title, p=p, note=note)
    except Exception:                                   # noqa: BLE001
        pass


def _lock_for(key: str) -> threading.Lock:
    with _key_locks_guard:
        if key not in _key_locks:
            _key_locks[key] = threading.Lock()
        return _key_locks[key]


def _load_state() -> dict:
    try:
        raw = downloads_state_file().read_text(encoding="utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(state: dict) -> None:
    try:
        f = downloads_state_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(f)
    except Exception:
        pass


def _record(key: str, **kw) -> None:
    with log_lock:
        state = _load_state()
        entry = state.get(key) or {}
        entry.update(kw)
        entry["updated"] = datetime.now().isoformat(timespec="seconds")
        state[key] = entry
        _save_state(state)


def entry(key: str) -> dict:
    """Что в журнале про этот файл (для панели и статуса)."""
    return _load_state().get(key) or {}


def _parse_content_range_total(header_val: str | None) -> int:
    """Извлечь общий размер файла из Content-Range: bytes 0-99/1000 или */1000."""
    m = re.search(r"/(\d+)\s*$", str(header_val or "").strip())
    return int(m.group(1)) if m else 0


def _candidate_download_urls(url: str, fallback_urls: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """Собрать список URL-кандидатов (основной, явные fallback_urls, авто-зеркало HF)."""
    raw: list[str] = [str(url or "").strip()]
    if fallback_urls:
        raw.extend(str(u or "").strip() for u in fallback_urls)
    if str(url or "").startswith("https://huggingface.co/"):
        raw.append(str(url).replace("https://huggingface.co/", "https://hf-mirror.com/", 1))
    out: list[str] = []
    for u in raw:
        if u and u not in out:
            out.append(u)
    return out


def normalize_sha256(value: str) -> str:
    """Validate an optional user-supplied SHA-256 before any I/O."""
    if not isinstance(value, str):
        raise ValueError("SHA-256 должен быть строкой")
    digest = value.strip().lower()
    if digest and not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("SHA-256 должен содержать 64 шестнадцатеричных символа")
    return digest


def _verify_download_hash(path: Path, expected: str) -> None:
    if not expected:
        return
    from hashlib import sha256
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise RuntimeError("Контрольная сумма SHA-256 не совпала с ожидаемой")


def download(key: str, url: str, dst: Path, *, min_size: int = 1,
             progress=None, on_done=None, force: bool = False,
             note_done: str = "уже скачано", max_retries: int = 6,
             fallback_urls: list[str] | tuple[str, ...] | None = None,
             scan_required: bool = False, public_read: bool = False, expected_sha256: str = "") -> Path:
    """Скачать url в dst (атомарно, с HTTP Range-докачкой, повторами и зеркалами); вернуть путь.

    Гарантии:
      • уже скачано (журнал done + файл живой) → мгновенный возврат;
      • файл есть, журнала нет → усыновляем (не перекачиваем);
      • при обрыве сохраняем .part и докачиваем с Range: bytes=<offset>-;
      • при 404/сбое источника автоматически пробует fallback_urls (зеркала);
      • любая неисправимая ошибка → журнал error + RuntimeError по-русски.
    """
    from noah.web_read_safety import open_read, require_local_scan

    expected_sha256 = normalize_sha256(expected_sha256)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with _lock_for(key):
        if not force:
            rec = entry(key)
            if rec.get("status") == "done" and dst.exists() \
                    and dst.stat().st_size >= min_size:
                _verify_download_hash(dst, expected_sha256)
                if scan_required:
                    require_local_scan(dst)
                if progress:
                    progress(1.0, f"{dst.name}: {note_done}")
                if on_done:
                    on_done(key, True, note_done)
                return dst
            if rec.get("status") != "done" and dst.exists() \
                    and dst.stat().st_size >= min_size:
                _verify_download_hash(dst, expected_sha256)
                if scan_required:
                    require_local_scan(dst)
                # файл живой, а журнала нет (старая версия Ной скачала) —
                # усыновляем: считаем скачанным, журнализируем
                _record(key, url=url, dst=str(dst), status="done",
                        size=dst.stat().st_size, note="усыновлён старый файл")
                if progress:
                    progress(1.0, f"{dst.name}: {note_done}")
                if on_done:
                    on_done(key, True, note_done)
                return dst
        _record(key, url=url, dst=str(dst), status="downloading", size=0)
        # v0.9.17: каждое скачивание — в чёрный ящик (что качали, чем кончилось)
        journal.log("загрузки", f"качаю {dst.name}", f"ключ {key}")
        # v0.26.1: полоска в панели + начало загрузки в чате (ЗАКОН, пункты 1-2)
        title = f"Загрузка: {dst.name}"
        emit("start", title=title, p=0.0, note=f"качаю {dst.name}…")
        part = dst.with_name(dst.name + ".part")
        if force:
            try:
                part.unlink(missing_ok=True)
            except Exception:
                pass
        attempts = max(1, int(max_retries or 1))
        wipe_part_on_fail = public_read and scan_required
        urls_to_try = [url] if public_read else _candidate_download_urls(url, fallback_urls)
        active_url = url
        max_bytes = 256 * (1 << 20) if public_read else None
        try:
            done = 0
            total = 0
            last_err: Exception | None = None
            for idx_u, cand_url in enumerate(urls_to_try):
                active_url = cand_url
                if idx_u > 0:
                    journal.log("загрузки", f"пробую зеркало {dst.name}", cand_url[:100])
                    try:
                        part.unlink(missing_ok=True)
                    except Exception:
                        pass
                if urlopen is _ORIG_URLOPEN and not public_read:
                    try:
                        from noah.supervisor import guard_outbound_url
                        wl_ok, wl_msg = guard_outbound_url(cand_url, service=dst.name)
                        if not wl_ok:
                            last_err = RuntimeError(wl_msg)
                            if idx_u + 1 < len(urls_to_try):
                                continue
                            wipe_part_on_fail = True
                            raise last_err
                    except ImportError:
                        pass
                cand_err: Exception | None = None
                for attempt in range(attempts):
                    existing = part.stat().st_size if part.is_file() else 0
                    headers = {"User-Agent": UA}
                    if existing > 0:
                        headers["Range"] = f"bytes={existing}-"
                    try:
                        req = Request(cand_url, headers=headers)
                        response = (open_read(req, timeout=120, public=public_read)
                                    if urlopen is _ORIG_URLOPEN else urlopen(req, timeout=120))
                        with response as resp:
                            status_code = int(getattr(resp, "status", 200) or 200)
                            cr_total = _parse_content_range_total(
                                resp.headers.get("Content-Range") if getattr(resp, "headers", None) else ""
                            )
                            cl_val = int((resp.headers.get("Content-Length") if getattr(resp, "headers", None) else 0) or 0)
                            if status_code == 206 and existing > 0:
                                mode = "ab"
                                done = existing
                                total = cr_total or (existing + cl_val if cl_val else 0)
                            else:
                                mode = "wb"
                                done = 0
                                total = cl_val or cr_total
                            if max_bytes is not None and (total > max_bytes or done > max_bytes):
                                wipe_part_on_fail = True
                                raise RuntimeError("Файл превышает лимит публичной загрузки 256 МиБ.")
                            stamp = time.time()
                            with open(part, mode) as f:
                                while True:
                                    chunk = resp.read(1 << 20)
                                    if not chunk:
                                        break
                                    if max_bytes is not None and done + len(chunk) > max_bytes:
                                        wipe_part_on_fail = True
                                        raise RuntimeError("Файл превышает лимит публичной загрузки 256 МиБ.")
                                    f.write(chunk)
                                    done += len(chunk)
                                    now = time.time()
                                    if now - stamp >= 0.4:
                                        stamp = now
                                        if total:
                                            note = (f"{dst.name}: {done >> 20}/"
                                                    f"{total >> 20} МБ")
                                            if progress:
                                                progress(min(0.999, done / total), note)
                                            emit("progress", title=title, p=min(0.999, done / total),
                                                 note=note)
                                        else:
                                            emit("progress", title=title, p=-1,
                                                 note=f"{dst.name}: {done >> 20} МБ")
                        if total and done < total:
                            cand_err = RuntimeError(f"скачано {done} из {total} байт — обрыв")
                            if attempt + 1 < attempts:
                                time.sleep(min(8.0, 1.5 * (attempt + 1)))
                                continue
                            break
                        if done < min_size:
                            wipe_part_on_fail = True
                            cand_err = RuntimeError(f"файл подозрительно мал ({done} байт)")
                            break
                        cand_err = None
                        break
                    except HTTPError as he:
                        if he.code == 416 and existing > 0:
                            cr_tot = _parse_content_range_total(he.headers.get("Content-Range") if he.headers else "")
                            if cr_tot and existing >= cr_tot and existing >= min_size:
                                done = existing
                                total = cr_tot
                                cand_err = None
                                break
                            try:
                                part.unlink(missing_ok=True)
                            except Exception:
                                pass
                            if attempt + 1 < attempts:
                                continue
                        if he.code in (400, 401, 403, 404, 410):
                            wipe_part_on_fail = True
                            cand_err = he
                            break
                        cand_err = he
                        if attempt + 1 < attempts:
                            time.sleep(min(8.0, 1.5 * (attempt + 1)))
                            continue
                        break
                    except (URLError, OSError, TimeoutError, EOFError, http.client.HTTPException) as ne:
                        cand_err = ne
                        if attempt + 1 < attempts:
                            time.sleep(min(8.0, 1.5 * (attempt + 1)))
                            continue
                        break
                last_err = cand_err
                if last_err is None:
                    break
            if last_err is not None:
                raise last_err
            if expected_sha256:
                wipe_part_on_fail = True
                _verify_download_hash(part, expected_sha256)
            if scan_required:
                wipe_part_on_fail = True
                require_local_scan(part)
            part.replace(dst)
        except Exception as e:
            if wipe_part_on_fail:
                try:
                    part.unlink(missing_ok=True)
                except Exception:
                    pass
            _record(key, url=active_url, dst=str(dst), status="error",
                    note=f"{type(e).__name__}: {e}")
            # v0.9.17: причина ошибки загрузки — в чёрный ящик (для хозяина)
            journal.error("загрузки", f"не скачалось {dst.name}", exc=e)
            emit("error", title=title,
                 note=f"{dst.name}: {type(e).__name__}: {str(e)[:90]}")
            if on_done:
                on_done(key, False, f"{type(e).__name__}: {e}")
            raise RuntimeError(f"не удалось скачать {dst.name}: {e}") from e
        _record(key, url=url, dst=str(dst), status="done", size=dst.stat().st_size)
        # v0.9.17: успешная загрузка — тоже в журнал (что уже на диске)
        journal.log("загрузки", f"скачано {dst.name}",
                    f"{dst.stat().st_size // (1 << 20)} МБ")
        emit("done", title=title, note=f"{dst.name}: готово")
        if progress:
            progress(1.0, f"{dst.name}: готово")
        if on_done:
            on_done(key, True, "готово")
        return dst


def in_progress() -> dict:
    """Активные загрузки (status=downloading) из журнала."""
    return {k: v for k, v in _load_state().items()
            if v.get("status") == "downloading"}


def status_text() -> str:
    """Честный отчёт «что сейчас скачивается» — для чата Ной."""
    state = _load_state()
    if not state:
        return ("Сейчас ничего не скачивается, и журнал загрузок пуст. "
                "Большие файлы (модели голоса, студия) я качаю только по "
                "вашей команде — и каждый только один раз.")
    active = {k: v for k, v in state.items() if v.get("status") == "downloading"}
    done = [k for k, v in state.items() if v.get("status") == "done"]
    errors = {k: v for k, v in state.items() if v.get("status") == "error"}
    lines: list[str] = []
    if active:
        rows = []
        for k, v in list(active.items())[:5]:
            size = int(v.get("size") or 0)
            rows.append(f"• {k} → {v.get('dst', '?')} ({size // (1 << 20)} МБ)")
        lines.append("Скачивается сейчас:\n" + "\n".join(rows))
    else:
        lines.append("Прямо сейчас ничего не качается.")
    if done:
        lines.append(f"Уже скачано и не будет качаться заново: {len(done)} шт. "
                     f"({', '.join(done[:6])}{'…' if len(done) > 6 else ''}).")
    if errors:
        rows = []
        for k, v in list(errors.items())[:3]:
            rows.append(f"• {k}: {v.get('note', 'ошибка')}")
        lines.append("Последние неудачи (нажмите кнопку установки ещё раз — "
                     "докачаем):\n" + "\n".join(rows))
    return "\n".join(lines)


def reset_key(key: str) -> None:
    """Забыть про файл (для «Установить заново»)."""
    with log_lock:
        state = _load_state()
        state.pop(key, None)
        _save_state(state)
