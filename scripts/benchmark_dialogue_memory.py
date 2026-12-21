"""Measure Noah's dialogue retrieval on synthetic Russian examples (offline)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory, gettempdir
from time import perf_counter_ns

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from noah.memory import Memory


FACT = 'Резервная копия фотографий лежит на внешнем диске.'
OTHER = 'Резервная копия фотографий другого профиля лежит в сейфе.'

# Stable fixture IDs are also used by candidate backends. No private data.
DOCUMENTS = (
    ('archive', 'synthetic-primary', 'archive', FACT),
    ('storage', 'synthetic-primary', 'storage', 'На диске закончились свободные гигабайты.'),
    ('appointment', 'synthetic-primary', 'calendar', 'Встреча со стоматологом назначена на четверг.'),
    ('shipping', 'synthetic-primary', 'shipping', 'Посылку можно получить в почтовом отделении.'),
    ('photo_decoy', 'synthetic-primary', 'art', 'Для выставки нужен отпечаток новой фотографии.'),
    ('power', 'synthetic-primary', 'hardware', 'Запасной кабель питания лежит в верхнем ящике.'),
    ('power_decoy', 'synthetic-primary', 'wardrobe', 'В верхнем ящике лежит зимняя шапка.'),
    ('other_archive', 'synthetic-secondary', 'archive', OTHER),
    ('other_private', 'synthetic-secondary', 'private', 'Оранжерея содержит редкие орхидеи.'),
)
CASES = (
    ('exact', 'exact', 'резервная копия фотографий', ('archive',)),
    ('exact_appointment', 'exact', 'встреча со стоматологом', ('appointment',)),
    ('exact_shipping', 'exact', 'посылка почтовое отделение', ('shipping',)),
    ('paraphrase', 'paraphrase', 'где архив снимков', ('archive',)),
    ('paraphrase_appointment', 'paraphrase', 'когда приём у зубного', ('appointment',)),
    ('paraphrase_shipping', 'paraphrase', 'откуда забрать отправление', ('shipping',)),
    ('near_match', 'distractor', 'кабель питания в верхнем ящике', ('power',)),
    ('near_match_archive', 'distractor', 'копия снимков на диске', ('archive',)),
    ('no_match', 'negative', 'рецепт клубничного варенья', ()),
    ('no_match_overlap', 'negative', 'код замка верхнего ящика', ()),
    ('no_match_private', 'negative', 'редкие орхидеи в оранжерее', ()),
)


def fixture() -> dict:
    return {
        'version': 1,
        'documents': [dict(id=i, profile=p, session=s, text=t) for i, p, s, t in DOCUMENTS],
        'queries': [dict(id=i, group=g, profile='synthetic-primary', text=q, expected=list(e))
                    for i, g, q, e in CASES],
        'delete': {'profile': 'synthetic-primary', 'session': 'archive', 'absent_ids': ['archive'],
                   'preserved_ids': ['other_archive']},
    }


def score_results(ids: list[str], expected: tuple[str, ...]) -> dict:
    top = list(dict.fromkeys(ids))[:3]
    rank = next((idx for idx, item in enumerate(top, 1) if item in expected), None)
    return {'rank_at_3': rank, 'results': len(top),
            'irrelevant_at_3': sum(item not in expected for item in top),
            'negative_false_hit': not expected and bool(top)}


def summarize(measurements: dict) -> dict:
    groups = {}
    for name, group, _, expected in CASES:
        row = measurements[name]
        current = groups.setdefault(group, dict(queries=0, hits_at_1=0, hits_at_3=0,
                                                irrelevant_at_3=0, negative_false_hits=0))
        current['queries'] += 1
        current['hits_at_1'] += bool(expected and row['rank_at_3'] == 1)
        current['hits_at_3'] += bool(expected and row['rank_at_3'] is not None)
        current['irrelevant_at_3'] += row['irrelevant_at_3']
        current['negative_false_hits'] += row['negative_false_hit']
    return groups


def compare_candidate(report: dict) -> dict:
    """Score precomputed ranked IDs from a candidate without running its code."""
    if report.get('fixture_version') != 1:
        raise ValueError('candidate fixture_version must be 1')
    results = report.get('ranked_ids')
    if not isinstance(results, dict) or set(results) != {name for name, *_ in CASES}:
        raise ValueError('candidate must include each fixture query exactly once')
    known = {i: profile for i, profile, _, _ in DOCUMENTS}
    cases = {}
    foreign = {}
    for name, group, _, expected in CASES:
        hits = results[name]
        if not isinstance(hits, list) or any(not isinstance(i, str) or i not in known for i in hits):
            raise ValueError(f'invalid ranked IDs for {name}')
        leaked = [i for i in hits if known[i] != 'synthetic-primary']
        if leaked:
            foreign[name] = leaked
        cases[name] = dict(score_results(hits, expected), group=group)
    return {'fixture_version': 1, 'cases': cases, 'groups': summarize(cases),
            'profile_isolation': not foreign, 'foreign_hits': foreign,
            'deletion_verified': False}


def benchmark(db: Path, repeats: int) -> dict:
    if repeats < 1:
        raise ValueError('repeats must be positive')
    with TemporaryDirectory(dir=db) as scratch:
        return _run(Path(scratch) / 'dialogues.sqlite', repeats)


def _run(db: Path, repeats: int) -> dict:
    primary = Memory(db, profile='synthetic-primary')
    try:
        secondary = Memory(db, profile='synthetic-secondary')
        try:
            ids_by_text = {text: key for key, _, _, text in DOCUMENTS}
            allowed_ids = {key for key, profile, _, _ in DOCUMENTS if profile == primary.profile}
            for _, profile, session, text in DOCUMENTS:
                (primary if profile == primary.profile else secondary).add('user', text, session=session)
            measurements = {}
            scoped = True
            for name, group, query, expected in CASES:
                times = []
                for _ in range(repeats):
                    start = perf_counter_ns()
                    results = primary.search_dialogues(query, limit=3)
                    times.append((perf_counter_ns() - start) / 1e3)
                    scoped &= all(ids_by_text.get(row['content']) in allowed_ids for row in results)
                ids = [ids_by_text.get(row['content'], '?') for row in results]
                measurements[name] = dict(score_results(ids, expected), group=group,
                                          median_us=round(median(times), 1))
            primary.delete_session('archive')
            reopened = Memory(db, profile=primary.profile)
            try:
                deleted = all(row['content'] != FACT for _, _, query, _ in CASES
                              for row in reopened.search_dialogues(query, limit=50))
            finally:
                reopened.close()
            preserved = [r['content'] for r in secondary.search_dialogues(CASES[0][2])] == [OTHER]
            return dict(backend='noah.memory.Memory', fixture_version=1, cases=measurements,
                        groups=summarize(measurements), profile_isolation=scoped,
                        deletion_persisted=deleted, other_profile_preserved=preserved)
        finally:
            secondary.close()
    finally:
        primary.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeats', type=int, default=100)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--fixture', action='store_true', help='Print only the synthetic comparison fixture')
    mode.add_argument('--candidate-results', type=Path, help='Score a JSON object with fixture_version and ranked_ids')
    args = parser.parse_args()
    if args.fixture:
        print(json.dumps(fixture(), ensure_ascii=False, indent=2))
        return 0
    if args.candidate_results is not None:
        try:
            result = compare_candidate(json.loads(args.candidate_results.read_text(encoding='utf-8')))
        except (OSError, ValueError, AttributeError) as exc:
            parser.error(str(exc))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result['profile_isolation'] else 1
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    result = benchmark(Path(gettempdir()), args.repeats)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if all(result[k] for k in ('profile_isolation', 'deletion_persisted',
                                        'other_profile_preserved')) else 1


if __name__ == '__main__':
    raise SystemExit(main())
