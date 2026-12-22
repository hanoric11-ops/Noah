from scripts.annotate_aurora_smoke import annotations


def test_aurora_ci_annotation_reports_only_test_id_and_source_line(tmp_path):
    report = tmp_path / "smoke.xml"
    report.write_text('''<testsuites><testsuite>
    <testcase name="test_aurora_restores[tray]"><failure message="machine detail">
    tests/test_panel_smoke.py:99: AssertionError: C:\\Users\\private
    </failure></testcase>
    <testcase name="private runner"><error>details</error></testcase>
    </testsuite></testsuites>''', encoding="utf-8")
    assert annotations(report) == [
        "::error file=tests/test_panel_smoke.py,line=99::Windows UI smoke failed: test_aurora_restores[tray]",
        "::error file=tests/test_panel_smoke.py::Windows UI smoke failed: collection or setup",
    ]


def test_missing_report_has_generic_annotation(tmp_path):
    assert annotations(tmp_path / "missing.xml") == [
        "::error::Windows UI smoke did not produce a readable test report."
    ]
