"""Валидация навыков SKILL.md (требование №4): frontmatter + чистота текста.

Проверяем все 210 навыков в docs/skills/:
- есть frontmatter с name + description;
- name совпадает с именем папки, нижний регистр, цифры/дефисы, <=64;
- description не длиннее 1024;
- в телах нет чужих алфавитов (CJK и т.п.) — опечатки не проскочат.
"""
import os
import re
from pathlib import Path

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "skills")
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
CJK_RE = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


def _skill_files():
    out = []
    for d in sorted(os.listdir(ROOT)):
        sk = os.path.join(ROOT, d, "SKILL.md")
        if os.path.isfile(sk):
            out.append((d, sk))
    return out


def test_skills_frontmatter_valid():
    skills = _skill_files()
    assert len(skills) >= 165, f"навыков меньше 165: {len(skills)}"
    problems = []
    for folder, path in skills:
        text = open(path, encoding="utf-8").read()
        if not text.startswith("---"):
            problems.append(f"{folder}: нет frontmatter")
            continue
        m = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
        if not m:
            problems.append(f"{folder}: несбалансированный frontmatter")
            continue
        fm = m.group(1)
        name = desc = None
        for line in fm.splitlines():
            if line.startswith("name:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("description:"):
                desc = line.split(":", 1)[1].strip()
        if not name:
            problems.append(f"{folder}: нет name")
        elif name != folder:
            problems.append(f"{folder}: name '{name}' != folder")
        elif len(name) > 64 or not NAME_RE.match(name):
            problems.append(f"{folder}: невалидный name '{name}'")
        if not desc:
            problems.append(f"{folder}: нет description")
        elif len(desc) > 1024:
            problems.append(f"{folder}: description длиннее 1024")
    assert not problems, "невалидные навыки:\n" + "\n".join(problems)


def test_skills_no_foreign_scripts():
    problems = []
    for folder, path in _skill_files():
        text = open(path, encoding="utf-8").read()
        for m in CJK_RE.finditer(text):
            problems.append(f"{folder}: строка {text[:m.start()].count(chr(10))+1} "
                            f"— '{m.group()}'")
    assert not problems, "чужие алфавиты в навыках:\n" + "\n".join(problems)


def test_skills_manifest_consistent():
    """Требование №4 (финал): MANIFEST.md совпадает с реальным каталогом."""
    import os
    import re as _re
    manifest = open(os.path.join(ROOT, "MANIFEST.md"), encoding="utf-8").read()
    mnames = _re.findall(r"^- \*\*([a-z0-9\-]+)\*\*", manifest, _re.M)
    actual = {d for d, _ in _skill_files()}
    assert set(mnames) == actual, (
        f"MANIFEST не совпадает: нет {sorted(actual - set(mnames))[:5]}, "
        f"лишние {sorted(set(mnames) - actual)[:5]}")
    assert len(mnames) >= 165


def test_ru_keywords_no_duplicates():
    """v0.35.0 (чекап): в _RU_KEYWORDS не должно быть дублирующих ключей.

    Duplicate keys в dict-literal тайно перекрывали earlier значения
    (последнее побеждало) — триггеры навыков терялись.
    """
    import ast
    src = Path(__file__).resolve().parent.parent.joinpath(
        "noah/skills.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    dicts = [n for n in ast.walk(tree)
             if (isinstance(n, ast.Assign) and any(
                 isinstance(t, ast.Name) and t.id == "_RU_KEYWORDS"
                 for t in n.targets))
             or (isinstance(n, ast.AnnAssign)
                 and isinstance(n.target, ast.Name)
                 and n.target.id == "_RU_KEYWORDS")]
    assert dicts, "не найден _RU_KEYWORDS"
    d = ast.literal_eval(dicts[0].value)
    keys = list(d.keys())
    assert len(keys) == len(set(keys)), "дублирующие ключи в _RU_KEYWORDS"


def test_ru_keywords_skill_ids_exist():
    """Все ID навыков в _RU_KEYWORDS — реально существуют."""
    import noah.skills as sk
    from noah.skills import SkillRegistry
    reg = SkillRegistry()
    known = {s["name"] for s in reg.list_skills()}
    unknown = []
    for kw, nlist in sk._RU_KEYWORDS.items():
        for n in nlist:
            if n not in known:
                unknown.append((kw, n))
    assert not unknown, f"несуществующие ID навыков: {unknown[:10]}"
