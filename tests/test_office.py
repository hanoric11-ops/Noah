"""Тесты офис-действий Ноя (Word/Excel/PowerPoint/PDF).

Проверяем:
- действия зарегистрированы с правильными уровнями риска;
- office_status показывает доступность библиотек;
- docx create + read;
- xlsx create + read;
- pptx create;
- pdf read (создаём PDF через pypdf-writer минимально);
- честный пропуск без библиотек (честный отчёт, не падение).
"""
import os
import sys
import types

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    sys.modules["requests"] = req

import noah.actions as A  # noqa: E402
from noah.actions import execute  # noqa: E402


def test_office_actions_registered():
    for n in ("office_status", "office_docx_read", "office_docx_create",
              "office_xlsx_read", "office_xlsx_create", "office_pptx_create",
              "office_pdf_read"):
        assert n in A.REGISTRY, f"не зарегистрировано {n}"


def test_office_risk_levels():
    for n in ("office_status", "office_docx_read", "office_xlsx_read",
              "office_pdf_read"):
        assert A.REGISTRY[n].risk_for({}) == "safe", n
    for n in ("office_docx_create", "office_xlsx_create", "office_pptx_create"):
        assert A.REGISTRY[n].risk_for({}) == "confirm", n


def test_office_status(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office_status", {})
    assert "Office-действия" in out
    # библиотеки установлены в test-venv — показываются как ✅/❌
    assert "docx" in out or "python-docx" in out


def test_docx_create_and_read(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office_docx_create", {"path": "тест.docx", "title": "Заголовок",
                                         "content": "Первый параграф\nВторой"})
    assert "готов" in out
    p = os.path.join(str(tmp_path), "office", "тест.docx")
    assert os.path.isfile(p)
    out = execute("office_docx_read", {"path": p})
    assert "Заголовок" in out and "Первый параграф" in out


def test_xlsx_create_and_read(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office_xlsx_create", {"path": "таблица.xlsx", "title": "Счет",
                                         "content": "Менеджер|Сумма\nАня|100\nБорис|250"})
    assert "готова" in out
    p = os.path.join(str(tmp_path), "office", "таблица.xlsx")
    assert os.path.isfile(p)
    out = execute("office_xlsx_read", {"path": p})
    assert "Аня" in out and "100" in out


def test_pptx_create(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office_pptx_create", {"path": "презентация.pptx", "title": "Слайд 1",
                                         "content": "Заголовок\nПодзаголовок"})
    assert "готова" in out
    assert os.path.isfile(os.path.join(str(tmp_path), "office", "презентация.pptx"))


def test_pdf_read(tmp_path):
    """Создаём PDF через pypdf — проверяем чтение."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    # минимальный PDF с текстом — через reportlab нет, pypdf не пишет текст.
    # Создаём через pypdf's PdfWriter (пустой) и проверяем корректный отчёт
    # о чтении (без паники).
    import pypdf
    os.makedirs(os.path.join(str(tmp_path), "office"), exist_ok=True)
    p = os.path.join(str(tmp_path), "office", "test.pdf")
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with open(p, "wb") as f:
        writer.write(f)
    out = execute("office_pdf_read", {"path": p})
    assert "Office (pdf)" in out


def test_office_missing_file_is_honest(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office_docx_read", {"path": "нет_таки.docx"})
    assert "не найден" in out
    out = execute("office_pdf_read", {"path": "нет_таки.pdf"})
    assert "не найден" in out


def test_office_without_libs_skips_honestly(tmp_path, monkeypatch):
    """Без библиотек — честный пропуск с инструкцией."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    import noah.actions.office as off
    monkeypatch.setattr(off, "_have", lambda m: False)
    out = execute("office_docx_read", {"path": "x.docx"})
    assert "pip install" in out
    out = execute("office_status", {})
    assert "отсутствуют" in out
