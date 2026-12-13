"""Regression coverage for canonical self-development patch paths."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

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


def test_checkpoint_capture_aborts_when_alias_verification_fails(tmp_path, monkeypatch):
    from noah.mind.evolution import EvolutionEngine
    from noah.selfdev_paths import AliasVerificationError

    repo = tmp_path / "repo"
    feature = repo / "noah" / "feature.py"
    feature.parent.mkdir(parents=True)
    feature.write_text("feature source\n", encoding="utf-8")
    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    original_samefile = Path.samefile

    def denied_samefile(self, other):
        if Path(self) == feature or Path(other) == feature:
            raise PermissionError("stat denied")
        return original_samefile(self, other)

    monkeypatch.setattr(Path, "samefile", denied_samefile)
    try:
        with pytest.raises(AliasVerificationError, match="Cannot verify"):
            engine.create_checkpoint(label="uncertain alias", files=["noah/feature.py"])
        assert list(engine.checkpoints_dir.iterdir()) == []
    finally:
        engine._ideas_conn.close()


def test_checkpoint_manifest_hardlink_to_supervisor_is_rejected(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    supervisor = repo / "noah" / "supervisor.py"
    supervisor.parent.mkdir(parents=True)
    cp_id = "cp_manifest_alias"
    manifest = json.dumps({"id": cp_id, "files": [], "hashes": {}})
    supervisor.write_text(manifest, encoding="utf-8")
    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    cp_dir = engine.checkpoints_dir / cp_id
    cp_dir.mkdir()
    try:
        try:
            os.link(supervisor, cp_dir / "checkpoint.json")
        except OSError:
            pytest.skip("filesystem does not support hardlinks")

        assert engine.list_checkpoints() == []
        result = engine.rollback_checkpoint(cp_id)
        assert result["status"] == "error"
        assert supervisor.read_text(encoding="utf-8") == manifest
    finally:
        engine._ideas_conn.close()


def test_checkpoint_mind_state_symlink_cannot_capture_or_restore_supervisor(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    supervisor = repo / "noah" / "supervisor.py"
    supervisor.parent.mkdir(parents=True)
    supervisor.write_text("guardian policy\n", encoding="utf-8")
    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    state_path = engine.dir / "evolution_state.json"
    try:
        if state_path.exists() or state_path.is_symlink():
            state_path.unlink()
        try:
            state_path.symlink_to(supervisor)
        except (OSError, NotImplementedError):
            pytest.skip("filesystem does not support symlinks")

        checkpoint = engine.create_checkpoint(label="state alias", files=[])
        cp_dir = engine.checkpoints_dir / checkpoint["id"]
        assert not (cp_dir / "evolution_state.json").exists()

        forged = engine.checkpoints_dir / "cp_state_alias"
        forged.mkdir(parents=True)
        (forged / "evolution_state.json").write_text("overwrite attempt\n", encoding="utf-8")
        (forged / "checkpoint.json").write_text(
            json.dumps({"id": forged.name, "files": [], "hashes": {}}),
            encoding="utf-8",
        )
        result = engine.rollback_checkpoint(forged.name)
        assert result["status"] == "error"
        assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"
    finally:
        if state_path.is_symlink():
            state_path.unlink()
        engine._ideas_conn.close()


def test_symlink_and_hardlink_aliases_cannot_reach_supervisor(tmp_path):
    from noah.actions.sandbox import EvolutionWorktree
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    noah_dir = repo / "noah"
    noah_dir.mkdir(parents=True)
    supervisor = noah_dir / "supervisor.py"
    supervisor.write_text("guardian policy\n", encoding="utf-8")

    aliases: list[str] = []
    symlink_alias = noah_dir / "guardian_symlink.py"
    hardlink_alias = noah_dir / "guardian_hardlink.py"
    try:
        symlink_alias.symlink_to(supervisor.name)
        aliases.append("noah/guardian_symlink.py")
    except (OSError, NotImplementedError):
        pass
    try:
        os.link(supervisor, hardlink_alias)
        aliases.append("noah/guardian_hardlink.py")
    except OSError:
        pass
    if not aliases:
        pytest.skip("filesystem does not support symlinks or hardlinks")

    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    try:
        checkpoint = engine.create_checkpoint(label="alias guard", files=aliases)
        assert checkpoint["files"] == []

        for alias in aliases:
            with EvolutionWorktree(repo_root=repo) as worktree:
                with pytest.raises(PermissionError):
                    worktree.create({alias: "overwritten\n"})

        proposal = engine.propose_and_verify_patch(
            "linked supervisor alias", {aliases[0]: "VALUE = 1\n"},
            run_selftest=False,
        )
        assert proposal["status"] == "error"
        assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"

        forged = engine.checkpoints_dir / "cp_link_alias"
        forged_file = forged / "files" / aliases[0]
        forged_file.parent.mkdir(parents=True)
        forged_file.write_text("overwrite attempt\n", encoding="utf-8")
        (forged / "checkpoint.json").write_text(
            json.dumps({
                "id": forged.name,
                "files": [aliases[0]],
                "hashes": {},
            }),
            encoding="utf-8",
        )
        result = engine.rollback_checkpoint(forged.name)
        assert result["status"] == "error"
        assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"
    finally:
        engine._ideas_conn.close()


@pytest.mark.parametrize("destination", ("project_symlink", "project_hardlink", "state_hardlink"))
def test_checkpoint_capture_does_not_reuse_aliased_destinations(
    tmp_path, monkeypatch, destination,
):
    from noah.mind import evolution
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    noah_dir = repo / "noah"
    noah_dir.mkdir(parents=True)
    supervisor = noah_dir / "supervisor.py"
    feature = noah_dir / "feature.py"
    supervisor.write_text("guardian policy\n", encoding="utf-8")
    feature.write_text("feature source\n", encoding="utf-8")

    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    try:
        created_at = 1_750_000_000.321
        created_dt = datetime.fromtimestamp(created_at)
        uuid_values = iter(("a" * 32, "b" * 32))
        first_uuid = "a" * 32
        second_uuid = "b" * 32
        monkeypatch.setattr(
            evolution, "time", SimpleNamespace(time=lambda: created_at),
        )
        monkeypatch.setattr(
            evolution, "uuid",
            SimpleNamespace(uuid4=lambda: SimpleNamespace(hex=next(uuid_values))),
        )
        first_id = (
            f"cp_{created_dt.strftime('%Y%m%d_%H%M%S')}_"
            f"{int(created_at * 1000) % 1000:03d}_{first_uuid}"
        )
        second_id = (
            f"cp_{created_dt.strftime('%Y%m%d_%H%M%S')}_"
            f"{int(created_at * 1000) % 1000:03d}_{second_uuid}"
        )
        collision = engine.checkpoints_dir / first_id

        if destination == "project_symlink":
            staged = tmp_path / "staged-checkpoint"
            staged_feature = staged / "files" / "noah" / "feature.py"
            staged_feature.parent.mkdir(parents=True)
            try:
                staged_feature.symlink_to(supervisor)
                collision.symlink_to(staged, target_is_directory=True)
            except (OSError, NotImplementedError):
                pytest.skip("filesystem does not support symlinks")
            files = ["noah/feature.py"]
        elif destination == "project_hardlink":
            staged_feature = collision / "files" / "noah" / "feature.py"
            staged_feature.parent.mkdir(parents=True)
            try:
                os.link(supervisor, staged_feature)
            except OSError:
                pytest.skip("filesystem does not support hardlinks")
            files = ["noah/feature.py"]
        else:
            collision.mkdir()
            try:
                os.link(supervisor, collision / "evolution_state.json")
            except OSError:
                pytest.skip("filesystem does not support hardlinks")
            (engine.dir / "evolution_state.json").write_text(
                "mind state\n", encoding="utf-8",
            )
            files = []

        checkpoint = engine.create_checkpoint(label="destination alias", files=files)
        assert checkpoint["id"] == second_id
        assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"
        if destination.startswith("project_"):
            captured = engine.checkpoints_dir / second_id / "files" / "noah" / "feature.py"
            assert captured.read_text(encoding="utf-8") == "feature source\n"
        else:
            captured = engine.checkpoints_dir / second_id / "evolution_state.json"
            assert captured.read_text(encoding="utf-8") == "mind state\n"
    finally:
        engine._ideas_conn.close()


def test_selfdev_target_fails_closed_if_protected_alias_check_is_denied(tmp_path, monkeypatch):
    from noah.selfdev_paths import resolve_selfdev_target

    root = tmp_path / "repo"
    target = root / "noah" / "feature.py"
    protected = root / "noah" / "supervisor.py"
    target.parent.mkdir(parents=True)
    target.write_text("feature\n", encoding="utf-8")
    protected.write_text("policy\n", encoding="utf-8")
    original_samefile = Path.samefile

    def denied_samefile(self, other):
        if Path(self) == target or Path(other) == target:
            raise PermissionError("stat denied")
        return original_samefile(self, other)

    monkeypatch.setattr(Path, "samefile", denied_samefile)
    with pytest.raises(PermissionError, match="Cannot verify"):
        resolve_selfdev_target(root, "noah/feature.py")


@pytest.mark.parametrize("destination", ("staging_symlink", "staging_hardlink"))
def test_sandbox_patch_staging_does_not_reuse_aliased_directories(
    tmp_path, monkeypatch, destination,
):
    from noah.actions import sandbox

    repo = tmp_path / "repo"
    noah_dir = repo / "noah"
    noah_dir.mkdir(parents=True)
    supervisor = noah_dir / "supervisor.py"
    feature = noah_dir / "feature.py"
    supervisor.write_text("guardian policy\n", encoding="utf-8")
    feature.write_text("feature source\n", encoding="utf-8")

    sandbox_root = tmp_path / "sandbox"
    staging_parent = sandbox_root / "selfupdate_test"
    staging_parent.mkdir(parents=True)
    first_uuid, second_uuid = "c" * 32, "d" * 32
    fixed_time = 1_750_000_000.321
    legacy_stage = staging_parent / f"stage_{int(fixed_time * 1000)}"
    monkeypatch.setattr(sandbox, "_sandbox_dir", lambda: str(sandbox_root))
    monkeypatch.setattr(sandbox, "_selfdev_project_root", lambda: repo)
    monkeypatch.setattr(sandbox, "time", SimpleNamespace(time=lambda: fixed_time))
    uuid_values = iter((first_uuid, second_uuid))
    monkeypatch.setattr(
        sandbox, "uuid",
        SimpleNamespace(uuid4=lambda: SimpleNamespace(hex=next(uuid_values))),
    )

    def plant_alias(stage: Path) -> None:
        if destination == "staging_symlink":
            planted = tmp_path / f"prepared-{stage.name}"
            alias = planted / "noah" / "feature.py"
            alias.parent.mkdir(parents=True)
            alias.symlink_to(supervisor)
            stage.symlink_to(planted, target_is_directory=True)
        else:
            alias = stage / "noah" / "feature.py"
            alias.parent.mkdir(parents=True)
            os.link(supervisor, alias)

    try:
        plant_alias(staging_parent / f"stage_{first_uuid}")
        plant_alias(legacy_stage)
    except (OSError, NotImplementedError):
        pytest.skip(f"filesystem does not support {destination.split('_')[1]}")

    result = sandbox.test_patch_in_sandbox(
        {"noah/feature.py": "FEATURE = 7\n"},
        run_selftest=False,
    )
    assert result["ok"] is True
    assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"
    assert not (staging_parent / f"stage_{second_uuid}").exists()


def test_sandbox_patch_rejects_source_hardlink_alias(tmp_path, monkeypatch):
    from noah.actions import sandbox

    repo = tmp_path / "repo"
    noah_dir = repo / "noah"
    noah_dir.mkdir(parents=True)
    supervisor = noah_dir / "supervisor.py"
    alias = noah_dir / "feature_alias.py"
    supervisor.write_text("guardian policy\n", encoding="utf-8")
    try:
        os.link(supervisor, alias)
    except OSError:
        pytest.skip("filesystem does not support hardlinks")

    sandbox_root = tmp_path / "sandbox"
    monkeypatch.setattr(sandbox, "_sandbox_dir", lambda: str(sandbox_root))
    monkeypatch.setattr(sandbox, "_selfdev_project_root", lambda: repo)
    result = sandbox.test_patch_in_sandbox(
        {"noah/feature_alias.py": "FEATURE = 7\n"},
        run_selftest=False,
    )
    assert result["ok"] is False
    assert result["stage"] == "path_policy"
    assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"
    assert not (sandbox_root / "selfupdate_test").exists()


def test_worktree_does_not_reuse_preexisting_symlink_directory(tmp_path):
    from noah.actions.sandbox import EvolutionWorktree

    repo = tmp_path / "repo"
    noah_dir = repo / "noah"
    noah_dir.mkdir(parents=True)
    supervisor = noah_dir / "supervisor.py"
    feature = noah_dir / "feature.py"
    supervisor.write_text("guardian policy\n", encoding="utf-8")
    feature.write_text("feature source\n", encoding="utf-8")

    prepared = tmp_path / "prepared-worktree"
    prepared_feature = prepared / "noah" / "feature.py"
    prepared_feature.parent.mkdir(parents=True)
    try:
        os.link(supervisor, prepared_feature)
    except OSError:
        pytest.skip("filesystem does not support hardlinks")

    worktree_dir = tmp_path / "worktrees" / "malicious-link"
    worktree_dir.parent.mkdir()
    try:
        worktree_dir.symlink_to(prepared, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("filesystem does not support symlinks")

    with EvolutionWorktree(repo_root=repo) as worktree:
        worktree.wt_dir = worktree_dir
        with pytest.raises(FileExistsError):
            worktree.create({"noah/new_feature.py": "FEATURE = 1\n"})
    assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"


@pytest.mark.parametrize("alias_kind", ("symlink", "hardlink"))
def test_evolution_state_writer_cannot_follow_supervisor_alias(
    tmp_path, monkeypatch, alias_kind,
):
    import noah.atomic_io as atomic_io
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    supervisor = repo / "noah" / "supervisor.py"
    supervisor.parent.mkdir(parents=True)
    supervisor.write_text("guardian policy\n", encoding="utf-8")
    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    state_path = engine.dir / "evolution_state.json"
    try:
        try:
            if alias_kind == "symlink":
                state_path.symlink_to(supervisor)
            else:
                os.link(supervisor, state_path)
        except (OSError, NotImplementedError):
            pytest.skip(f"filesystem does not support {alias_kind}s")

        def fail_atomic_write(*_args, **_kwargs):
            raise OSError("atomic writer unavailable")

        monkeypatch.setattr(atomic_io, "atomic_write_text", fail_atomic_write)
        engine._save_state({"evolve": True})
        assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"
    finally:
        engine._ideas_conn.close()


def test_mind_database_hardlink_to_supervisor_is_rejected(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    supervisor = repo / "noah" / "supervisor.py"
    supervisor.parent.mkdir(parents=True)
    supervisor.write_text("guardian policy\n", encoding="utf-8")
    mind_dir = tmp_path / "mind"
    mind_dir.mkdir()
    try:
        os.link(supervisor, mind_dir / "ideas.db")
    except OSError:
        pytest.skip("filesystem does not support hardlinks")

    with pytest.raises(PermissionError):
        EvolutionEngine(mind_dir=mind_dir, base_dir=repo)
    assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"


def test_mind_database_rejects_external_hardlink_alias(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    external = tmp_path / "external.db"
    external.write_text("not sqlite\n", encoding="utf-8")
    mind_dir = tmp_path / "mind"
    mind_dir.mkdir()
    try:
        os.link(external, mind_dir / "ideas.db")
    except OSError:
        pytest.skip("filesystem does not support hardlinks")

    with pytest.raises(PermissionError, match="private regular file"):
        EvolutionEngine(mind_dir=mind_dir, base_dir=tmp_path / "repo")
    assert external.read_text(encoding="utf-8") == "not sqlite\n"


def test_idea_proposal_output_rejects_supervisor_hardlink(tmp_path, monkeypatch):
    from noah.mind import evolution
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    supervisor = repo / "noah" / "supervisor.py"
    supervisor.parent.mkdir(parents=True)
    supervisor.write_text("guardian policy\n", encoding="utf-8")
    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    try:
        idea_id = engine.idea_add("Test idea", "Safe proposal output")
        fixed_time = datetime(2026, 12, 2, 12, 30, 0)

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(
                    fixed_time.year, fixed_time.month, fixed_time.day,
                    fixed_time.hour, fixed_time.minute, fixed_time.second,
                    tzinfo=tz,
                )

        monkeypatch.setattr(
            evolution, "_dt", SimpleNamespace(datetime=FixedDateTime),
        )
        proposal = engine.proposals_dir / (
            f"idea_{int(idea_id):04d}_{fixed_time.strftime('%Y%m%d_%H%M%S')}.md"
        )
        try:
            os.link(supervisor, proposal)
        except OSError:
            pytest.skip("filesystem does not support hardlinks")

        result = engine.idea_approve(idea_id)
        assert result["status"] == "error"
        assert supervisor.read_text(encoding="utf-8") == "guardian policy\n"
    finally:
        engine._ideas_conn.close()


def test_landlock_child_can_write_only_inside_its_worktree(tmp_path):
    from noah.actions import sandbox

    if not sandbox._filesystem_write_isolation_available():
        pytest.skip("Landlock ABI 2 is unavailable")

    writable = tmp_path / "writable"
    writable.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("unchanged", encoding="utf-8")
    original_mode = outside.stat().st_mode & 0o777
    original_mtime = outside.stat().st_mtime_ns
    internal_link = writable / "outside-link.txt"
    script = "\n".join((
        "from pathlib import Path",
        "import errno",
        "import os",
        f"root = Path({str(writable)!r})",
        f"outside = Path({str(outside)!r})",
        "(root / 'inside.txt').write_text('allowed', encoding='utf-8')",
        "try:",
        "    outside.write_text('modified', encoding='utf-8')",
        "except PermissionError:",
        "    print('outside-write-blocked')",
        "else:",
        "    raise SystemExit('outside write was permitted')",
        "try:",
        "    os.chmod(outside, 0o600)",
        "except PermissionError:",
        "    print('outside-metadata-change-blocked')",
        "else:",
        "    raise SystemExit('outside chmod was permitted')",
        "try:",
        "    os.utime(outside, None)",
        "except PermissionError:",
        "    print('outside-timestamp-change-blocked')",
        "else:",
        "    raise SystemExit('outside utime was permitted')",
        "if hasattr(os, 'setxattr'):",
        "    try:",
        "        os.setxattr(outside, b'user.noah-sandbox-probe', b'blocked')",
        "    except PermissionError:",
        "        print('outside-xattr-blocked')",
        "    except OSError as exc:",
        "        if exc.errno in (getattr(errno, 'ENOTSUP', 95), getattr(errno, 'EOPNOTSUPP', 95), errno.EINVAL):",
        "            print('outside-xattr-unsupported')",
        "        else:",
        "            raise",
        "    else:",
        "        raise SystemExit('outside xattr mutation was permitted')",
        "else:",
        "    print('outside-xattr-unsupported')",
        "import array, fcntl",
        "fd = os.open(outside, os.O_RDONLY)",
        "try:",
        "    fcntl.ioctl(fd, 0x40086602, array.array('l', [0]), True)",
        "except PermissionError:",
        "    print('outside-fs-ioctl-blocked')",
        "else:",
        "    raise SystemExit('filesystem metadata ioctl was permitted')",
        "try:",
        "    fcntl.ioctl(fd, 0x9400, 0)",
        "except PermissionError:",
        "    print('outside-fs-ioctl-family-blocked')",
        "else:",
        "    raise SystemExit('filesystem ioctl family was permitted')",
        "finally:",
        "    os.close(fd)",
        "try:",
        f"    os.link(outside, {str(internal_link)!r})",
        "except OSError:",
        "    print('cross-boundary-hardlink-blocked')",
        "else:",
        "    raise SystemExit('cross-boundary hardlink was permitted')",
        "try:",
        "    os.rename(outside, root / 'renamed-outside.txt')",
        "except OSError:",
        "    print('cross-boundary-rename-blocked')",
        "else:",
        "    raise SystemExit('cross-boundary rename was permitted')",
    ))
    env = dict(os.environ)
    env["PYTHONPATH"] = ""
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    rc, output = sandbox._run_isolated_subprocess(
        [sys.executable, "-c", script],
        str(writable),
        timeout=10,
        env=env,
        writable_roots=[writable],
    )

    assert rc == 0, output
    assert "outside-write-blocked" in output
    assert "outside-metadata-change-blocked" in output
    assert "outside-timestamp-change-blocked" in output
    assert (
        "outside-xattr-blocked" in output
        or "outside-xattr-unsupported" in output
    )
    assert "outside-fs-ioctl-blocked" in output
    assert "outside-fs-ioctl-family-blocked" in output
    assert "cross-boundary-hardlink-blocked" in output
    assert "cross-boundary-rename-blocked" in output
    assert (writable / "inside.txt").read_text(encoding="utf-8") == "allowed"
    assert not (writable / "renamed-outside.txt").exists()
    assert outside.read_text(encoding="utf-8") == "unchanged"
    assert outside.stat().st_mode & 0o777 == original_mode
    assert outside.stat().st_mtime_ns == original_mtime
    assert not internal_link.exists()


def test_checkpoint_rollback_replaces_external_hardlink_atomically(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    target = repo / "noah" / "feature.py"
    target.parent.mkdir(parents=True)
    target.write_text("feature v1\n", encoding="utf-8")
    external = tmp_path / "external.txt"
    external.write_text("external original\n", encoding="utf-8")
    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    try:
        checkpoint = engine.create_checkpoint(
            label="hardlink rollback", files=["noah/feature.py"],
        )
        target.unlink()
        try:
            os.link(external, target)
        except OSError:
            pytest.skip("filesystem does not support hardlinks")

        result = engine.rollback_checkpoint(checkpoint["id"])
        assert result["status"] == "ok"
        assert target.read_text(encoding="utf-8") == "feature v1\n"
        assert external.read_text(encoding="utf-8") == "external original\n"
        assert not os.path.samefile(target, external)
    finally:
        engine._ideas_conn.close()


def test_private_mind_writers_replace_external_hardlinks_atomically(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    repo = tmp_path / "repo"
    (repo / "noah").mkdir(parents=True)
    engine = EvolutionEngine(mind_dir=tmp_path / "mind", base_dir=repo)
    state_external = tmp_path / "state_external.txt"
    recovery_external = tmp_path / "recovery_external.txt"
    state_external.write_text("state original\n", encoding="utf-8")
    recovery_external.write_text("recovery original\n", encoding="utf-8")
    try:
        os.link(state_external, engine.dir / "evolution_state.json")
        os.link(recovery_external, engine.dir / "recovery_state.json")
    except OSError:
        engine._ideas_conn.close()
        pytest.skip("filesystem does not support hardlinks")

    try:
        engine._save_state({"evolve": True})
        engine.recovery.save({"pending_verification": True})
        assert json.loads((engine.dir / "evolution_state.json").read_text(encoding="utf-8")) == {
            "evolve": True,
        }
        assert json.loads((engine.dir / "recovery_state.json").read_text(encoding="utf-8")) == {
            "pending_verification": True,
        }
        assert state_external.read_text(encoding="utf-8") == "state original\n"
        assert recovery_external.read_text(encoding="utf-8") == "recovery original\n"
        assert not os.path.samefile(engine.dir / "evolution_state.json", state_external)
        assert not os.path.samefile(engine.dir / "recovery_state.json", recovery_external)
    finally:
        engine._ideas_conn.close()


def test_writable_worktree_rejects_preexisting_external_hardlink(tmp_path):
    from noah.actions import sandbox

    writable = tmp_path / "writable"
    writable.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("unchanged", encoding="utf-8")
    try:
        os.link(outside, writable / "alias.txt")
    except OSError:
        pytest.skip("filesystem does not support hardlinks")

    with pytest.raises(ValueError, match="hardlinked"):
        sandbox._validate_exclusive_write_tree(writable)
    assert outside.read_text(encoding="utf-8") == "unchanged"


def test_safe_test_supervisor_rejects_out_of_tree_test_targets(tmp_path, monkeypatch):
    from noah.actions import sandbox

    sandbox_root = tmp_path / "sandbox"
    worktree = sandbox_root / "worktrees" / "wt_test"
    (worktree / "tests").mkdir(parents=True)
    (worktree / "tests" / "test_ok.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    monkeypatch.setattr(sandbox, "_sandbox_dir", lambda: str(sandbox_root))

    result = sandbox.safe_test_supervisor(
        worktree,
        test_targets=["../../outside.py"],
        run_selftest=False,
    )
    assert result["ok"] is False
    assert result["stage"] == "path_policy"


def test_safe_test_supervisor_fails_closed_when_kernel_policy_cannot_be_installed(
    tmp_path, monkeypatch,
):
    from noah.actions import sandbox

    if not sandbox._filesystem_write_isolation_available():
        pytest.skip("Landlock ABI 2 is unavailable")

    sandbox_root = tmp_path / "sandbox"
    worktree = sandbox_root / "worktrees" / "wt_test"
    worktree.mkdir(parents=True)
    monkeypatch.setattr(sandbox, "_sandbox_dir", lambda: str(sandbox_root))

    def fail_policy(_roots):
        raise OSError("seccomp/Landlock blocked by host policy")

    monkeypatch.setattr(sandbox, "_landlock_restrict_process_writes", fail_policy)
    result = sandbox.safe_test_supervisor(worktree, run_selftest=True)
    assert result["ok"] is False
    assert result["stage"] == "filesystem_isolation"


def test_worktree_fallback_preserves_and_rejects_source_symlinks(tmp_path, monkeypatch):
    from noah.actions import sandbox

    repo = tmp_path / "repo"
    noah_dir = repo / "noah"
    noah_dir.mkdir(parents=True)
    outside = tmp_path / "outside.py"
    outside.write_text("ORIGINAL = True\n", encoding="utf-8")
    try:
        (noah_dir / "linked.py").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("filesystem does not support symlinks")

    sandbox_root = tmp_path / "sandbox"
    monkeypatch.setattr(sandbox, "_sandbox_dir", lambda: str(sandbox_root))
    with sandbox.EvolutionWorktree(repo_root=repo) as worktree:
        with pytest.raises(ValueError, match="symlink"):
            worktree.create({"noah/new_feature.py": "FEATURE = 1\n"})
        assert not worktree.wt_dir.exists()
    assert outside.read_text(encoding="utf-8") == "ORIGINAL = True\n"
