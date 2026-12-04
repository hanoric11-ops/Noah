"""Подготовка локального дообучения QLoRA / Unsloth и квантования (Этап 5).

Соединяет идеи из дорожной карты (`ИНТЕГРАЦИЯ_И_РАЗВИТИЕ.md`, Этап 5):
  • ``unslothai/unsloth`` — генерация воспроизводимого SFT/QLoRA пакета
    (``dataset.jsonl`` + ``train_unsloth.py`` + ``manifest.json``);
  • ``NVIDIA/Model-Optimizer`` — автоматический подбор квантования
    (4-bit NF4 / экспорт GGUF ``Q4_K_M``) под реальный бюджет VRAM Ноя (5–6 ГБ);
  • жёсткая DLP-очистка — ни один секрет, токен, пароль, номер карты/паспорта
    или приватный ключ из истории диалогов не попадает в обучающий датасет.

Модуль НЕ запускает тренировку GPU в фоне самостоятельно: он только
безопасно собирает и очищает обучающий пакет для запуска владельцем.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from noah.gateway import redact_sensitive_text
from noah.supervisor import inspect_outgoing_text


def recommend_qlora_plan(vram_gb: float = 5.5) -> dict:
    """Подобрать профиль квантования и QLoRA под бюджет видеопамяти."""
    vram = max(2.0, float(vram_gb or 5.5))
    if vram <= 4.5:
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
            "est_peak_vram_gb": 3.8,
            "notes": "Экономный режим (<= 4.5 ГБ VRAM): модель 1.5B, seq 1024.",
        }
    if vram <= 6.8:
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
            "est_peak_vram_gb": 5.1,
            "notes": "Целевой профиль Ноя (5–6 ГБ VRAM): 3B 4-bit QLoRA + экспорт Q4_K_M.",
        }
    return {
        "vram_budget_gb": round(vram, 2),
        "base_model": "unsloth/Qwen2.5-7B-Instruct-bnb-4bit",
        "quantization": "4bit-nf4",
        "export_gguf": "q4_k_m",
        "lora_r": 32,
        "lora_alpha": 32,
        "max_seq_len": 4096,
        "batch_size": 2,
        "grad_accum": 4,
        "est_peak_vram_gb": round(min(vram - 0.8, 10.2), 2),
        "notes": "Расширенный профиль (> 6.8 ГБ VRAM): 7B 4-bit QLoRA + экспорт Q4_K_M.",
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

    u_clean = redact_sensitive_text(u_raw)
    a_clean = redact_sensitive_text(a_raw)
    if "[СКРЫТО]" in u_clean or "[СКРЫТО]" in a_clean:
        return False, "secret_token", "", ""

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
    return (
        '"""Авто-сгенерированный скрипт локального дообучения QLoRA через Unsloth.\n\n'
        'Запускать вручную на ПК с GPU:\n'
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
        '        for row in batch.get("conversations", []):\n'
        "            parts = [f\"<{m.get('from', 'user')}>\\n{m.get('value', '')}\" for m in row]\n"
        '            texts.append("\\n".join(parts))\n'
        '        return {"text": texts}\n'
        '    if "conversations" in ds.column_names:\n'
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
        "            max_steps=60,\n"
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
    plan = recommend_qlora_plan(vram_gb)

    raw_pairs = _collect_dialog_pairs(base_data / "memory.db", profile=profile, limit=limit)
    if include_skills:
        raw_pairs.extend(_collect_skill_pairs(limit=max(20, limit // 5)))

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
        if len(accepted_records) >= int(limit):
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
