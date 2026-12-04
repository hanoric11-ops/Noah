"""Тесты подготовки локального дообучения QLoRA / Unsloth и квантования (Этап 5)."""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.actions import REGISTRY, execute  # noqa: E402
from noah.memory import Memory  # noqa: E402
from noah.mind.finetune import (  # noqa: E402
    export_sft_dataset,
    recommend_qlora_plan,
    sanitize_training_pair,
)
from noah.paths import set_data_dir_override  # noqa: E402


def test_qlora_plan_fits_vram_budgets():
    p_low = recommend_qlora_plan(4.0)
    assert p_low["quantization"] == "4bit-nf4"
    assert p_low["est_peak_vram_gb"] <= 4.0
    assert p_low["lora_r"] == 8

    p_mid = recommend_qlora_plan(5.5)
    assert p_mid["est_peak_vram_gb"] <= 5.5
    assert p_mid["export_gguf"] == "q4_k_m"
    assert p_mid["lora_r"] == 16

    p_high = recommend_qlora_plan(12.0)
    assert p_high["lora_r"] == 32
    assert p_high["max_seq_len"] == 4096


def test_sanitize_training_pair_blocks_secrets_and_short():
    ok_s, r_s, _, _ = sanitize_training_pair("hi", "ok")
    assert ok_s is False and r_s == "too_short"

    ok_tok, r_tok, _, _ = sanitize_training_pair(
        "Посмотри мой ключ API",
        "Вот твой ключ sk-secretToken1234567890abcd для работы",
    )
    assert ok_tok is False and ("secret" in r_tok or r_tok.startswith("dlp:"))

    ok_card, r_card, _, _ = sanitize_training_pair(
        "Запомни карту",
        "Записал карту 4276 3800 1234 5678 в блокнот",
    )
    assert ok_card is False and r_card.startswith("dlp:")

    ok_good, r_good, cu, ca = sanitize_training_pair(
        "Как почистить временные файлы?",
        "Запустите действие cleanup_report, чтобы оценить объём временных файлов.",
    )
    assert ok_good is True and r_good == "ok"
    assert "cleanup_report" in ca and "временные" in cu


def test_export_sft_dataset_from_memory_with_dlp_and_valid_script(tmp_path):
    mem = Memory(tmp_path / "memory.db", profile="default")
    mem.add("user", "Покажи карту архитектуры проекта Ной")
    mem.add("assistant", "Вы можете построить карту зависимостей модулей с помощью действия archmap.")
    mem.add("user", "Секретный токен моего бота")
    mem.add("assistant", "Используй токен 123456789:AABBccDDeeFFggHHiiJJkkLLmmNNooPP")
    mem.add("user", "Как создать веб-приложение?")
    mem.add("assistant", "Используй appgen_generate с шаблоном landing, dashboard или fullstack.")

    out_dir = tmp_path / "finetune_out"
    res = export_sft_dataset(
        data_dir=tmp_path,
        out_dir=out_dir,
        vram_gb=5.5,
        include_skills=True,
        fmt="sharegpt",
    )
    assert res["accepted"] >= 2
    assert res["dropped_dlp"] >= 1

    ds_lines = Path(res["dataset_path"]).read_text(encoding="utf-8").splitlines()
    assert len(ds_lines) == res["accepted"]
    raw_ds = "\n".join(ds_lines)
    assert "123456789:AABB" not in raw_ds
    assert json.loads(ds_lines[0])["conversations"][0]["from"] == "human"

    script_src = Path(res["script_path"]).read_text(encoding="utf-8")
    ast.parse(script_src)  # сгенерированный Python-скрипт синтаксически корректен
    assert "q4_k_m" in script_src

    # Проверяем формат chatml
    res_chatml = export_sft_dataset(
        data_dir=tmp_path,
        out_dir=tmp_path / "finetune_chatml",
        vram_gb=5.5,
        include_skills=False,
        fmt="chatml",
    )
    row0 = json.loads(Path(res_chatml["dataset_path"]).read_text(encoding="utf-8").splitlines()[0])
    assert row0["messages"][1]["role"] == "user"


def test_brain_finetune_actions_registered(tmp_path):
    set_data_dir_override(str(tmp_path))
    assert REGISTRY["brain_finetune_plan"].risk_for({}) == "safe"
    assert REGISTRY["brain_finetune_prepare"].risk_for({}) == "confirm"

    plan_txt = execute("brain_finetune_plan", {"vram_gb": 5.5})
    assert "5.5" in plan_txt and "q4_k_m" in plan_txt

    prep_txt = execute("brain_finetune_prepare", {"vram_gb": 5.5, "include_skills": True})
    assert "Пакет дообучения подготовлен" in prep_txt
    assert (tmp_path / "mind" / "finetune" / "train_unsloth.py").is_file()
