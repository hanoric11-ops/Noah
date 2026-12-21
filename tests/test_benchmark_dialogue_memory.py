from scripts.benchmark_dialogue_memory import benchmark


def test_synthetic_dialogue_memory_baseline(tmp_path):
    report = benchmark(tmp_path, repeats=2)
    assert report['cases']['exact']['rank_at_3'] == 1
    assert report['cases']['no_match']['results'] == 0
    assert report['profile_isolation']
    assert report['deletion_persisted']
    assert report['other_profile_preserved']
    assert not list(tmp_path.iterdir())


def test_fixture_scoring_penalizes_near_misses_and_unanswerable_queries():
    from scripts.benchmark_dialogue_memory import fixture, score_results

    corpus = fixture()
    docs = {d['id']: d for d in corpus['documents']}
    assert len(corpus['queries']) == 11
    assert all(docs[i]['profile'] == q['profile'] for q in corpus['queries'] for i in q['expected'])
    assert score_results(['decoy', 'expected'], ('expected',)) == {
        'rank_at_3': 2, 'results': 2, 'irrelevant_at_3': 1, 'negative_false_hit': False}
    assert score_results(['decoy'], ())['negative_false_hit'] is True


def test_candidate_comparison_requires_coverage_and_flags_profile_leaks():
    import pytest
    from scripts.benchmark_dialogue_memory import compare_candidate, fixture

    ranked = {q['id']: q['expected'] for q in fixture()['queries']}
    result = compare_candidate({'fixture_version': 1, 'ranked_ids': ranked})
    assert result['groups']['paraphrase']['hits_at_3'] == 3
    assert result['profile_isolation'] and not result['deletion_verified']
    ranked['exact'] = ['archive', 'other_archive']
    result = compare_candidate({'fixture_version': 1, 'ranked_ids': ranked})
    assert not result['profile_isolation']
    assert result['foreign_hits'] == {'exact': ['other_archive']}
    del ranked['exact']
    with pytest.raises(ValueError, match='each fixture query'):
        compare_candidate({'fixture_version': 1, 'ranked_ids': ranked})
