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


def test_full_suite_annotations_omit_parameters_machine_details_and_passes(tmp_path):
    from scripts.annotate_aurora_smoke import suite_annotations

    report = tmp_path / "suite.xml"
    report.write_text('''<testsuites><testsuite>
    <testcase classname="tests.test_panel_smoke" name="test_passes"/>
    <testcase classname="tests.test_panel_smoke.TestChat" name="test_chat[private]">
    <failure message="private">tests\\test_panel_smoke.py:135: AssertionError: machine details</failure></testcase>
    <testcase classname="tests.test_panel_smoke" name="test_ui"><error>details</error></testcase>
    </testsuite></testsuites>''', encoding="utf-8")
    assert suite_annotations(report, tmp_path / "log.txt") == [
        "::error file=tests/test_panel_smoke.py,line=135::Full pytest suite failed: test_chat",
        "::error file=tests/test_panel_smoke.py::Full pytest suite failed: test_ui",
    ]


def test_full_suite_detects_a_timeout_without_revealing_the_stack(tmp_path):
    from scripts.annotate_aurora_smoke import suite_annotations

    log = tmp_path / "log.txt"
    log.write_text('.......Timeout (0:00:45)!\nprivate stack\n', encoding="utf-8")
    assert suite_annotations(tmp_path / "missing.xml", log) == [
        "::error::Full pytest suite timed out before producing a report."
    ]


def test_panel_crash_annotation_reports_only_repository_frame(tmp_path):
    from scripts.annotate_aurora_smoke import suite_annotations

    log = tmp_path / "log.txt"
    log.write_text(r'''tests/test_panel_smoke.py::test_dictation PASSED
Windows fatal exception: access violation
Current thread 0x1234 (most recent call first):
  File "C:\Private\repo\tests\test_panel_smoke.py", line 110 in _open_panel
''', encoding="utf-8")
    assert suite_annotations(tmp_path / "missing.xml", log) == [
        "::error file=tests/test_panel_smoke.py::Panel run exited unsuccessfully; last case logged: test_dictation.",
        "::error file=tests/test_panel_smoke.py,line=110::First repository frame on the crashed thread.",
    ]
