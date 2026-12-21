import re
import xml.etree.ElementTree as ET

import pytest

from scripts import sync_readme_counts as counts


def test_current_readmes_and_banners_match_release_catalogs():
    numbers = {'actions': counts._actions_summary()['total'],
               'skills': counts._skills_summary()['count'],
               'icons': counts._icons_summary()['count']}
    assert counts.check_or_sync(counts.ROOT, numbers) == []


def test_sync_changes_only_counts_not_donations_contacts_or_release_links(tmp_path):
    before = {}
    for filename in counts.COUNTERS:
        path = tmp_path / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        before[filename] = (counts.ROOT / filename).read_bytes()
        path.write_bytes(before[filename])
    # Different counts deliberately exercise all four files.
    values = {'skills': 54321, 'actions': 12345, 'icons': 9999}
    assert set(counts.check_or_sync(tmp_path, values)) == set(counts.COUNTERS)
    assert all((tmp_path / file).read_bytes() == original for file, original in before.items())
    counts.check_or_sync(tmp_path, values, write=True)
    for file, original in before.items():
        updated = (tmp_path / file).read_bytes()
        assert re.findall(rb'(?:href|src)="[^"]+"|\]\([^)]*\)', original) == re.findall(
            rb'(?:href|src)="[^"]+"|\]\([^)]*\)', updated)
        if file.endswith('.svg'):
            ET.fromstring(updated)
    assert counts.check_or_sync(tmp_path, values) == []


def test_missing_counter_aborts_before_writing_any_file(tmp_path, monkeypatch):
    first = tmp_path / 'first.md'
    first.write_text('7 actions')
    (tmp_path / 'second.md').write_text('no counter')
    monkeypatch.setattr(counts, 'COUNTERS', {file: ((r'\d+(?= actions)', 'actions'),)
                                              for file in ('first.md', 'second.md')})
    with pytest.raises(ValueError, match='second.md'):
        counts.check_or_sync(tmp_path, {'actions': 9}, write=True)
    assert first.read_text() == '7 actions'
