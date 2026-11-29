"""Гибридный анализ кода: open-code-review + AST + VirusTotal (v0.32.0).

Требование: гибридная часть для `alibaba/open-code-review` с AST + VirusTotal.

Алгоритм (по плану «Система безопасности — анализ кода и файлов»):
  скачанный/локальный файл → Static Analysis (AST) → VirusTotal → вердикт.

Три слоя:
  1. **AST-статический анализ** (Python): парсинг, сложность, подозрительные
     конструкции (eval/exec, shell-subprocess, network, chmod, освещение
     прав, base64-декодировки). Без зависимостей — чистый ast.
  2. **VirusTotal** (опционально, нужен API-ключ): проверка хэша/URL в
     70+ антивирусах. Без ключа — честный пропуск с пометкой.
  3. **open-code-review-стиль вердикт**: итог `clean / suspicious / malicious`
     + человекочитаемый отчёт (аналог video-обзора кода — но текстом,
     чтобы работало локально и без интернета).

Действие `analyze_code` — risk=safe (только чтение и анализ, без исполнения).
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
from pathlib import Path

from noah.actions import Action, register

# ─────────────────────────────────────────────────────────────────────────────
# Подозреваемые паттерны (без shell-вызовов)
# ─────────────────────────────────────────────────────────────────────────────

# Имена вызовов/макросов, которые часто участвуют во вреде
_DANGER_NAMES = {
    "eval", "exec", "compile", "__import__", "input",
    "os", "subprocess", "system", "popen", "run",
    "chmod", "chown", "remove", "unlink", "rmdir", "rmtree",
    "requests", "urlopen", "urllib", "socket", "connect", "send",
    "open", "write", "writelines", "remove", "replace",
    "base64", "b64decode", "decode", "decompress",
    "os.system", "subprocess.run", "subprocess.Popen", "subprocess.call",
}

# Регулярки для батческих/PowerShell-скриптов (AST не покрывает их)
_SHELL_DANGER_RE = re.compile(
    r"(format\s+[a-z]:|rm\s+-rf|Remove-Item\s+-Recurse|Invoke-WebRequest|"
    r"curl\s+http|wget\s+http|del\s+/[a-z]|reg\s+delete|net\s+user\s+add|"
    r"Disable-Antivirus|Set-ExecutionPolicy\s+Unrestricted)",
    re.IGNORECASE)

_BASE64_RE = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")


# ─────────────────────────────────────────────────────────────────────────────
# AST-анализ (Python)
# ─────────────────────────────────────────────────────────────────────────────

def _analyze_python(source: str) -> dict:
    """Проанализировать Python-код через AST. Возвращает отчёт."""
    report = {
        "lines": len(source.splitlines()),
        "functions": 0, "classes": 0, "imports": [],
        "dangerous_calls": [], "complexity": 0,
        "syntax_error": None,
    }
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        report["syntax_error"] = f"{e.msg} (строка {e.lineno})"
        return report

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            report["functions"] += 1
            # сложность: decision points
            for sub in ast.walk(node):
                if isinstance(sub, (ast.If, ast.For, ast.While, ast.Try,
                                    ast.ExceptHandler, ast.With)):
                    report["complexity"] += 1
        elif isinstance(node, ast.ClassDef):
            report["classes"] += 1
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                names = [node.module or ""] + [a.name for a in node.names]
            report["imports"].extend(n for n in names if n)
        elif isinstance(node, ast.Call):
            name = _call_name(node.func)
            if name and name in _DANGER_NAMES or _is_danger_attr(node.func):
                report["dangerous_calls"].append(
                    f"строка {node.lineno}: {name}()")

    return report


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _is_danger_attr(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute):
        return node.attr in _DANGER_NAMES
    return False


# ─────────────────────────────────────────────────────────────────────────────
# VirusTotal (опционально)
# ─────────────────────────────────────────────────────────────────────────────

def _virustotal_key() -> str:
    """API-ключ VirusTotal из конфига (пустой, если нет)."""
    try:
        from noah.config import load as load_config
        cfg = load_config()
        vt = cfg.get("security", {}).get("virustotal", {})
        if isinstance(vt, dict):
            return str(vt.get("api_key", "")).strip()
    except Exception:
        pass
    return ""


def _virustotal_check(file_path: Path) -> dict:
    """Проверить файл в VirusTotal по хэшу. Без ключа — честный пропуск."""
    key = _virustotal_key()
    if not key:
        return {"checked": False, "note": "нет API-ключа VirusTotal — пропущено"}
    try:
        import requests
        data = file_path.read_bytes()
        sha256 = hashlib.sha256(data).hexdigest()
        headers = {"x-apikey": key}
        url = f"https://www.virustotal.com/api/v3/files/{sha256}"
        resp = requests.get(url, headers=headers, timeout=30)
        if resp.status_code == 404:
            return {"checked": True, "clean": True, "note": "не найдено в VT (новый файл)"}
        resp.raise_for_status()
        j = resp.json()
        results = j.get("data", {}).get("attributes", {}).get("last_analysis_results", {})
        malicious = sum(1 for v in results.values()
                        if isinstance(v, dict) and v.get("result") == "malicious")
        return {
            "checked": True,
            "clean": malicious == 0,
            "malicious_engines": malicious,
            "total_engines": len(results),
            "sha256": sha256,
        }
    except Exception as e:
        return {"checked": False, "note": f"ошибка VirusTotal: {e}"}


# ─────────────────────────────────────────────────────────────────────────────
# Главная функция
# ─────────────────────────────────────────────────────────────────────────────

def analyze_code(path: str, deep: bool = False) -> str:
    """Гибридный анализ файла: AST + VirusTotal + open-code-review-вердикт.

    deep=True — дополнительно проверяет подозрительные батчевые паттерны
    и base64-закодированные блоки (для чужеродных форматов).
    """
    p = Path(path)
    if not p.exists():
        return f"Файл не найден: {path}"
    if not p.is_file():
        return f"Не файл: {path}"

    ext = p.suffix.lower()
    source = p.read_text(encoding="utf-8", errors="replace")

    # 1) AST (Python)
    if ext == ".py":
        py = _analyze_python(source)
    else:
        py = {"lines": len(source.splitlines()), "functions": 0,
              "classes": 0, "imports": [], "dangerous_calls": [],
              "complexity": 0, "syntax_error": None}

    # 2) Shell/batch паттерны (для любого формата, deep)
    shell_hits = []
    if deep:
        for m in _SHELL_DANGER_RE.finditer(source):
            shell_hits.append(m.group(0))
        if ext not in (".py",) and _BASE64_RE.search(source):
            shell_hits.append("длинный base64-блок (потенциальная маскировка)")

    # 3) VirusTotal
    vt = _virustotal_check(p) if (deep or ext == ".py") else \
        {"checked": False, "note": "глубокая проверка отключена"}

    # 4) Вердикт open-code-review-стиля
    issues = []
    if py.get("syntax_error"):
        issues.append(f"Синтаксическая ошибка: {py['syntax_error']}")
    issues.extend(py.get("dangerous_calls", []))
    if shell_hits:
        issues.extend(f"паттерн угрозы: {h}" for h in shell_hits)
    if vt.get("checked") and not vt.get("clean", True):
        issues.append(
            f"VirusTotal: вредоносно в {vt['malicious_engines']}/{vt['total_engines']} детектах")

    if vt.get("checked") and vt.get("clean") and not issues:
        verdict = "clean"
    elif vt.get("checked") and not vt.get("clean"):
        verdict = "malicious"
    elif issues:
        verdict = "suspicious"
    else:
        verdict = "clean"

    # Человекопочитаемый отчёт
    lines = [
        f"Анализ кода: {p.name}",
        f"Вердикт: **{verdict}**",
        f"Формат: {ext or '(без расширения)'}; строк: {py['lines']}",
        f"Функций: {py['functions']}; классов: {py['classes']}; сложность: {py['complexity']}",
    ]
    if py.get("imports"):
        lines.append(f"Импорты: {', '.join(sorted(set(py['imports']))[:12])}")
    if issues:
        lines.append("Найдено проблем:")
        lines.extend(f"  • {i}" for i in issues)
    if vt.get("checked"):
        if vt.get("clean"):
            lines.append("VirusTotal: ✅ чистый")
        else:
            lines.append(f"VirusTotal: ❌ вредоносно ({vt.get('malicious_engines')}/{vt.get('total_engines')})")
    else:
        lines.append(f"VirusTotal: {vt.get('note', 'не проверялось')}")
    lines.append("")
    lines.append("Рекомендация: " + (
        "файл можно использовать." if verdict == "clean" else
        "проверить в песочнице, не выполнять на основном ПК." if verdict == "suspicious" else
        "НЕ выполнять — удалить и сообщить хозяину."))
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Регистрация действия
# ─────────────────────────────────────────────────────────────────────────────

register(Action(
    name="analyze_code",
    description="Гибридный анализ файла кода: AST-статический анализ + VirusTotal + вердикт open-code-review (только чтение, без исполнения)",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Путь к файлу для анализа"},
            "deep": {"type": "boolean",
                     "description": "Глубокая проверка: shell-паттерны, base64, VirusTotal"},
        },
        "required": ["path"],
    },
    risk="safe",  # только чтение и анализ
    func=analyze_code,
))
