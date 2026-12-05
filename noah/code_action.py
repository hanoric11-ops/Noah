"""Code-as-action для Ноя (паттерн smolagents поверх песочницы sandbox.py, Этап 2).

Вместо цепочки из десятка одношаговых JSON-вызовов мозг может написать
короткий Python-скрипт для вычислений, преобразования данных, парсинга и
анализа текста:
  1. ``validate_code_ast(code)`` — строгий статический аудит AST: разрешены
     только безопасные стандартные модули (без сети, subprocess, записи на диск,
     eval/exec и dunder-обходов).
  2. ``CodeActionExecutor.run(...)`` — прогон через AST-фильтр и запуск в
     изолированной клетке ``noah/actions/sandbox.py::sandbox_python`` с
     тайм-аутом и лимитом памяти.
"""
from __future__ import annotations

import ast
import json
import time
from dataclasses import dataclass, field

SAFE_MODULES: frozenset[str] = frozenset({
    "math", "cmath", "decimal", "fractions", "statistics", "random",
    "json", "csv", "re", "string", "textwrap",
    "datetime", "collections", "itertools", "functools",
    "hashlib", "typing", "dataclasses",
})

FORBIDDEN_CALLS: frozenset[str] = frozenset({
    "eval", "exec", "compile", "__import__", "open", "input",
    "breakpoint", "globals", "locals", "vars", "dir",
    "getattr", "setattr", "delattr", "memoryview",
})


def validate_code_ast(code: str) -> tuple[bool, list[str]]:
    """Статический AST-аудит Python-кода перед запуском в песочнице."""
    src = str(code or "").strip()
    if not src:
        return False, ["Пустой код."]
    if len(src) > 16000:
        return False, ["Код превышает лимит 16000 символов."]
    try:
        tree = ast.parse(src, filename="<code_action>")
    except SyntaxError as exc:
        return False, [f"Синтаксическая ошибка на строке {exc.lineno}: {exc.msg}"]

    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = str(alias.name or "").split(".", 1)[0]
                if root not in SAFE_MODULES:
                    violations.append(f"Запрещённый импорт модуля: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            root = str(node.module or "").split(".", 1)[0]
            if node.level or root not in SAFE_MODULES:
                violations.append(f"Запрещённый импорт from: {node.module or '.'}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
                violations.append(f"Запрещённый вызов функции: {node.func.id}()")
        elif isinstance(node, ast.Attribute):
            if str(node.attr or "").startswith("__"):
                violations.append(f"Запрещённый доступ к dunder-атрибуту: {node.attr}")
        elif isinstance(node, ast.Name):
            if str(node.id or "").startswith("__") and node.id not in ("__name__",):
                violations.append(f"Запрещённое обращение к системному имени: {node.id}")

    # Дедупликация с сохранением порядка
    uniq: list[str] = []
    for v in violations:
        if v not in uniq:
            uniq.append(v)
    return (len(uniq) == 0), uniq


@dataclass
class CodeActionResult:
    ok: bool
    output: str = ""
    error: str = ""
    elapsed_s: float = 0.0
    violations: list[str] = field(default_factory=list)
    review_verdict: str = ""


class CodeActionExecutor:
    """Исполнитель Code-as-action поверх AST-валидатора, двухфазного ревью и sandbox_python."""

    def __init__(self, default_timeout: int = 15):
        self.default_timeout = max(1, min(60, int(default_timeout)))

    def validate(self, code: str) -> CodeActionResult:
        ok, violations = validate_code_ast(code)
        if not ok:
            return CodeActionResult(
                ok=False,
                error="; ".join(violations),
                violations=violations,
                review_verdict="block",
            )
        try:
            from noah.actions.code_review import two_phase_code_review
            rev = two_phase_code_review(code=code, use_llm=False)
            if rev.get("verdict") == "block":
                return CodeActionResult(
                    ok=False,
                    error="Код-ревью (Фаза 1) отклонило код: " + "; ".join(rev.get("issues") or []),
                    violations=list(rev.get("issues") or []),
                    review_verdict="block",
                )
            return CodeActionResult(
                ok=True,
                output="AST и гейт код-ревью пройдены.",
                review_verdict=str(rev.get("verdict") or "clean"),
            )
        except Exception:
            return CodeActionResult(ok=True, output="AST-проверка пройдена.", review_verdict="clean")

    def run(
        self,
        code: str,
        *,
        context: dict | list | str | None = None,
        timeout: int | None = None,
        review_with_llm: bool = False,
    ) -> CodeActionResult:
        ok, violations = validate_code_ast(code)
        if not ok:
            return CodeActionResult(
                ok=False,
                error="Код отклонён AST-фильтром: " + "; ".join(violations),
                violations=violations,
                review_verdict="block",
            )

        review_verdict = "clean"
        try:
            from noah.actions.code_review import two_phase_code_review
            rev = two_phase_code_review(code=code, use_llm=bool(review_with_llm))
            review_verdict = str(rev.get("verdict") or "clean")
            if review_verdict == "block":
                return CodeActionResult(
                    ok=False,
                    error="Код отклонён двухфазным код-ревью: " + "; ".join(rev.get("issues") or []),
                    violations=list(rev.get("issues") or []),
                    review_verdict="block",
                )
        except Exception:
            pass

        ctx_json = json.dumps(context if context is not None else {}, ensure_ascii=False)
        if len(ctx_json) > 32000:
            return CodeActionResult(
                ok=False,
                error="Переданный context превышает лимит 32000 символов.",
                review_verdict=review_verdict,
            )

        wrapped = (
            "import json as _noah_json\n"
            f"NOAH_CONTEXT = _noah_json.loads({ctx_json!r})\n"
            f"{str(code).strip()}\n"
        )
        to = max(1, min(60, int(timeout or self.default_timeout)))
        t0 = time.monotonic()
        try:
            from noah.actions.sandbox import sandbox_python
            raw = str(sandbox_python(wrapped, timeout=to))
        except Exception as exc:
            return CodeActionResult(
                ok=False,
                error=f"Ошибка песочницы: {type(exc).__name__}: {exc}",
                elapsed_s=round(time.monotonic() - t0, 3),
                review_verdict=review_verdict,
            )
        elapsed = round(time.monotonic() - t0, 3)

        # Разбираем стандартный формат ответа sandbox_python
        is_ok = "выполнен (OK," in raw
        body = raw
        if "Вывод:\n" in raw:
            body = raw.split("Вывод:\n", 1)[1].strip()
        if is_ok:
            return CodeActionResult(ok=True, output=body, elapsed_s=elapsed, review_verdict=review_verdict)
        return CodeActionResult(ok=False, output=body, error=raw, elapsed_s=elapsed, review_verdict=review_verdict)
