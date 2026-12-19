"""Автосоздание и обновление пользовательских навыков SKILL.md.

Из успешной последовательности шагов или сценария пользователя собирает
переиспользуемый ``SKILL.md`` в ``data/skills/<slug>/SKILL.md``:
  • проверяет и нормализует slug (``^[a-z0-9]+(-[a-z0-9]+)*$``);
  • очищает текст шагов от секретов и приватных токенов через
    ``noah.supervisor.inspect_outgoing_text``;
  • строит frontmatter (``name``, ``description``) и структурированное тело;
  • сохраняет в ``data/skills/<slug>/SKILL.md`` и вызывает ``reload_registry()``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from noah.paths import app_data_dir

_SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def normalize_skill_slug(raw_name: str) -> str:
    s = str(raw_name or "").strip().lower()
    s = re.sub(r"[^a-z0-9-]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s[:64].strip("-")


def _redact_text(text: str) -> str:
    """Очистить текст от API-ключей, карт и паспортов перед записью в SKILL.md."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    raw = re.sub(
        r"\b(?:sk-[A-Za-z0-9_\-]{16,}|gsk_[A-Za-z0-9]{16,}|sk-or-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9]{20,})\b",
        "[REDACTED]",
        raw,
    )
    raw = re.sub(r"\b\d{4}(?:[ -]?\d{4}){2,4}\b", "[CARD-REDACTED]", raw)
    raw = re.sub(r"\b\d{2}\s?\d{2}\s?\d{6}\b", "[ID-REDACTED]", raw)
    return raw


def _check_skill_safety(text: str) -> tuple[bool, str]:
    """Проверить очищенный текст навыка через надзирателя на запрещённые цели."""
    try:
        from noah.supervisor import inspect_outgoing_text
        ok, reason = inspect_outgoing_text(text)
        if not ok and ("надзирател" in reason or "запрещённая цель" in reason):
            return False, reason
    except Exception:
        pass
    return True, ""


@dataclass
class SkillDraft:
    slug: str
    description: str
    markdown: str


class SkillForge:
    """Генератор и менеджер пользовательских навыков в data/skills/."""

    def __init__(self, skills_dir: str | Path | None = None) -> None:
        self.skills_dir = Path(skills_dir) if skills_dir else (Path(app_data_dir()) / "skills")

    def build_draft(
        self,
        name: str,
        goal: str,
        steps: list[str] | str,
        *,
        description: str = "",
        rules: list[str] | str = "",
    ) -> tuple[bool, SkillDraft | None, str]:
        slug = normalize_skill_slug(name)
        if not slug or not _SLUG_RE.match(slug) or len(slug) > 64:
            return False, None, "Имя навыка должно состоять из латиницы, цифр и дефисов (1..64)."

        clean_goal = _redact_text(goal)
        if not clean_goal:
            return False, None, "Укажите цель/сценарий для создаваемого навыка."

        if isinstance(steps, str):
            step_lines = [s.strip("-• \t") for s in steps.splitlines() if s.strip()]
        elif isinstance(steps, (list, tuple)):
            step_lines = [str(s).strip("-• \t") for s in steps if str(s).strip()]
        else:
            step_lines = []
        step_lines = [_redact_text(s) for s in step_lines if _redact_text(s)]
        if not step_lines:
            return False, None, "Нужен хотя бы один шаг инструкции для навыка."

        desc = _redact_text(description) or f"Reusable workflow for: {clean_goal}"
        desc = re.sub(r"[\r\n]+", " ", desc).strip()[:1024]

        if isinstance(rules, str):
            rule_lines = [r.strip("-• \t") for r in rules.splitlines() if r.strip()]
        elif isinstance(rules, (list, tuple)):
            rule_lines = [str(r).strip("-• \t") for r in rules if str(r).strip()]
        else:
            rule_lines = []
        rule_lines = [_redact_text(r) for r in rule_lines if _redact_text(r)]

        body_parts = [
            "---",
            f"name: {slug}",
            f"description: {desc}",
            "---",
            "",
            f"Автоматически оформленный навык (`{slug}`).",
            "",
            f"**Цель:** {clean_goal}",
            "",
            "**Шаги выполнения:**",
        ]
        for idx, st in enumerate(step_lines, 1):
            body_parts.append(f"{idx}. {st}")
        if rule_lines:
            body_parts.append("")
            body_parts.append("**Правила и ограничения:**")
            for rl in rule_lines:
                body_parts.append(f"- {rl}")

        md = "\n".join(body_parts).rstrip() + "\n"
        safe_ok, safe_err = _check_skill_safety(md)
        if not safe_ok:
            return False, None, f"Навык отклонён надзирателем: {safe_err}"
        return True, SkillDraft(slug=slug, description=desc, markdown=md), ""

    def save_skill(
        self,
        name: str,
        goal: str,
        steps: list[str] | str,
        *,
        description: str = "",
        rules: list[str] | str = "",
        reload_global: bool = True,
    ) -> tuple[bool, Path | None, str]:
        ok, draft, err = self.build_draft(name, goal, steps, description=description, rules=rules)
        if not ok or draft is None:
            return False, None, err

        target_dir = self.skills_dir / draft.slug
        target_dir.mkdir(parents=True, exist_ok=True)
        skill_file = target_dir / "SKILL.md"
        skill_file.write_text(draft.markdown, encoding="utf-8")

        result = f"Навык «{draft.slug}» сохранён в {skill_file}."
        if reload_global:
            try:
                from noah.skills import reload_registry
                reload_registry()
            except Exception:
                result += " Обновить реестр не удалось."
            else:
                result += " Реестр обновлён."

        return True, skill_file, result

    def list_custom(self) -> list[dict]:
        if not self.skills_dir.is_dir():
            return []
        out: list[dict] = []
        for sub in sorted(self.skills_dir.iterdir()):
            sk = sub / "SKILL.md"
            if sub.is_dir() and sk.is_file():
                out.append({"name": sub.name, "path": str(sk)})
        return out

    def suggest_from_session(
        self,
        turns: list[dict] | list[str],
        *,
        name_hint: str = "",
        min_steps: int = 2,
    ) -> tuple[bool, SkillDraft | None, str]:
        """Анализирует успешную серию шагов/действий в сессии и предлагает черновик SKILL.md."""
        extracted_steps: list[str] = []
        first_goal = ""
        for item in turns or []:
            if isinstance(item, dict):
                role = str(item.get("role") or "").lower()
                txt = str(item.get("content") or item.get("text") or "").strip()
                if not txt:
                    continue
                if role == "user" and not first_goal:
                    first_goal = txt[:140]
                elif role in ("tool_call", "mind_call", "assistant", "step"):
                    clean_step = re.sub(r"\s+", " ", txt)[:180]
                    if clean_step and clean_step not in extracted_steps:
                        extracted_steps.append(clean_step)
            else:
                txt = re.sub(r"\s+", " ", str(item or "")).strip()[:180]
                if txt:
                    if not first_goal:
                        first_goal = txt[:140]
                    extracted_steps.append(txt)
        if len(extracted_steps) < max(1, int(min_steps)):
            return False, None, f"Недостаточно шагов ({len(extracted_steps)}) для авто-навыка (нужно >= {min_steps})."
        raw_slug = name_hint or re.sub(r"[^a-z0-9]+", "-", first_goal.lower()).strip("-") or "session-workflow"
        slug = normalize_skill_slug(raw_slug) or "session-workflow"
        return self.build_draft(
            name=slug,
            goal=first_goal or "Повторяемый рабочий сценарий",
            steps=extracted_steps[:10],
            rules=["Проверять риски действий перед запуском."],
        )
