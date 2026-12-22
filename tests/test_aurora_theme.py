from noah.ui.theme import ACCENT, BG1, SURFACE_GLASS, make_qss


def test_desktop_sections_share_aurora_surface_and_accent():
    qss = make_qss()
    assert f"QMainWindow {{ background: {BG1}; }}" in qss
    assert f"QFrame#card {{ background: {SURFACE_GLASS};" in qss
    assert f"QGroupBox {{ background: {SURFACE_GLASS};" in qss
    assert "QFrame#auroraComposer QLineEdit" in qss
    assert f"border-color: {ACCENT};" in qss
    assert "@SURFACE_GLASS@" not in qss
    assert "#06b6d4" not in qss and "#0b111d" not in qss
