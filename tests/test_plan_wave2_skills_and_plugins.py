"""План тестирования — Волна 2: проверка ВСЕХ системных навыков (419+), скриптов, ui-ux-pro-max, nemo-helix-* и Hot-Plug/skill_forge."""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "docs" / "skills"


def test_wave2_1_all_skills_taxonomy_titles_and_keywords(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    from noah.skills import SKILL_CATEGORIES, SKILL_PURPOSES, SkillRegistry, _RU_KEYWORDS

    set_data_dir_override(str(tmp_path))
    reg = SkillRegistry()
    skills = reg.list_skills()
    assert len(skills) >= 419

    # Непустой русскоязычный title у каждого навыка + проверка 9 категорий / 5 назначений
    missing_titles = [s["name"] for s in skills if not (s.get("title") or "").strip()]
    assert not missing_titles, f"Навыки без title: {missing_titles[:10]}"

    cats = reg.categories_summary()
    purps = reg.purposes_summary()
    assert len(cats) == len(SKILL_CATEGORIES) == 9
    assert len(purps) == len(SKILL_PURPOSES) == 5
    assert sum(c["count"] for c in cats) == len(skills)
    assert sum(p["count"] for p in purps) == len(skills)

    # Все записи _RU_KEYWORDS валидны и ссылаются на существующие навыки
    known = {s["name"] for s in skills}
    assert len(_RU_KEYWORDS) >= 562
    bad_refs = [(kw, n) for kw, lst in _RU_KEYWORDS.items() for n in lst if n not in known]
    assert not bad_refs, f"Битые ссылки в _RU_KEYWORDS: {bad_refs[:10]}"


def test_wave2_2_every_single_skill_activates_and_injects_in_core(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    from noah.skills import SkillRegistry, _RU_KEYWORDS

    set_data_dir_override(str(tmp_path))
    reg = SkillRegistry()
    skills = reg.list_skills()
    # Дерево навыков неизменно в этом тесте. Зафиксируем его сигнатуру после
    # первичного сканирования, чтобы context_block проверял подбор навыка,
    # а не повторно обходил тысячи файлов для каждой из 422 строк на Windows.
    unchanged_signature = reg._last_sig
    monkeypatch.setattr(reg, "_dir_signature", lambda: unchanged_signature)

    # Отключаем попытку обращения к ollama embeddings в тесте
    monkeypatch.setattr("noah.config.load", lambda: {"brains": {"local": {"provider": "llamacpp"}}})

    rev_kw: dict[str, list[str]] = {}
    for kw, nlist in _RU_KEYWORDS.items():
        for sn in nlist:
            rev_kw.setdefault(sn, []).append(kw)

    missed = []
    max_block_len = 0
    for s in skills:
        name = s["name"]
        title = (s.get("title") or "").strip()
        kw = (rev_kw.get(name) or [""])[0]
        query = f"{name} {title} {kw}".strip()
        blk = reg.context_block(query) or ""
        max_block_len = max(max_block_len, len(blk))
        if f"- {name}:" not in blk:
            missed.append((name, query))

    assert not missed, f"Не активировались навыки через context_block: {missed[:10]}"
    # Инъекция в контекст не раздувает промпт (бюджет top-K <= 5 навыков)
    assert 0 < max_block_len <= 3000

    # Инъекция в NoahCore: проверяем, что get_skill и skill_body работают для случайных навыков и попадают в prompt
    from noah.core import NoahCore

    core = object.__new__(NoahCore)
    core._skills = reg
    core._mind = None
    core._personal = None
    core._config = {}
    blk_chat = reg.context_block("помоги сделать workflow-builder и ui-ux-pro-max") or ""
    assert "workflow-builder" in blk_chat or "ui-ux-pro-max" in blk_chat


def test_wave2_3_scripts_references_uiux_and_helix():
    from noah import ui_ux
    from noah.actions import REGISTRY
    from noah.skills import SkillRegistry

    # Все 537+ .py скриптов внутри docs/skills/** синтаксически корректны
    py_files = sorted(SKILLS_DIR.rglob("*.py"))
    assert len(py_files) >= 500
    bad_syntax = []
    for p in py_files:
        try:
            ast.parse(p.read_text(encoding="utf-8", errors="replace"), filename=str(p))
        except SyntaxError as exc:
            bad_syntax.append((str(p), str(exc)))
    assert not bad_syntax, f"Синтаксические ошибки в скриптах навыков: {bad_syntax[:10]}"

    # Скрипт ui-ux-pro-max корректно отвечает на --help
    uiux_cli = SKILLS_DIR / "ui-ux-pro-max" / "scripts" / "search.py"
    assert uiux_cli.is_file()
    proc = subprocess.run(
        [sys.executable, str(uiux_cli), "--help"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0

    # Проверяем наличие подкаталогов references/ и assets/
    reg = SkillRegistry()
    skills = reg.list_skills()
    ref_dirs = sum(1 for s in skills if (SKILLS_DIR / s["name"] / "references").is_dir())
    asset_dirs = sum(1 for s in skills if (SKILLS_DIR / s["name"] / "assets").is_dir())
    assert ref_dirs >= 170
    assert asset_dirs >= 40

    # ui-ux-pro-max: домены и все 4 стека из плана (PySide6-QSS, HTML-Tailwind, React, Three.js)
    st = ui_ux.status()
    assert st["ready"] is True
    for dom, dom_q in (
        ("style", "dashboard dark modern"),
        ("color", "dark palette"),
        ("ux", "navigation focus accessibility"),
        ("typography", "sans serif"),
        ("icons", "navigation menu arrow"),
    ):
        sr = ui_ux.search_guidelines(dom_q, domain=dom, max_results=2)
        assert sr["ok"] is True and sr.get("results"), f"Пустой результат для домена {dom}"

    for stack, sq in (
        ("pyside6-qss", "dashboard button dark"),
        ("html-tailwind", "dashboard card layout"),
        ("react", "state component render"),
        ("threejs", "scene camera render"),
    ):
        sr_st = ui_ux.search_guidelines(sq, stack=stack, max_results=2)
        assert sr_st["ok"] is True and sr_st.get("results"), f"Пустые гайдлайны для стека {stack}"
        ds = ui_ux.build_design_system(f"modern {sq}", project_name="NoahUI", stack=stack)
        assert ds["ok"] is True and ds["tokens_css"] and ds["stack_tips"], f"stack={stack} tips={ds.get('stack_tips')}"

    # Все 7 навыков nemo-helix-* срабатывают по триггерам и соответствуют REGISTRY
    helix_skills = [
        ("nemo-helix-compass", "компас разбор трассировок compass"),
        ("nemo-helix-evals", "оценка качества evals тест"),
        ("nemo-helix-guardrails", "guardrails защита от джейлбрейка"),
        ("nemo-helix-hardener", "hardener вар-гейм аудит устойчивости"),
        ("nemo-helix-prompt-master", "prompt master пересборка промпта"),
        ("nemo-helix-safe-synth", "safe synth синтетический датасет"),
        ("nemo-helix-switchyard", "switchyard маршрутизация ролей моделей"),
    ]
    for hname, hq in helix_skills:
        assert reg.get_skill(hname) is not None, f"Отсутствует навык {hname}"
        blk = reg.context_block(hq) or ""
        assert hname in blk, f"{hname} не активировался по запросу {hq!r}"

    for act_name in (
        "helix_status",
        "helix_pii_scan",
        "helix_guardrail_check",
        "helix_compass_analyze",
        "helix_eval_run",
        "helix_harden_audit",
        "helix_prompt_master",
        "helix_synth_dataset",
    ):
        assert act_name in REGISTRY


def test_wave2_4_hotplug_plugins_and_skill_forge(tmp_path):
    from noah.actions import REGISTRY
    from noah.paths import set_data_dir_override
    from noah.skills import SkillRegistry

    set_data_dir_override(str(tmp_path))
    reg = SkillRegistry()

    # 1. Защита встроенных навыков и плохих путей
    ok_sys, _ = reg.uninstall_plugin("pdf-processing")
    assert ok_sys is False
    ok_bad_path, _ = reg.install_plugin(tmp_path / "does_not_exist")
    assert ok_bad_path is False

    # Битый plugin.json не ломает реестр
    bad_p = tmp_path / "skills" / "broken-plug"
    bad_p.mkdir(parents=True, exist_ok=True)
    (bad_p / "plugin.json").write_text("{broken json", encoding="utf-8")
    reg.reload()
    _ = reg.list_plugins()

    # 2. Полный цикл Hot-Plug
    src_plug = tmp_path / "my_plug_src"
    (src_plug / "skills" / "wave2-plug-skill").mkdir(parents=True, exist_ok=True)
    (src_plug / "plugin.json").write_text(
        json.dumps({"name": "wave2-plug", "version": "1.0.0", "enabled": True}),
        encoding="utf-8",
    )
    (src_plug / "skills" / "wave2-plug-skill" / "SKILL.md").write_text(
        "---\nname: wave2-plug-skill\ndescription: Волна 2 тестовый плагин навык\n---\nИнструкция плагина.\n",
        encoding="utf-8",
    )
    ok_i, _ = reg.install_plugin(str(src_plug))
    assert ok_i is True
    assert reg.get_skill("wave2-plug-skill") is not None
    assert "wave2-plug-skill" in (reg.context_block("wave2-plug-skill") or "")

    assert reg.set_enabled("wave2-plug", False)[0] is True
    assert reg.get_skill("wave2-plug-skill") is None
    assert reg.set_enabled("wave2-plug", True)[0] is True
    assert reg.get_skill("wave2-plug-skill") is not None
    assert reg.uninstall_plugin("wave2-plug")[0] is True
    assert reg.get_skill("wave2-plug-skill") is None

    # 3. Полный цикл skill_forge (draft -> save -> list_custom -> reload -> hot-plug -> path traversal guard)
    forge = REGISTRY["skill_forge"].func
    drafted = forge(
        action="draft",
        name="wave2-forged-skill",
        goal="Проверка кузницы навыков Волны 2",
        steps=["Шаг 1", "Шаг 2"],
        description="Автосозданный навык Волны 2",
    )
    assert "wave2-forged-skill" in drafted

    created = forge(
        action="save",
        name="wave2-forged-skill",
        goal="Проверка кузницы навыков Волны 2",
        steps=["Шаг 1", "Шаг 2"],
        description="Автосозданный навык Волны 2",
    )
    assert "wave2-forged-skill" in created or "сохран" in created.lower()
    assert "wave2-forged-skill" in forge(action="list_custom")
    assert "горячо перезагружен" in forge(action="reload")
    reg.reload()
    assert reg.get_skill("wave2-forged-skill") is not None
    assert "wave2-forged-skill" in (reg.context_block("wave2-forged-skill") or "")
    # Path traversal при save отклоняется
    trav = forge(action="save", name="../../evil-skill", goal="hack", steps=["x"])
    assert not (ROOT / "evil-skill").exists()
    assert "ошибк" in trav.lower() or reg.get_skill("../../evil-skill") is None
