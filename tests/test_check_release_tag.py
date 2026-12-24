import subprocess

import pytest

from scripts import check_release_tag as tags


@pytest.fixture
def checkout(tmp_path):
    (tmp_path / 'VERSION.txt').write_text('1.0\n', encoding='utf-8')
    (tmp_path / 'android').mkdir()
    (tmp_path / 'android/VERSION.txt').write_text('1.0.1\n', encoding='utf-8')
    return tmp_path


@pytest.mark.parametrize(('platform', 'tag'), [('windows', 'v1.0'), ('windows', 'v1.0-rc.2'),
                                               ('android', 'android-v1.0.1-test')])
def test_valid_tags_match_platform_version(checkout, platform, tag):
    tags.validate(platform, tag, checkout)


@pytest.mark.parametrize(('platform', 'tag'), [('windows', 'v1.0-rc..2'), ('windows', 'v1.0-Test.'),
    ('windows', 'v1.0/a'), ('windows', 'v1.1'), ('android', 'v1.0.1'), ('android', 'android-v1.0'),
    ('windows', 'v1.0\n'), ('windows', 'v1.0-')])
def test_invalid_tag_fails_before_network(checkout, monkeypatch, platform, tag):
    monkeypatch.setattr(tags, '_read_api', lambda *a, **kw: pytest.fail('network called on invalid tag'))
    with pytest.raises(ValueError):
        tags.check(platform, tag, checkout, repository='org/example')


def test_exact_tag_and_release_collisions_are_distinct(checkout, monkeypatch):
    calls = []
    refs = {'refs/tags/v1.0-rc.11'}
    releases = set()

    def api(endpoint, query, *, paginate=False):
        calls.append((endpoint, query, paginate))
        return releases if paginate else refs

    monkeypatch.setattr(tags, '_read_api', api)
    tags.check('windows', 'v1.0-rc.1', checkout, repository='org/example')
    assert calls[-1] == ('repos/org/example/releases?per_page=100', '.[].tag_name', True)
    releases.add('v1.0-rc.1')
    with pytest.raises(ValueError, match='draft or release'):
        tags.check('windows', 'v1.0-rc.1', checkout, repository='org/example')
    refs.add('refs/tags/v1.0-rc.1')
    with pytest.raises(ValueError, match='already exists in Git'):
        tags.check('windows', 'v1.0-rc.1', checkout, repository='org/example')
    assert calls[-1][1:] == ('.[].ref', False)


def test_cli_network_failure_is_not_treated_as_tag_available(monkeypatch, capsys):
    def unavailable(*args, **kwargs):
        raise subprocess.CalledProcessError(1, ['gh', 'api'], stderr='private connection diagnostics')

    monkeypatch.setattr(tags, '_read_api', unavailable)
    monkeypatch.setattr('sys.argv', ['check_release_tag.py', 'windows', 'v1.0-rc1', '--repo', 'org/example'])
    with pytest.raises(SystemExit, match='1'):
        tags.main()
    result = capsys.readouterr()
    assert 'Could not check' in result.err and 'private connection' not in result.err and not result.out
