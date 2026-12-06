"""Гибридный анализ кода: статический AST-разбор + VirusTotal.

Алгоритм:
  скачанный/локальный файл → Static Analysis (AST) → VirusTotal → вердикт.

Три слоя:
  1. **AST-статический анализ** (Python): парсинг, сложность, подозрительные
     конструкции (eval/exec, shell-subprocess, network, chmod, повышение
     прав, base64-декодировки). Без зависимостей — чистый ast.
  2. **VirusTotal** (опционально, нужен API-ключ): проверка хэша/URL в
     70+ антивирусах. Без ключа — честный пропуск с пометкой.
  3. **Итоговый вердикт**: `clean / suspicious / malicious` + отчёт.

Действие `analyze_code` — risk=safe (только чтение и анализ, без исполнения).
"""
from __future__ import annotations

import ast
import hashlib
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
        from noah.supervisor import guard_outbound_url, find_whitelist_block_in_exception
        wl_ok, wl_msg = guard_outbound_url("https://www.virustotal.com/api/v3/", service="virustotal.com")
        if not wl_ok:
            return {"checked": False, "note": wl_msg}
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
        try:
            blk = find_whitelist_block_in_exception(e)
            if blk is not None:
                return {"checked": False, "note": str(blk)}
        except Exception:
            pass
        return {"checked": False, "note": f"ошибка VirusTotal: {e}"}


# ─────────────────────────────────────────────────────────────────────────────
# Главная функция
# ─────────────────────────────────────────────────────────────────────────────

def analyze_code(path: str, deep: bool = False) -> str:
    """Гибридный анализ файла: AST + VirusTotal + итоговый вердикт.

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

    # 4) Итоговый вердикт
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
        "НЕ выполнять — удалить и сообщить пользователю."))
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Регистрация действия
# ─────────────────────────────────────────────────────────────────────────────

register(Action(
    name="analyze_code",
    description="Гибридный анализ файла кода: AST-статический анализ + VirusTotal + вердикт безопасности (только чтение, без исполнения)",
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


# ─────────────────────────────────────────────────────────────────────────────
# Двухфазное код-ревью (статический анализ + контекстная проверка)
# ─────────────────────────────────────────────────────────────────────────────

_NEIGHBOR_EXTS = {".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json"}
_CRITICAL_PATTERNS = (
    re.compile(r"\bsubprocess\.[A-Za-z_]+\([^)]*shell\s*=\s*True", re.S),
    re.compile(r"\bos\.system\s*\("),
    re.compile(r"\b(?:eval|exec)\s*\("),
    re.compile(r"__import__\s*\("),
)


def _collect_neighbor_context(
    project_dir: Path | None,
    skip_name: str = "",
    max_files: int = 5,
    max_chars_each: int = 1200,
) -> list[dict]:
    """Собрать компактный контекст соседних файлов проекта для Фазы 2 ревью."""
    if project_dir is None or not project_dir.is_dir():
        return []
    out: list[dict] = []
    try:
        candidates = sorted(
            p for p in project_dir.iterdir()
            if p.is_file()
            and p.suffix.lower() in _NEIGHBOR_EXTS
            and p.name != skip_name
            and not p.name.startswith(".")
        )
    except Exception:
        return []
    for p in candidates[:max_files]:
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")[:max_chars_each]
            out.append({"name": p.name, "path": str(p), "snippet": txt})
        except Exception:
            continue
    return out


def _phase1_static_gate(
    source: str,
    *,
    filename: str = "snippet.py",
    path_obj: Path | None = None,
    deep: bool = False,
) -> dict:
    """Фаза 1: AST/синтаксис, опасные вызовы, DLP и VirusTotal."""
    ext = Path(filename).suffix.lower() or ".py"
    issues: list[str] = []
    critical: list[str] = []
    ast_rep: dict = {
        "lines": len(source.splitlines()),
        "functions": 0, "classes": 0, "imports": [],
        "dangerous_calls": [], "complexity": 0, "syntax_error": None,
    }

    if ext == ".py":
        ast_rep = _analyze_python(source)
        if ast_rep.get("syntax_error"):
            critical.append(f"Синтаксическая ошибка: {ast_rep['syntax_error']}")
        for call in ast_rep.get("dangerous_calls", []):
            issues.append(call)
        for pat in _CRITICAL_PATTERNS:
            if pat.search(source):
                critical.append(f"Критический вызов: {pat.pattern[:48]}")
    elif ext == ".json":
        try:
            import json as _json
            _json.loads(source)
        except Exception as exc:
            critical.append(f"Некорректный JSON: {exc}")

    # Shell/batch угрозы
    for m in _SHELL_DANGER_RE.finditer(source):
        critical.append(f"Опасная команда: {m.group(0)}")
    if deep and ext != ".py" and _BASE64_RE.search(source):
        issues.append("Длинный base64-блок (проверьте содержимое)")

    # DLP-проверка (секреты, токены, карты внутри кода)
    try:
        from noah.supervisor import inspect_outgoing_text
        dlp_ok, dlp_why = inspect_outgoing_text(source)
        if not dlp_ok:
            critical.append(f"DLP: {dlp_why}")
    except Exception:
        pass

    # VirusTotal для реального файла (если настроен ключ)
    vt = _virustotal_check(path_obj) if (path_obj is not None and path_obj.is_file()) else {
        "checked": False, "note": "проверка в памяти (без VT-хэша)",
    }
    if vt.get("checked") and not vt.get("clean", True):
        critical.append(f"VirusTotal: вредоносно ({vt.get('malicious_engines')}/{vt.get('total_engines')})")

    all_issues = critical + [i for i in issues if i not in critical]
    if critical:
        verdict = "block"
    elif all_issues:
        verdict = "warn"
    else:
        verdict = "clean"

    return {
        "ok": verdict != "block",
        "verdict": verdict,
        "critical": critical,
        "issues": all_issues,
        "ast": ast_rep,
        "vt": vt,
    }


def _phase2_llm_review(
    source: str,
    *,
    filename: str,
    phase1: dict,
    neighbors: list[dict],
    diff: str = "",
    use_llm: bool = True,
) -> dict:
    """Фаза 2: контекстное LLM-ревью кода/диффа с соседними файлами проекта."""
    if not use_llm:
        return {"llm_used": False, "verdict": phase1["verdict"], "notes": "LLM-фаза отключена."}
    if phase1["verdict"] == "block":
        return {
            "llm_used": False,
            "verdict": "block",
            "notes": "Фаза 2 пропущена: Фаза 1 отклонила код (" + "; ".join(phase1["critical"]) + ").",
        }

    ctx_blocks = []
    for nb in neighbors[:4]:
        ctx_blocks.append(f"--- Соседний файл: {nb['name']} ---\n{nb['snippet']}")
    ctx_txt = "\n\n".join(ctx_blocks) if ctx_blocks else "(соседних файлов нет)"

    prompt = (
        f"Проведи краткое инженерное код-ревью файла `{filename}`.\n"
        f"Итоги Фазы 1 (AST/DLP): {phase1['verdict']}, замечания: {phase1['issues'] or 'нет'}.\n\n"
        f"Контекст проекта:\n{ctx_txt}\n\n"
    )
    if diff.strip():
        prompt += f"Дифф изменений:\n{diff[:3500]}\n\n"
    prompt += (
        f"Проверяемый код:\n```\n{source[:4500]}\n```\n\n"
        "Ответь коротко: 1) Вердикт (CLEAN / WARN / BLOCK), 2) Найденные баги/риски/несостыковки "
        "с соседними файлами, 3) Что улучшить."
    )

    try:
        from noah.config import load as _load_cfg
        from noah.brains import Router
        cfg = _load_cfg() or {}
        router = Router(cfg.get("brains", {}), cfg.get("privacy", {}))
        ans, _tcs, label = router.chat(
            [
                {"role": "system", "content": "Ты строгий и конструктивный ревьюер кода."},
                {"role": "user", "content": prompt},
            ],
            tools=None,
            role="main",
            task_profile="code",
        )
        ans_s = str(ans or "").strip()
        up = ans_s.upper()
        llm_v = "block" if "VERDICT: BLOCK" in up or "ВЕРДИКТ: BLOCK" in up or "\nBLOCK" in up else (
            "warn" if "WARN" in up else "clean"
        )
        return {"llm_used": True, "provider": label, "verdict": llm_v, "notes": ans_s[:2000]}
    except Exception as exc:
        return {
            "llm_used": False,
            "verdict": phase1["verdict"],
            "notes": f"Локальное структурное ревью (LLM не использована: {type(exc).__name__}).",
        }


def two_phase_code_review(
    *,
    code: str = "",
    path: str = "",
    project_dir: str = "",
    diff: str = "",
    use_llm: bool = True,
    deep: bool = False,
) -> dict:
    """Двухфазное код-ревью: (1) AST/синтаксис/опасные вызовы/DLP/VT + (2) LLM-ревью с контекстом."""
    p_obj: Path | None = Path(path) if str(path or "").strip() else None
    src = str(code or "")
    filename = p_obj.name if p_obj is not None else "snippet.py"

    if not src and p_obj is not None:
        if not p_obj.is_file():
            return {
                "ok": False,
                "verdict": "block",
                "issues": [f"Файл не найден: {path}"],
                "phase1": {"ok": False, "verdict": "block", "critical": [f"Файл не найден: {path}"], "issues": []},
                "phase2": {"llm_used": False, "verdict": "block", "notes": ""},
                "neighbors": [],
                "summary": f"Файл не найден: {path}",
            }
        src = p_obj.read_text(encoding="utf-8", errors="replace")

    if not src.strip():
        return {
            "ok": False,
            "verdict": "block",
            "issues": ["Пустой код для проверки."],
            "phase1": {"ok": False, "verdict": "block", "critical": ["Пустой код."], "issues": []},
            "phase2": {"llm_used": False, "verdict": "block", "notes": ""},
            "neighbors": [],
            "summary": "Пустой код для проверки.",
        }

    proj_p = Path(project_dir) if str(project_dir or "").strip() else (p_obj.parent if p_obj is not None else None)
    neighbors = _collect_neighbor_context(proj_p, skip_name=filename)

    p1 = _phase1_static_gate(src, filename=filename, path_obj=p_obj, deep=deep)
    p2 = _phase2_llm_review(src, filename=filename, phase1=p1, neighbors=neighbors, diff=diff, use_llm=use_llm)

    if p1["verdict"] == "block" or p2["verdict"] == "block":
        final_v = "block"
    elif p1["verdict"] == "warn" or p2["verdict"] == "warn":
        final_v = "warn"
    else:
        final_v = "clean"

    lines = [
        f"Двухфазное код-ревью `{filename}`: **{final_v.upper()}**",
        f"• Фаза 1 (AST/опасные вызовы/DLP/VT): {p1['verdict']} (замечаний: {len(p1['issues'])})",
        f"• Контекст проекта: соседних файлов {len(neighbors)}",
        f"• Фаза 2 (Alibaba OCR / LLM): {'проверена (' + str(p2.get('provider', 'LLM')) + ')' if p2.get('llm_used') else p2.get('notes', 'локальный режим')}",
    ]
    if p1["issues"]:
        lines.append("• Находки Фазы 1: " + "; ".join(p1["issues"][:8]))
    if p2.get("llm_used") and p2.get("notes"):
        lines.append("• Комментарий Фазы 2:\n" + p2["notes"][:900])

    return {
        "ok": final_v != "block",
        "verdict": final_v,
        "issues": p1["issues"],
        "phase1": p1,
        "phase2": p2,
        "neighbors": [n["name"] for n in neighbors],
        "summary": "\n".join(lines),
    }


def code_review_gate(
    path: str = "",
    code: str = "",
    project_dir: str = "",
    diff: str = "",
    use_llm: bool = True,
) -> str:
    """Выполнить двухфазное код-ревью файла или фрагмента кода с контекстом проекта (safe)."""
    res = two_phase_code_review(
        code=code, path=path, project_dir=project_dir, diff=diff, use_llm=bool(use_llm), deep=True,
    )
    return str(res.get("summary") or "")


register(Action(
    name="code_review_gate",
    description="Двухфазное код-ревью (Фаза 1: AST/DLP/VirusTotal + Фаза 2: контекстное LLM-ревью с соседними файлами проекта).",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Путь к проверяемому файлу."},
            "code": {"type": "string", "description": "Исходный код (если проверяется фрагмент в памяти)."},
            "project_dir": {"type": "string", "description": "Папка проекта для чтения соседних файлов."},
            "diff": {"type": "string", "description": "Необязательный дифф изменений."},
            "use_llm": {"type": "boolean", "description": "Запускать Фазу 2 (LLM-ревью).", "default": True},
        },
        "required": [],
    },
    risk="safe",
    func=code_review_gate,
))
