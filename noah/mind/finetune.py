"""Подготовка локального дообучения QLoRA / Unsloth и квантования.

Формирует воспроизводимый SFT/QLoRA-пакет и подбирает профиль квантования:
  • генерация SFT/QLoRA-пакета (``dataset.jsonl`` + ``train_unsloth.py`` + ``manifest.json``);
  • автоматический подбор квантования (4-bit NF4 / экспорт GGUF ``Q4_K_M``)
    под доступный бюджет VRAM (например, 5–6 ГБ);
  • жёсткая DLP-очистка — ни один секрет, токен, пароль, номер карты/паспорта
    или приватный ключ из истории диалогов не попадает в обучающий датасет.

Модуль не запускает тренировку GPU в фоне самостоятельно: он только
безопасно собирает и очищает обучающий пакет для запуска пользователем.
"""
from __future__ import annotations

import importlib.util
import json
import platform
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from noah.gateway import redact_sensitive_text
from noah.supervisor import inspect_outgoing_text


def recommend_qlora_plan(vram_gb: float = 5.5, *, unlimited: bool = False) -> dict:
    """Подобрать профиль квантования и QLoRA под бюджет видеопамяти (или без искусственных лимитов)."""
    vram = max(2.0, float(vram_gb or 5.5))
    if vram <= 4.5 and not unlimited:
        return {
            "vram_budget_gb": round(vram, 2),
            "base_model": "unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit",
            "quantization": "4bit-nf4",
            "export_gguf": "q4_k_m",
            "lora_r": 8,
            "lora_alpha": 16,
            "max_seq_len": 1024,
            "batch_size": 1,
            "grad_accum": 8,
            "max_steps": 60,
            "epochs": 1,
            "unlimited": False,
            "est_peak_vram_gb": 3.8,
            "notes": "Экономный режим (<= 4.5 ГБ VRAM): модель 1.5B, seq 1024.",
        }
    if vram <= 6.8 and not unlimited:
        return {
            "vram_budget_gb": round(vram, 2),
            "base_model": "unsloth/Qwen2.5-3B-Instruct-bnb-4bit",
            "quantization": "4bit-nf4",
            "export_gguf": "q4_k_m",
            "lora_r": 16,
            "lora_alpha": 16,
            "max_seq_len": 2048,
            "batch_size": 1,
            "grad_accum": 8,
            "max_steps": 60,
            "epochs": 1,
            "unlimited": False,
            "est_peak_vram_gb": 5.1,
            "notes": "Целевой профиль Ноя (5–6 ГБ VRAM): 3B 4-bit QLoRA + экспорт Q4_K_M.",
        }
    return {
        "vram_budget_gb": round(vram, 2),
        "base_model": "unsloth/Qwen2.5-7B-Instruct-bnb-4bit",
        "quantization": "4bit-nf4",
        "export_gguf": "q4_k_m",
        "lora_r": 64 if unlimited else 32,
        "lora_alpha": 64 if unlimited else 32,
        "max_seq_len": 8192 if unlimited else 4096,
        "batch_size": 2,
        "grad_accum": 4,
        "max_steps": 0 if unlimited else 60,
        "epochs": 3 if unlimited else 1,
        "unlimited": bool(unlimited),
        "est_peak_vram_gb": round(min(vram - 0.8, 10.2), 2) if not unlimited else round(max(vram, 10.2), 2),
        "notes": (
            "Безлимитный режим QLoRA: полное обучение по эпохам (3 эпохи, r=64, seq=8192)."
            if unlimited else
            "Расширенный профиль (> 6.8 ГБ VRAM): 7B 4-bit QLoRA + экспорт Q4_K_M."
        ),
    }


def sanitize_training_pair(user_text: str, assistant_text: str) -> tuple[bool, str, str, str]:
    """Очистить и проверить обучающую пару (user, assistant) через DLP.

    Возвращает ``(accepted, reason, clean_user, clean_assistant)``.
    """
    u_raw = str(user_text or "").strip()
    a_raw = str(assistant_text or "").strip()
    if len(u_raw) < 4 or len(a_raw) < 8:
        return False, "too_short", "", ""

    for chunk in (u_raw, a_raw):
        dlp_ok, why = inspect_outgoing_text(chunk)
        if not dlp_ok:
            return False, f"dlp:{why}", "", ""
        try:
            from noah.helix.pii_shield import scan_text as _helix_scan
            if _helix_scan(chunk, source="<finetune>").has_secrets():
                return False, "secret_token", "", ""
        except Exception:
            pass

    u_clean = redact_sensitive_text(u_raw)
    a_clean = redact_sensitive_text(a_raw)
    if "[СКРЫТО]" in u_clean or "[СКРЫТО]" in a_clean:
        return False, "secret_token", "", ""
    try:
        from noah.helix.pii_shield import anonymize_text as _helix_anon
        u_clean, _, _ = _helix_anon(u_clean, reversible=False)
        a_clean, _, _ = _helix_anon(a_clean, reversible=False)
    except Exception:
        pass

    return True, "ok", u_clean, a_clean


def _collect_dialog_pairs(memory_db: Path, profile: str = "default", limit: int = 400) -> list[tuple[str, str]]:
    if not memory_db.exists():
        return []
    pairs: list[tuple[str, str]] = []
    try:
        conn = sqlite3.connect(str(memory_db), timeout=5)
        rows = conn.execute(
            "SELECT session, role, content FROM messages "
            "WHERE profile = ? AND role IN ('user', 'assistant') "
            "ORDER BY id ASC",
            (str(profile or "default"),),
        ).fetchall()
        conn.close()
    except Exception:
        return []

    pending_user: dict[str, str] = {}
    for sess, role, content in rows:
        s = str(sess or "")
        if role == "user":
            pending_user[s] = str(content or "")
        elif role == "assistant" and s in pending_user:
            u = pending_user.pop(s)
            pairs.append((u, str(content or "")))
            if len(pairs) >= int(limit):
                break
    return pairs


def _collect_skill_pairs(limit: int = 100) -> list[tuple[str, str]]:
    try:
        from noah.skills import SkillRegistry
        reg = SkillRegistry()
        items = reg.list_skills()[:limit]
    except Exception:
        return []
    pairs: list[tuple[str, str]] = []
    for sk in items:
        name = str(sk.get("name") or "").strip()
        desc = str(sk.get("description") or "").strip()
        if name and desc:
            pairs.append((
                f"Какой навык использовать для задачи: {desc}?",
                f"Подходит системный навык «{name}»: {desc}.",
            ))
    return pairs


def _collect_journal_and_notes_pairs(data_dir: Path, profile: str = "default",
                                     limit: int = 200) -> list[tuple[str, str]]:
    """Собрать обучающие пары из заметок разума (mind/knowledge) и журнала."""
    pairs: list[tuple[str, str]] = []
    # 1. Факты и уроки из KnowledgeStore (data/mind/memory.db и легаси-базы)
    for db_cand in (data_dir / "mind" / "memory.db", data_dir / "mind" / "knowledge.db", data_dir / "mind" / "mind.db"):
        if not db_cand.exists():
            continue
        try:
            conn = sqlite3.connect(str(db_cand), timeout=5)
            rows = conn.execute(
                "SELECT topic, kind, content FROM notes WHERE profile = ? ORDER BY id DESC LIMIT ?",
                (str(profile or "default"), int(limit) if limit > 0 else 500),
            ).fetchall()
            conn.close()
            for topic, kind, content in rows:
                t = str(topic or "общая тема").strip()
                c = str(content or "").strip()
                if len(c) >= 12:
                    pairs.append((
                        f"Что ты помнишь ({kind or 'факт'}) по теме «{t}»?",
                        c,
                    ))
        except Exception:
            pass
    # 2. Записи журнала (если есть data/journal.log или journal.jsonl)
    jlog_p = data_dir / "journal.log"
    if jlog_p.is_file():
        try:
            lines = jlog_p.read_text(encoding="utf-8", errors="ignore").splitlines()[-150:]
            summary_lines = [ln.strip() for ln in lines if ln.strip() and "ошибк" not in ln.lower()][:20]
            if summary_lines:
                pairs.append((
                    "Кратко опиши недавние события и действия в журнале Ноя.",
                    "\n".join(summary_lines[:8]),
                ))
        except Exception:
            pass
    return pairs[:limit] if limit > 0 else pairs


def _format_record(user_text: str, assistant_text: str, fmt: str) -> dict:
    if fmt == "chatml":
        return {
            "messages": [
                {"role": "system", "content": "Ты — Ной, локальный персональный помощник."},
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": assistant_text},
            ]
        }
    return {
        "conversations": [
            {"from": "human", "value": user_text},
            {"from": "gpt", "value": assistant_text},
        ]
    }


def _render_unsloth_script(plan: dict, dataset_filename: str = "dataset.jsonl") -> str:
    max_steps = int(plan.get("max_steps", 60) or 0)
    epochs = int(plan.get("epochs", 3) or 3)
    train_step_line = (
        f"            num_train_epochs={epochs},\n"
        if max_steps <= 0
        else f"            max_steps={max_steps},\n"
    )
    return (
        '"""Авто-сгенерированный скрипт локального дообучения QLoRA через Unsloth.\n\n'
        'Запускать вручную на ПК с GPU (Linux или Windows через WSL2):\n'
        '  pip install unsloth trl datasets transformers\n'
        '  python train_unsloth.py\n'
        '"""\n'
        "from pathlib import Path\n"
        "from datasets import load_dataset\n"
        "from trl import SFTTrainer\n"
        "from transformers import TrainingArguments\n"
        "from unsloth import FastLanguageModel\n\n"
        f"MODEL_NAME = {plan['base_model']!r}\n"
        f"MAX_SEQ_LEN = {int(plan['max_seq_len'])}\n"
        f"LORA_R = {int(plan['lora_r'])}\n"
        f"LORA_ALPHA = {int(plan['lora_alpha'])}\n"
        f"BATCH_SIZE = {int(plan['batch_size'])}\n"
        f"GRAD_ACCUM = {int(plan['grad_accum'])}\n"
        f"QUANT_GGUF = {plan['export_gguf']!r}\n"
        f"DATASET_PATH = str(Path(__file__).with_name({dataset_filename!r}))\n\n"
        "def main():\n"
        "    model, tokenizer = FastLanguageModel.from_pretrained(\n"
        "        model_name=MODEL_NAME,\n"
        "        max_seq_length=MAX_SEQ_LEN,\n"
        "        dtype=None,\n"
        "        load_in_4bit=True,\n"
        "    )\n"
        "    model = FastLanguageModel.get_peft_model(\n"
        "        model,\n"
        "        r=LORA_R,\n"
        '        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],\n'
        "        lora_alpha=LORA_ALPHA,\n"
        "        lora_dropout=0,\n"
        '        bias="none",\n'
        '        use_gradient_checkpointing="unsloth",\n'
        "    )\n"
        '    ds = load_dataset("json", data_files=DATASET_PATH, split="train")\n'
        "    def _fmt(batch):\n"
        "        texts = []\n"
        '        if "conversations" in batch:\n'
        '            for row in batch.get("conversations", []):\n'
        "                parts = [f\"<{m.get('from', 'user')}>\\n{m.get('value', '')}\" for m in row]\n"
        '                texts.append("\\n".join(parts))\n'
        '        elif "messages" in batch:\n'
        '            for row in batch.get("messages", []):\n'
        "                parts = [f\"<{m.get('role', 'user')}>\\n{m.get('content', '')}\" for m in row]\n"
        '                texts.append("\\n".join(parts))\n'
        '        return {"text": texts}\n'
        '    if "conversations" in ds.column_names or "messages" in ds.column_names:\n'
        "        ds = ds.map(_fmt, batched=True)\n"
        "    trainer = SFTTrainer(\n"
        "        model=model,\n"
        "        tokenizer=tokenizer,\n"
        "        train_dataset=ds,\n"
        '        dataset_text_field="text",\n'
        "        max_seq_length=MAX_SEQ_LEN,\n"
        "        args=TrainingArguments(\n"
        "            per_device_train_batch_size=BATCH_SIZE,\n"
        "            gradient_accumulation_steps=GRAD_ACCUM,\n"
        "            warmup_steps=5,\n"
        + train_step_line +
        "            learning_rate=2e-4,\n"
        '            output_dir="outputs",\n'
        "            logging_steps=5,\n"
        "        ),\n"
        "    )\n"
        "    trainer.train()\n"
        '    model.save_pretrained_gguf("gguf_out", tokenizer, quantization_method=QUANT_GGUF)\n\n'
        'if __name__ == "__main__":\n'
        "    main()\n"
    )


def export_sft_dataset(
    data_dir: str | Path | None = None,
    *,
    out_dir: str | Path | None = None,
    profile: str = "default",
    vram_gb: float = 5.5,
    limit: int = 500,
    include_skills: bool = True,
    include_journal: bool = True,
    unlimited: bool = False,
    fmt: str = "sharegpt",
) -> dict:
    """Собрать и санитизировать SFT-датасет для Unsloth/QLoRA + план квантования."""
    if data_dir is not None:
        base_data = Path(data_dir)
    else:
        from noah.paths import app_data_dir
        base_data = Path(app_data_dir())

    target_dir = Path(out_dir) if out_dir is not None else (base_data / "mind" / "finetune")
    target_dir.mkdir(parents=True, exist_ok=True)

    fmt_clean = "chatml" if str(fmt or "").strip().lower() == "chatml" else "sharegpt"
    plan = recommend_qlora_plan(vram_gb, unlimited=bool(unlimited))
    eff_limit = 50000 if unlimited else max(1, int(limit or 500))

    raw_pairs = _collect_dialog_pairs(base_data / "memory.db", profile=profile, limit=eff_limit)
    if include_skills:
        raw_pairs.extend(_collect_skill_pairs(limit=max(20, eff_limit // 5)))
    if include_journal:
        raw_pairs.extend(_collect_journal_and_notes_pairs(base_data, profile=profile, limit=max(20, eff_limit // 4)))

    accepted_records: list[dict] = []
    seen: set[tuple[str, str]] = set()
    dropped_dlp = 0
    dropped_short = 0
    dropped_dup = 0

    for u_raw, a_raw in raw_pairs:
        ok, reason, cu, ca = sanitize_training_pair(u_raw, a_raw)
        if not ok:
            if reason == "too_short":
                dropped_short += 1
            else:
                dropped_dlp += 1
            continue
        key = (cu, ca)
        if key in seen:
            dropped_dup += 1
            continue
        seen.add(key)
        accepted_records.append(_format_record(cu, ca, fmt_clean))
        if len(accepted_records) >= eff_limit:
            break

    dataset_path = target_dir / "dataset.jsonl"
    with dataset_path.open("w", encoding="utf-8") as fh:
        for rec in accepted_records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    script_path = target_dir / "train_unsloth.py"
    script_path.write_text(_render_unsloth_script(plan, dataset_path.name), encoding="utf-8")

    manifest = {
        "format": fmt_clean,
        "profile": str(profile or "default"),
        "unlimited": bool(unlimited),
        "candidates": len(raw_pairs),
        "accepted": len(accepted_records),
        "dropped_dlp": dropped_dlp,
        "dropped_short": dropped_short,
        "dropped_dup": dropped_dup,
        "plan": plan,
        "dataset_path": str(dataset_path),
        "script_path": str(script_path),
    }
    manifest_path = target_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


_FINETUNE_PROC: subprocess.Popen | None = None
_FINETUNE_LOG_PATH: Path | None = None


def check_finetune_environment() -> dict:
    """Проверить готовность GPU, CUDA, WSL2 (на Windows) и пакетов Unsloth/QLoRA."""
    os_name = platform.system()
    pkgs = {}
    for mod in ("torch", "unsloth", "trl", "transformers", "peft", "bitsandbytes", "datasets"):
        pkgs[mod] = importlib.util.find_spec(mod) is not None

    cuda_ok = False
    if pkgs.get("torch"):
        try:
            import torch  # type: ignore
            cuda_ok = bool(torch.cuda.is_available())
        except Exception:
            cuda_ok = False

    gpu_name = ""
    vram_total = 0.0
    try:
        from noah.hwprobe import nvidia_load
        nv = nvidia_load() or {}
        if nv:
            gpu_name = str(nv.get("name") or "NVIDIA GPU")
            vram_total = round(float(nv.get("vram_total_mb") or 0.0) / 1024.0, 2)
    except Exception:
        pass
    if not gpu_name and shutil.which("nvidia-smi"):
        try:
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=3, shell=False,
            )
            if r.returncode == 0 and r.stdout.strip():
                parts = [p.strip() for p in r.stdout.strip().splitlines()[0].split(",")]
                gpu_name = parts[0]
                if len(parts) > 1:
                    vram_total = round(float(parts[1]) / 1024.0, 2)
        except Exception:
            pass

    wsl_status = "не требуется (Linux/POSIX)"
    wsl_ready = os_name != "Windows"
    if os_name == "Windows":
        wsl_exe = shutil.which("wsl")
        if not wsl_exe:
            wsl_status = "WSL2 не найден (нужен `wsl --install -d Ubuntu` для Unsloth на Windows)"
            wsl_ready = False
        else:
            try:
                rw = subprocess.run([wsl_exe, "-l", "-q"], capture_output=True, timeout=3, shell=False)
                out_w = (rw.stdout or b"").decode("utf-16-le", errors="ignore").replace("\x00", "").strip()
                if not out_w:
                    out_w = (rw.stdout or b"").decode("utf-8", errors="ignore").strip()
                if rw.returncode == 0 and out_w:
                    distros = [ln.strip() for ln in out_w.splitlines() if ln.strip()]
                    wsl_status = f"доступен ({', '.join(distros[:3])})"
                    wsl_ready = True
                else:
                    wsl_status = "WSL установлен, но дистрибутив Ubuntu не найден"
                    wsl_ready = False
            except Exception as exc:
                wsl_status = f"ошибка проверки WSL2: {exc}"
                wsl_ready = False

    has_unsloth = bool(pkgs.get("unsloth") and pkgs.get("trl") and pkgs.get("transformers"))
    if has_unsloth and (cuda_ok or vram_total > 0):
        ready_mode = "ready_local"
        summary = "Окружение полностью готово к локальному запуску Unsloth/QLoRA."
    elif os_name == "Windows" and vram_total > 0 and not has_unsloth:
        ready_mode = "wsl2_recommended" if wsl_ready else "setup_needed"
        summary = (
            "На Windows Unsloth лучше всего запускать внутри WSL2 (Ubuntu) с CUDA."
            if wsl_ready else
            "Обнаружена GPU NVIDIA, установите WSL2 Ubuntu + CUDA/Unsloth или запустите скрипт в Linux-окружении."
        )
    elif vram_total > 0 or cuda_ok:
        ready_mode = "install_packages"
        summary = "GPU обнаружена, установите пакеты `pip install unsloth trl datasets transformers`."
    else:
        ready_mode = "cpu_or_no_gpu"
        summary = "NVIDIA GPU/CUDA не обнаружена — подготовка датасета работает, обучение рекомендуется на ПК с GPU."

    return {
        "os": os_name,
        "gpu_name": gpu_name,
        "vram_total_gb": vram_total,
        "cuda_available": cuda_ok,
        "wsl2_status": wsl_status,
        "wsl2_ready": wsl_ready,
        "packages": pkgs,
        "ready_mode": ready_mode,
        "summary": summary,
        "install_hint": "pip install unsloth trl datasets transformers peft bitsandbytes",
    }


def _to_wsl_path(win_path: Path) -> str:
    s = str(win_path).replace("\\", "/")
    if len(s) >= 2 and s[1] == ":":
        drive = s[0].lower()
        return f"/mnt/{drive}{s[2:]}"
    return s


def launch_finetune(
    script_path: str | Path = "",
    *,
    use_wsl: bool = False,
    dry_run: bool = False,
) -> dict:
    """Запустить подготовленный скрипт дообучения Unsloth/QLoRA."""
    global _FINETUNE_PROC, _FINETUNE_LOG_PATH
    from noah.paths import app_data_dir
    base_dir = Path(app_data_dir()) / "mind" / "finetune"
    sp = Path(script_path) if str(script_path or "").strip() else (base_dir / "train_unsloth.py")
    if not sp.is_file():
        return {"ok": False, "message": f"Скрипт дообучения не найден: {sp}. Сначала соберите датасет."}

    if use_wsl and platform.system() == "Windows":
        wsl_exe = shutil.which("wsl")
        if not wsl_exe:
            return {"ok": False, "message": "WSL2 не найден для запуска в Windows."}
        cmd = [wsl_exe, "python3", _to_wsl_path(sp)]
    else:
        cmd = [sys.executable, str(sp)]

    if dry_run:
        return {"ok": True, "dry_run": True, "command": cmd,
                "message": f"Команда дообучения готова: {' '.join(cmd)}"}

    if _FINETUNE_PROC is not None and _FINETUNE_PROC.poll() is None:
        return {"ok": False, "message": f"Дообучение уже запущено (PID {_FINETUNE_PROC.pid})."}

    log_path = sp.parent / "train.log"
    _FINETUNE_LOG_PATH = log_path
    try:
        fh = log_path.open("w", encoding="utf-8")
        _FINETUNE_PROC = subprocess.Popen(
            cmd, cwd=str(sp.parent), stdout=fh, stderr=subprocess.STDOUT, shell=False,
        )
        return {
            "ok": True,
            "pid": _FINETUNE_PROC.pid,
            "command": cmd,
            "log_path": str(log_path),
            "message": f"Обучение Unsloth/QLoRA запущено (PID {_FINETUNE_PROC.pid}). Лог: {log_path}",
        }
    except Exception as exc:
        return {"ok": False, "message": f"Не удалось запустить обучение: {exc}"}


def finetune_status() -> dict:
    """Статус фонового процесса дообучения и хвост лога."""
    running = _FINETUNE_PROC is not None and _FINETUNE_PROC.poll() is None
    rc = None if (_FINETUNE_PROC is None or running) else _FINETUNE_PROC.returncode
    log_tail = ""
    if _FINETUNE_LOG_PATH is not None and _FINETUNE_LOG_PATH.is_file():
        try:
            log_tail = "\n".join(_FINETUNE_LOG_PATH.read_text(encoding="utf-8", errors="ignore").splitlines()[-40:])
        except Exception:
            pass
    return {
        "running": running,
        "pid": _FINETUNE_PROC.pid if _FINETUNE_PROC is not None else None,
        "returncode": rc,
        "log_path": str(_FINETUNE_LOG_PATH) if _FINETUNE_LOG_PATH else "",
        "log_tail": log_tail,
        "ts": time.time(),
    }
