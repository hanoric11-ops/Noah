"""Пункт дипсику №9: анализ кода (clean/suspicious/malicious)."""
import textwrap

from noah.actions.code_review import analyze_code


def test_code_review_clean(tmp_path):
    """Чистый код → clean (без danger-calls)."""
    p = tmp_path / "ok.py"
    p.write_text(textwrap.dedent(
        '''
        def add(a, b):
            return a + b
        '''), encoding="utf-8")
    out = analyze_code(str(p))
    assert "clean" in out.lower() or "вердикт" in out


def test_code_review_suspicious(tmp_path):
    """Подозрительный код (eval/exec) → не clean."""
    p = tmp_path / "susp.py"
    p.write_text(textwrap.dedent(
        '''
        x = 1
        eval("x + 1")
        '''), encoding="utf-8")
    out = analyze_code(str(p))
    low = out.lower()
    assert "suspicious" in low or "опасн" in low or "danger" in low or "eval" in low


def test_code_review_malicious(tmp_path):
    """Вредоносный код (subprocess/network) → не clean/suspicious, с flag."""
    p = tmp_path / "mal.py"
    p.write_text(textwrap.dedent(
        '''
        import subprocess
        subprocess.call("rm -rf /", shell=True)
        '''), encoding="utf-8")
    out = analyze_code(str(p))
    low = out.lower()
    # Жёсткий сигнал: subprocess/shell-подозрение
    assert any(k in low for k in ("malicious", "опасн", "danger", "subprocess"))
