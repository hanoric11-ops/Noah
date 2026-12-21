from scripts.benchmark_rag_recall import benchmark


def test_rag_control_checks_scope_removal_and_other_profile(tmp_path):
    result = benchmark(tmp_path)
    assert result['groups']['exact']['hits_at_1'] == 3
    assert result['profile_isolation']
    assert result['deletion_verified']
    assert result['other_profile_preserved']
    assert not list(tmp_path.iterdir())
