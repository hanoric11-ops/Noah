"""Ленивый менеджер опциональных научных библиотек.

Тяжёлые научные зависимости (rdkit, biopython, scanpy, astropy, qiskit,
scipy, sympy, pandas и др.) НЕ включены в базовый requirements.txt, чтобы не
перегружать установку Ноя. Они проверяются локально (safe) и ставятся строго
по запросу/подтверждению пользователя (confirm).
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
import sys

from noah.actions.registry import Action, register

# Категории и отображение pip-пакет -> Python-модуль для импорта
SCI_PACKAGE_CATALOG: dict[str, list[tuple[str, str, str]]] = {
    "bioinformatics": [
        ("biopython", "Bio", "Последовательности ДНК/РНК/белков, BLAST, PDB"),
        ("scanpy", "scanpy", "Анализ single-cell RNA-seq данных"),
        ("anndata", "anndata", "Аннотированные матрицы для биоинформатики"),
        ("pysam", "pysam", "Чтение BAM/SAM/VCF геномных файлов"),
    ],
    "chemistry": [
        ("rdkit", "rdkit", "Хемоинформатика, SMILES, дескрипторы молекул"),
        ("datamol", "datamol", "Манипуляции с молекулами поверх RDKit"),
        ("ase", "ase", "Атомистическое моделирование материалов и химии"),
    ],
    "physics_math": [
        ("scipy", "scipy", "Численные методы, оптимизация, статистика"),
        ("sympy", "sympy", "Символьная математика и дифференциальные уравнения"),
        ("astropy", "astropy", "Астрономия, FITS, координаты и единицы"),
        ("qiskit", "qiskit", "Квантовые схемы и симуляция"),
    ],
    "ml_data": [
        ("pandas", "pandas", "Таблицы и анализ временных рядов"),
        ("scikit-learn", "sklearn", "Классический ML, кластеризация, регрессия"),
        ("matplotlib", "matplotlib", "Научная визуализация и графики"),
        ("polars", "polars", "Быстрая обработка больших таблиц DataFrame"),
    ],
    "neuroscience": [
        ("mne", "mne", "Анализ ЭЭГ/МЭГ и нейрофизиологии"),
        ("nibabel", "nibabel", "Чтение NIfTI/DICOM нейровизуализации"),
    ],
}

_PIP_NAME_TO_MOD = {
    pip_name.lower(): mod_name
    for items in SCI_PACKAGE_CATALOG.values()
    for pip_name, mod_name, _desc in items
}
_PKG_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")


def _is_installed(mod_name: str) -> bool:
    try:
        return importlib.util.find_spec(mod_name) is not None
    except Exception:
        return False


def sci_packages_status(category: str = "") -> str:
    """Показать установленные и доступные к установке научные пакеты (safe)."""
    cat = str(category or "").strip().lower()
    cats = (
        {cat: SCI_PACKAGE_CATALOG[cat]}
        if cat in SCI_PACKAGE_CATALOG
        else SCI_PACKAGE_CATALOG
    )
    lines = ["Научные библиотеки (устанавливаются по требованию):"]
    installed_n = 0
    total_n = 0
    for cname, pkgs in cats.items():
        lines.append(f"\n[{cname}]")
        for pip_name, mod_name, desc in pkgs:
            total_n += 1
            ok = _is_installed(mod_name)
            if ok:
                installed_n += 1
            mark = "✅" if ok else "⬜"
            lines.append(f"  {mark} {pip_name} — {desc}")
    lines.append(f"\nУстановлено: {installed_n}/{total_n}.")
    lines.append("Чтобы поставить нужные: sci_packages(action='install', packages='biopython, scipy').")
    return "\n".join(lines)


def sci_packages_install(packages: str = "", category: str = "") -> str:
    """Установить выбранные научные пакеты через текущий Python pip (confirm)."""
    if getattr(sys, "frozen", False):
        return (
            "Установка научных pip-пакетов недоступна внутри собранного Noah.exe. "
            "Запустите Ноя из исходников / Python-venv или установите пакеты во внешний "
            "Python и вызывайте его через code_action / sandbox_run."
        )

    targets: list[str] = []
    raw_pkgs = [p.strip().lower() for p in str(packages or "").replace(";", ",").split(",") if p.strip()]
    cat = str(category or "").strip().lower()
    if not raw_pkgs and cat in SCI_PACKAGE_CATALOG:
        raw_pkgs = [pip_name for pip_name, _m, _d in SCI_PACKAGE_CATALOG[cat]]
    if not raw_pkgs:
        return "Укажите пакеты через запятую (например 'biopython, rdkit') или категорию."

    invalid = [p for p in raw_pkgs if not _PKG_NAME_RE.match(p)]
    if invalid:
        return f"Отклонены некорректные имена пакетов: {', '.join(invalid)}"

    for p in raw_pkgs:
        if p in _PIP_NAME_TO_MOD and _is_installed(_PIP_NAME_TO_MOD[p]):
            continue
        if p not in targets:
            targets.append(p)

    if not targets:
        return f"Все указанные пакеты уже установлены: {', '.join(raw_pkgs)}."

    try:
        from noah.supervisor import guard_outbound_url
        wl_ok, wl_msg = guard_outbound_url("https://pypi.org", service="PyPI (sci_packages)")
        if not wl_ok:
            return wl_msg
    except ImportError:
        pass

    try:
        from noah.loadguard import heavy_profile_scope
    except Exception:  # pragma: no cover
        from contextlib import nullcontext
        def heavy_profile_scope(_p: str = "scientific"):
            return nullcontext()

    try:
        import shutil as _sh
        py_exe = (
            (_sh.which("python") or _sh.which("py") or _sh.which("python3") or "")
            if getattr(sys, "frozen", False)
            else sys.executable
        )
        if not py_exe:
            return "Для установки научных пакетов через pip требуется установленный Python в PATH."
        with heavy_profile_scope("scientific"):
            proc = subprocess.run(
                [py_exe, "-m", "pip", "install", "--disable-pip-version-check", *targets],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=600,
            )
        if proc.returncode == 0:
            return f"Научные пакеты установлены (профиль: scientific): {', '.join(targets)}."
        tail = "\n".join((proc.stderr or proc.stdout or "").splitlines()[-8:])
        return f"Ошибка установки ({proc.returncode}):\n{tail}"
    except Exception as exc:
        return f"Ошибка запуска pip для научных пакетов: {type(exc).__name__}: {exc}"


def sci_packages(action: str = "status", category: str = "", packages: str = "") -> str:
    """Менеджер научных библиотек: status/check (safe) и install (confirm)."""
    act = str(action or "status").strip().lower()
    if act in ("status", "check", "list"):
        return sci_packages_status(category=category)
    if act == "install":
        return sci_packages_install(packages=packages, category=category)
    return "Неизвестное под-действие sci_packages. Доступны: status, check, install."


def _sci_risk(args: dict) -> str:
    act = str((args or {}).get("action", "status") or "status").strip().lower()
    return "confirm" if act == "install" else "safe"


register(Action(
    name="sci_packages",
    description="Опциональные научные библиотеки (biopython, rdkit, scanpy, scipy, sympy, astropy, qiskit и др.): проверка статуса и установка по запросу.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "status | check | install", "default": "status"},
            "category": {"type": "string", "description": "Категория (bioinformatics, chemistry, physics_math, ml_data, neuroscience)."},
            "packages": {"type": "string", "description": "Пакеты через запятую для install (например 'biopython, scipy')."},
        },
    },
    risk=_sci_risk,
    func=sci_packages,
    details_fn=lambda a: [
        f"Действие: {a.get('action', 'status')}",
        f"Пакеты: {a.get('packages') or a.get('category') or '(не выбраны)'}",
    ],
))
