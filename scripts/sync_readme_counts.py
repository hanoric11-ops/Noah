"""Check README and banner counts, or update only those numbers with --write."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.prepare_release import _actions_summary, _icons_summary, _skills_summary

# Each expression must match exactly one intended counter, not arbitrary digits
# elsewhere in the README, author contact links, or SVG geometry.
COUNTERS = {
    'README.md': (
        (r'\d+(?= встроенных навыка `SKILL\.md` ·)', 'skills'),
        (r'\d+(?= зарегистрированных действий ·)', 'actions'),
        (r'\d+(?= икон(?:ка|ки|ок) интерфейса\.\*\*)', 'icons'),
        (r'\d+(?= записи в текущих исходниках\))', 'skills'),
    ),
    'README.en.md': (
        (r'\d+(?= bundled `SKILL\.md` entries ·)', 'skills'),
        (r'\d+(?= registered actions ·)', 'actions'),
        (r'\d+(?= UI icons\.\*\*)', 'icons'),
        (r'\d+(?= entries in the current source tree\))', 'skills'),
    ),
    'assets/readme/hero.svg': (
        (r'(?<=>)\d+(?= действий</text>)', 'actions'),
        (r'(?<=>)\d+(?= навыка</text>)', 'skills'),
    ),
    'assets/readme/hero_en.svg': (
        (r'(?<=>)\d+(?= Actions</text>)', 'actions'),
        (r'(?<=>)\d+(?= Skills</text>)', 'skills'),
    ),
}


def render_counts(text: str, counters: tuple, values: dict[str, int]) -> str:
    for pattern, field in counters:
        text, matches = re.subn(pattern, lambda _: str(values[field]), text)
        if matches != 1:
            raise ValueError(f'expected exactly one counter for {field}; found {matches}')
    return text


def check_or_sync(root: Path, values: dict[str, int], *, write: bool = False) -> list[str]:
    updates: dict[str, str] = {}
    for filename, counters in COUNTERS.items():
        with (root / filename).open(encoding='utf-8', newline='') as f:
            original = f.read()
        try:
            updated = render_counts(original, counters, values)
        except ValueError as exc:
            raise ValueError(f'{filename}: {exc}') from exc
        if updated != original:
            updates[filename] = updated
    if write:
        for filename, updated in updates.items():
            with (root / filename).open('w', encoding='utf-8', newline='') as f:
                f.write(updated)
    return list(updates)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='update numbers; keep all other text')
    args = parser.parse_args()
    try:
        actions, skills, icons = _actions_summary(), _skills_summary(), _icons_summary()
        if any(item.get('error') or item.get('errors') for item in (actions, skills, icons)):
            raise ValueError('release catalogs contain errors; no counters were updated')
        numbers = {'actions': actions['total'], 'skills': skills['count'], 'icons': icons['count']}
        changed = check_or_sync(ROOT, numbers, write=args.write)
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')
    print(f"{numbers['skills']} skills, {numbers['actions']} actions, {numbers['icons']} UI icons")
    if changed:
        print(('Updated: ' if args.write else 'Out of date: ') + ', '.join(changed))
    return int(bool(changed) and not args.write)


if __name__ == '__main__':
    raise SystemExit(main())
