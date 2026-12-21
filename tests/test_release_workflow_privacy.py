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
