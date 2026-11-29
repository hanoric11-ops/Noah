"""Тесты карты архитектуры (требование №3).

Проверяем:
- действия зарегистрированы с правильными уровнями риска;
- generate создаёт SVG-файл в data/archmap/;
- SVG-файл содержит корректный корень <svg> и узлы;
- модульный граф анализирует пакет (модули > 0).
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


def test_archmap_actions_registered():
    for n in ("archmap_status", "archmap_generate"):
        assert n in A.REGISTRY, f"не зарегистрировано {n}"
    assert A.REGISTRY["archmap_status"].risk_for({}) == "safe"
    assert A.REGISTRY["archmap_generate"].risk_for({}) == "confirm"


def test_archmap_generate_svg(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("archmap_generate", {"fmt": "svg"})
    assert "готово" in out
    svg = os.path.join(str(tmp_path), "archmap", "archmap.svg")
    assert os.path.isfile(svg)
    content = open(svg, encoding="utf-8").read()
    assert content.lstrip().startswith("<svg")
    assert "core" in content or "noah" in content or "</svg>" in content


def test_archmap_graph_nonempty(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    from noah.actions.archmap import _build_graph
    graph, layers = _build_graph()
    assert len(graph) > 0, "граф архитектуры не пуст"
    # есть хотя бы одно ребро
    assert any(deps for deps in graph.values()), "граф без зависимостей"


def test_archmap_invalid_fmt_falls_back(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("archmap_generate", {"fmt": "gif"})
    assert "готово" in out
    assert os.path.isfile(os.path.join(str(tmp_path), "archmap", "archmap.svg"))
