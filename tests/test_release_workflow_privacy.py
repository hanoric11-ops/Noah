from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1] / '.github' / 'workflows'


def test_build_candidates_are_manual_non_destructive_and_do_not_post_logs_to_commits():
    for target in ('build_exe.yml', 'build_apk.yml'):
        text = (ROOT / target).read_text(encoding='utf-8')
        wf = yaml.load(text, Loader=yaml.BaseLoader)
        assert 'push' not in wf['on'] and 'workflow_dispatch' in wf['on']
        assert wf['permissions']['contents'] == 'read'
        assert 'x-access-token:${GITHUB_TOKEN}@' not in text
        assert 'git fetch --depth 1 origin "$GITHUB_SHA" ||' not in text
        assert 'createCommitComment' not in text
        assert 'release upload' not in text and '--clobber' not in text
        assert 'gh release create' in text and '--draft' in text
    assert 'windows-latest' in (ROOT / 'build_exe.yml').read_text(encoding='utf-8')


def test_standard_checks_do_not_depend_on_a_personal_runner_or_expose_machine_identity():
    for target in ('build_native.yml', 'checkup.yml'):
        text = (ROOT / target).read_text(encoding='utf-8')
        assert 'windows-latest' in text
        assert 'runs-on: self-hosted' not in text and '"os":"self-hosted"' not in text
        assert 'x-access-token:${GITHUB_TOKEN}@' not in text
        assert 'createCommitComment' not in text and 'COMPUTERNAME' not in text
    hardware = yaml.load((ROOT / 'hardware-verify.yml').read_text(), Loader=yaml.BaseLoader)
    inputs = hardware['on']['workflow_dispatch']['inputs']
    assert inputs['upload_reports']['default'] == 'false'
    upload = next(step for job in hardware['jobs'].values() for step in job['steps']
                  if step.get('uses') == './.github/actions/upload-artifact')
    assert 'inputs.upload_reports' in upload['if']


def test_windows_runner_and_local_vm_share_the_installer_smoke():
    text = (ROOT / 'build_exe.yml').read_text(encoding='utf-8')
    script = (ROOT.parents[1] / 'scripts' / 'smoke_windows_installer.ps1').read_text(encoding='utf-8')
    assert 'smoke_windows_installer.ps1' in text
    assert 'existing Noah installation' in script
    assert "@('install', 'reinstall')" in script
    assert 'Previous installer hash mismatch' in script
    assert 'modified or removed smoke user data' in script
    assert "if ($phase -eq 'install' -and -not $Upgrade) { Initialize-UserFixture }" in script
    assert 'Confirm-UserFixture $phase' in script
    assert "Confirm-UserFixture 'Uninstall'" in script
    assert '$info.UseShellExecute = $false' in script
    assert '$proc.WaitForExit($TimeoutSeconds * 1000)' in script
    assert '$killer.WaitForExit(5000)' in script
    assert '--smoke-check --smoke-report' in script and 'SMOKE OK:*' in script
    assert '::notice title=Windows installer smoke::$Phase ($Status)' in script


def test_windows_and_android_drafts_verify_downloaded_manifest_before_gh_release():
    windows = (ROOT / 'build_exe.yml').read_text(encoding='utf-8')
    android = (ROOT / 'build_apk.yml').read_text(encoding='utf-8')
    assert 'scripts/pack_windows_release.py dist/Noah-win64.zip --bundle dist/Noah' in windows
    assert 'smoke_dir=$(mktemp -d)' in windows and 'NOAH_CONFIG_PATH="$smoke_native' in windows
    assert "ExpectedExe = 'dist/Noah/Noah.exe'" in windows
    assert 'scripts/release_candidate_manifest.py create windows' in windows
    assert 'scripts/release_candidate_manifest.py create android' in android
    candidate = (ROOT / 'build_apk_candidate.yml').read_text(encoding='utf-8')
    assert 'apksigner" verify' in candidate and "apksigner.bat') verify" in android
    for text in (windows, android):
        assert text.index('release_candidate_manifest.py verify') < text.index('gh release create')
        assert 'ls-remote --exit-code' not in text
        assert text.index('scripts/check_release_tag.py') < text.index('gh release create')
    assert 'stage_release_candidate.py' in windows


def test_combined_and_standalone_builds_use_same_read_only_android_candidate():
    def workflow(name):
        return yaml.load((ROOT / name).read_text(encoding='utf-8'), Loader=yaml.BaseLoader)

    candidate = workflow('build_apk_candidate.yml')
    assert set(candidate['on']) == {'workflow_call'}
    assert candidate['permissions'] == {'contents': 'read', 'actions': 'read'}
    assert set(candidate['jobs']) == {'build'}
    assert 'permissions' not in candidate['jobs']['build']
    assert 'gh release create' not in (ROOT / 'build_apk_candidate.yml').read_text(encoding='utf-8')
    for name, job in [('build_exe.yml', 'build_apk'), ('build_apk.yml', 'build')]:
        parent = workflow(name)
        assert parent['jobs'][job]['uses'] == './.github/workflows/build_apk_candidate.yml'
        assert 'inputs.publish_release' in parent['jobs'][job]['with']['upload_artifacts']


def test_read_only_candidate_builds_verify_before_upload_and_native_tests_before_shipping():
    for name, platform, artifact in (
        ('build_exe.yml', 'windows', 'Noah-release-bundle'),
        ('build_apk_candidate.yml', 'android', 'NoahMobile-apk'),
    ):
        text = (ROOT / name).read_text(encoding='utf-8')
        start = text.index(f'release_candidate_manifest.py create {platform}')
        verify = text.index(f'release_candidate_manifest.py verify {platform}', start)
        summary = text.index('--summary "$GITHUB_STEP_SUMMARY"', verify)
        assert start < verify < summary < text.index(f'name: {artifact}', summary)
    native = (ROOT / 'build_native.yml').read_text(encoding='utf-8')
    assert native.count('-DBUILD_TESTING=ON') == 2
    assert native.index('ctest --test-dir native/build') < native.index('name: Upload native artifacts')
    assert '--no-tests=error' in native


def test_android_artifact_roundtrip_is_read_only_and_can_be_skipped():
    text = (ROOT / 'build_apk_candidate.yml').read_text(encoding='utf-8')
    wf = yaml.load(text, Loader=yaml.BaseLoader)
    assert wf['permissions'] == {'contents': 'read', 'actions': 'read'}
    steps = wf['jobs']['build']['steps']
    upload, download, verify = steps[-3:]
    assert upload['with']['name'] == 'NoahMobile-apk'
    assert upload['id'] == 'apk_upload'
    assert download['env']['APK_ARTIFACT_ID'] == '${{ steps.apk_upload.outputs.artifact-id }}'
    assert download['env']['DOWNLOADED_APK_DIR'] == verify['env']['DOWNLOADED_APK_DIR']
    assert 'actions/artifacts/$APK_ARTIFACT_ID/zip' in download['run']
    assert 'for attempt in 1 2 3 4' in download['run']
    for filename, job in [('build_apk.yml', 'build'), ('build_exe.yml', 'build_apk')]:
        caller = yaml.load((ROOT / filename).read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
        assert caller['jobs'][job]['permissions'] == {'contents': 'read', 'actions': 'read'}
    assert all(step['if'] == 'inputs.upload_artifacts' for step in (upload, download, verify))
    assert 'verify android' in verify['run'] and 'apksigner' in verify['run']
    for action in ROOT.parent.glob('actions/*/action.yml'):
        assert yaml.load(action.read_text(encoding='utf-8'), Loader=yaml.BaseLoader)['runs']['using'] == 'node24'


def test_windows_bundle_download_is_a_read_only_draft_gate():
    workflow = yaml.load((ROOT / 'build_exe.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
    jobs = workflow['jobs']
    verify = jobs['verify_windows_download']
    assert set(verify['needs']) == {'build', 'build_apk', 'release_checkup'}
    assert verify['permissions'] == {'contents': 'read'}
    assert all(f'inputs.{name}' in verify['if'] for name in ('publish_release', 'publish_prerelease', 'upload_artifacts'))
    assert "needs.build_apk.result == 'skipped'" in verify['if']
    download = verify['steps'][1]
    assert download['uses'] == './.github/actions/download-artifact'
    assert download['with']['name'] == 'Noah-release-bundle'
    final = verify['steps'][2]
    assert final['env']['CANDIDATE_DIR'] == download['with']['path']
    assert all(script in final['run'] for script in ('verify_windows_candidate_bundle.py',
                                                    'pack_windows_release.py', 'verify_source_release.py'))
    assert 'verify_windows_download' in jobs['publish_release']['needs']
    assert "needs.verify_windows_download.result == 'success'" in jobs['publish_release']['if']

    staging = verify['steps'][-1]['run']
    draft_step = next(step for step in jobs['publish_release']['steps']
                      if 'stage_release_candidate.py' in step.get('run', ''))
    assert 'stage_release_candidate.py' in staging and 'gh release' not in staging
    assert 'sha256sum --strict --check SHA256SUMS.txt' in staging and 'sha256sum --strict --check SHA256SUMS.txt' in draft_step['run']


def test_tag_only_mode_excludes_all_build_and_publish_jobs():
    workflow = yaml.load((ROOT / 'build_exe.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
    assert workflow['permissions'] == {'contents': 'read'}
    assert workflow['on']['workflow_dispatch']['inputs']['tag_preflight_only']['default'] == 'false'
    jobs = workflow['jobs']
    assert 'inputs.tag_preflight_only && !inputs.audit_release_only' in jobs['preflight']['if']
    assert 'permissions' not in jobs['preflight']
    assert 'scripts/check_release_tag.py' in jobs['preflight']['steps'][-1]['run']
    for name in ('build', 'build_apk', 'release_checkup', 'verify_windows_download', 'publish_release'):
        assert '!inputs.tag_preflight_only' in jobs[name]['if']


def test_release_uses_same_revision_checkup_and_requires_explicit_pre_release():
    def load(name):
        return yaml.load((ROOT / name).read_text(encoding='utf-8'), Loader=yaml.BaseLoader)

    checkup = load('checkup.yml')
    assert 'workflow_call' in checkup['on'] and 'push' in checkup['on']
    workflow = load('build_exe.yml')
    jobs = workflow['jobs']
    assert workflow['on']['workflow_dispatch']['inputs']['publish_prerelease']['default'] == 'false'
    assert jobs['release_checkup']['uses'] == './.github/workflows/checkup.yml'
    assert "needs.release_checkup.result == 'success'" in jobs['verify_windows_download']['if']
    publish = jobs['publish_release']
    assert 'release_checkup' in publish['needs'] and "needs.release_checkup.result == 'success'" in publish['if']
    assert 'inputs.publish_prerelease' in jobs['build_apk']['if']
    command = publish['steps'][-1]['run']
    assert 'flags=(--prerelease --latest=false)' in command and 'flags=(--draft)' in command
    assert 'test -s flat_assets/NoahMobile.apk' in command
    assert 'DRAFT_RELEASE' in command and 'new -rc.N tag' in command
    assert 'release_checkup' in load('build_apk.yml')['jobs']['draft-release']['needs']


def test_checkup_discovers_smoke_coverage_and_does_not_accept_no_checks():
    workflow = yaml.load((ROOT / 'checkup.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
    steps = workflow['jobs']['checkup']['steps']
    ui = next(step for step in steps if 'Windows Aurora navigation' in step.get('name', ''))
    assert '-m checkup_ui --strict-markers' in ui['run']
    assert ui['env']['NOAH_REQUIRE_QT_SMOKE'] == '1'
    swarm = next(step for step in steps if 'Swarm passes' in step.get('name', ''))
    assert 'scripts/swarm_pass[0-9]*_*.py' in swarm['run'] and 'No Swarm checks discovered' in swarm['run']
    assert 'exit "$failed"' in swarm['run']


def test_public_release_audit_is_read_only_and_does_not_trigger_builds():
    workflow = yaml.load((ROOT / 'build_exe.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
    assert workflow['permissions'] == {'contents': 'read'}
    assert workflow['on']['workflow_dispatch']['inputs']['audit_release_only']['default'] == 'false'
    jobs = workflow['jobs']
    job = jobs['audit_published_release']
    assert job['if'] == 'inputs.audit_release_only' and 'permissions' not in job
    assert 'scripts/audit_published_release.py' in job['steps'][-1]['run']
    for name in ('build', 'build_apk', 'release_checkup', 'verify_windows_download', 'publish_release'):
        assert '!inputs.audit_release_only' in jobs[name]['if']
    publish = jobs['publish_release']['steps'][-1]['run']
    assert publish.index('gh release create') < publish.index('scripts/audit_published_release.py')
    assert '--sums flat_assets/SHA256SUMS.txt --expected-commit' in publish


def test_wine_is_a_read_only_compatibility_job_after_published_asset_audit():
    workflow = yaml.load((ROOT / 'build_exe.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
    assert workflow['permissions'] == {'contents': 'read'}
    job = workflow['jobs']['wine_installer_smoke']
    assert job['if'] == 'inputs.audit_release_only'
    assert job['needs'] == 'audit_published_release'
    assert job['runs-on'] == 'ubuntu-24.04' and 'permissions' not in job
    assert 'xvfb-run -a bash scripts/smoke_windows_wine.sh' in job['steps'][-1]['run']
    assert job['steps'][-1]['shell'] == 'bash'  # Actions explicit bash enables pipefail.
    assert 'sha256sum --strict --check' in job['steps'][-2]['run']
    assert 'gh release create' not in job['steps'][-1]['run']
