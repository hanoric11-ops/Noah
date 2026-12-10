from __future__ import annotations

import json


def test_report_download_uses_unique_directory_and_preserves_existing_files(tmp_path, monkeypatch):
    from scripts.windows_visual_bench import fetch_ci_reports

    root = tmp_path / "reports"
    existing = root / "run-42-attempt-2"
    existing.mkdir(parents=True)
    keep_file = existing / "keep.txt"
    keep_file.write_text("do not delete", encoding="utf-8")
    calls = []
    monkeypatch.setattr(
        fetch_ci_reports,
        "_gh",
        lambda args, cwd=fetch_ci_reports.ROOT: calls.append((args, cwd)) or "",
    )

    output = fetch_ci_reports.fetch_reports(
        run={
            "databaseId": 42,
            "number": 7,
            "attempt": 2,
            "headBranch": "qa",
            "createdAt": "2026-12-02T00:00:00Z",
            "conclusion": "success",
            "url": "https://github.com/example/repo/actions/runs/42",
        },
        workflow="hardware-verify.yml",
        output_root=root,
    )

    assert output == root / "run-42-attempt-2-1"
    assert keep_file.read_text(encoding="utf-8") == "do not delete"
    metadata = json.loads((output / "run.json").read_text(encoding="utf-8"))
    assert metadata["run_id"] == 42
    assert metadata["artifact_name"] == "noah-hardware-verify-7"
    assert calls == [([
        "run", "download", "42", "--name", "noah-hardware-verify-7", "--dir", str(output),
    ], fetch_ci_reports.ROOT)]


def test_latest_report_selection_uses_most_recent_completed_run(monkeypatch):
    from scripts.windows_visual_bench import fetch_ci_reports

    monkeypatch.setattr(
        fetch_ci_reports,
        "_gh",
        lambda *_args, **_kwargs: json.dumps([
            {"databaseId": 1, "status": "completed", "createdAt": "2026-11-30T00:00:00Z"},
            {"databaseId": 2, "status": "in_progress", "createdAt": "2026-12-02T00:00:00Z"},
            {"databaseId": 3, "status": "completed", "createdAt": "2026-12-01T00:00:00Z"},
        ]),
    )
    assert fetch_ci_reports._latest_run("hardware-verify.yml")["databaseId"] == 3
