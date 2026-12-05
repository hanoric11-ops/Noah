"""Тесты noah/supervisor.py — whitelist исключений (v0.36.3)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import noah.supervisor as sup

_HOST_RE = re.compile(r"https?://([a-z0-9.-]+)", re.IGNORECASE)
_SCAN_ROOTS = ("noah", "scripts", "docs")
_SCAN_EXTS = (".py", ".md")


def _project_hosts() -> set[str]:
    """Все host-имена из кода и основной документации проекта (без сторонних docs/skills)."""
    repo_root = Path(__file__).resolve().parent.parent
    skills_dir = (repo_root / "docs" / "skills").resolve()
    roots = []
    for r in _SCAN_ROOTS:
        p = repo_root / r
        if p.exists():
            roots.append(p)
    hosts: set[str] = set()
    for root in roots:
        for f in root.rglob("*"):
            if f.is_file() and f.suffix.lower() in _SCAN_EXTS and "__pycache__" not in f.parts:
                try:
                    if f.resolve().is_relative_to(skills_dir):
                        continue
                    text = f.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    continue
                for m in _HOST_RE.finditer(text):
                    hosts.add(m.group(1).lower().rstrip("."))
    return hosts


def test_all_project_hosts_whitelisted():
    """Каждый host проекта должен быть в ALLOWED_HOSTS (или его суффиксом)."""
    allowed = [h.lower() for h, _ in sup.ALLOWED_HOSTS]
    missing = []
    for h in sorted(_project_hosts()):
        if not any(h == a or h.endswith("." + a) for a in allowed):
            missing.append(h)
    assert not missing, f"хосты не в whitelist: {missing}"


def test_allowed_hosts_structure():
    """ALLOWED_HOSTS — кортеж кортежей (host, why) с валидными host."""
    assert isinstance(sup.ALLOWED_HOSTS, tuple)
    for entry in sup.ALLOWED_HOSTS:
        assert isinstance(entry, tuple) and len(entry) == 2
        host, why = entry
        assert isinstance(host, str) and isinstance(why, str)
        assert host and why
        assert re.fullmatch(r"[a-z0-9.:-]+", host, re.IGNORECASE), host


def test_core_hosts_present():
    """Критические хосты присутствуют."""
    allowed = {h.lower() for h, _ in sup.ALLOWED_HOSTS}
    for core in ("127.0.0.1", "localhost", "api.z.ai", "open.bigmodel.cn",
                 "openrouter.ai", "api.groq.com", "huggingface.co",
                 "duckduckgo.com", "grab3d.com"):
        assert core in allowed, f"отсутствует критический хост: {core}"


def test_get_allowed_hosts_includes_new():
    """get_allowed_hosts() видит новые v0.36.3-хосты."""
    allowed = {h.lower() for h, _ in sup.get_allowed_hosts()}
    for host in ("grab3d.com", "z.ai", "console.groq.com", "www.w3.org"):
        assert host in allowed, f"get_allowed_hosts не видит {host}"
