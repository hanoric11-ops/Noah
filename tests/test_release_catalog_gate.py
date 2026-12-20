from scripts import prepare_release as release


def test_catalog_validation_rejects_invalid_and_missing_skills(tmp_path, monkeypatch):
    root = tmp_path / 'docs' / 'skills'
    folder = root / 'example'
    folder.mkdir(parents=True)
    (root / 'MANIFEST.md').write_text('- **example**\n- **missing**\n', encoding='utf-8')
    (folder / 'SKILL.md').write_text('---\nname: other\n---\nbody', encoding='utf-8')
    monkeypatch.setattr(release, 'ROOT', tmp_path)
    summary = release._skills_summary()
    assert summary['count'] == 1
    assert any('missing' in e for e in summary['errors'])
    assert sum('example' in e for e in summary['errors']) == 2


def test_action_import_failure_blocks_pack(monkeypatch):
    import noah.actions as actions

    def fail():
        raise ImportError('test action module missing')

    monkeypatch.setattr(actions, '_ensure_builtin_actions', fail)
    monkeypatch.setattr(release, '_check_tree', lambda: [])
    monkeypatch.setattr(release, '_pyflakes_check', lambda: [])
    monkeypatch.setattr(release, 'pack_portable_release', lambda: (_ for _ in ()).throw(AssertionError('must not pack')))
    assert release.main(['--pack']) == 1
