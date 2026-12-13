"""Regression coverage for canonical self-development patch paths."""
from __future__ import annotations

import json

import pytest

from noah.selfdev_paths import is_protected_selfdev_path, normalise_selfdev_path


def test_path_normalisation_closes_supervisor_aliases():
    assert normalise_selfdev_path("noah//./probe.py") == "noah/probe.py"
    protected = (
        "noah/supervisor.py",
        "noah//./supervisor.py",
        r"noah\.\supervisor.py",
        "NOAH/SUPERVISOR.PY",
        "noah/supervisor_worker.py",
    )
    for candidate in protected:
        assert is_protected_selfdev_path(candidate)
        assert normalise_selfdev_path(candidate).casefold() in {
            "noah/supervisor.py", "noah/supervisor_worker.py",
        }
    for candidate in (
        "../outside.py", "/noah/probe.py", r"C:\noah\probe.py",
        "noah/probe.py:stream", "noah/\x00probe.py",
    ):
        with pytest.raises(ValueError):
            normalise_selfdev_path(candidate)


def test_patch_entrypoints_reject_protected_aliases_before_writing(tmp_path, monkeypatch):
    from noah.actions import sandbox
    from noah.mind.evolution import EvolutionEngine, triad_review

    monkeypatch.setattr(sandbox, "_sandbox_dir", lambda: str(tmp_path / "sandbox"))
    alias = "noah//./supervisor.py"
    result = sandbox.test_patch_in_sandbox({alias: "# forbidden"}, run_selftest=False)
    assert result["ok"] is False
    assert "Надзирателя" in result["error"]
    assert not (tmp_path / "sandbox" / "selfupdate_test").exists()

    with sandbox.EvolutionWorktree(repo_root=tmp_path) as worktree:
        with pytest.raises(PermissionError):
            worktree.create({alias: "# forbidden"})
        with pytest.raises(ValueError):
            worktree.create({"noah/probe.py": "first", "noah//probe.py": "second"})

    assert triad_review({alias: "VALUE = 1\n"})["verdict"] == "block"
    verification = EvolutionEngine.verify_proposal_in_sandbox(
        {alias: "# forbidden"}, run_selftest=False,
    )
    assert verification["ok"] is False
    assert verification["reason"] == "protected_path"

    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=tmp_path)
    try:
        proposal = engine.propose_and_verify_patch(
            "must stay blocked", {alias: "# forbidden"}, run_selftest=False,
        )
        assert proposal["status"] == "blocked"
        assert engine.list_checkpoints() == []
    finally:
        engine._ideas_conn.close()


def test_checkpoint_alias_cannot_restore_supervisor_file(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    target = repo / "noah" / "supervisor.py"
    feature = repo / "noah" / "feature.py"
    target.parent.mkdir(parents=True)
    target.write_text("guardian policy\n", encoding="utf-8")
    feature.write_text("feature v1\n", encoding="utf-8")
    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    try:
        checkpoint = engine.create_checkpoint(
            label="canonical paths", files=[
                "noah/./supervisor.py", "noah/feature.py", "noah//feature.py",
            ],
        )
        assert checkpoint["files"] == ["noah/feature.py"]
        feature.write_text("feature v2\n", encoding="utf-8")
        restored = engine.rollback_checkpoint(checkpoint["id"])
        assert restored["status"] == "ok"
        assert feature.read_text(encoding="utf-8") == "feature v1\n"

        forged = engine.checkpoints_dir / "cp_legacy_alias"
        forged_file = forged / "files" / "noah" / "supervisor.py"
        forged_file.parent.mkdir(parents=True)
        forged_file.write_text("overwrite attempt\n", encoding="utf-8")
        (forged / "checkpoint.json").write_text(
            json.dumps({
                "id": forged.name,
                "files": ["noah/./supervisor.py"],
                "hashes": {},
            }),
            encoding="utf-8",
        )
        result = engine.rollback_checkpoint(forged.name)
        assert result["status"] == "error"
        assert target.read_text(encoding="utf-8") == "guardian policy\n"
    finally:
        engine._ideas_conn.close()


def test_triad_reviews_full_source_without_masking_secret_findings():
    from noah.mind.evolution import triad_review

    source = (
        "def first():\n    return 1\n\n"
        "def second():\n    return 2\n\n"
        "def third():\n    return 3\n"
    )
    review = triad_review({"noah/local_source.py": source})
    assert review["verdict"] == "approve"

    secret = "sk-" + "1234567890abcdef1234567890"
    leaking_source = "API_KEY = " + repr(secret) + "\n"
    blocked = triad_review({"noah/local_secret.py": leaking_source})
    assert blocked["verdict"] == "block"
