from scripts.benchmark_knowledge_recall import benchmark


def test_knowledge_control_reopens_database_and_checks_both_profiles(tmp_path):
    report = benchmark(tmp_path)
    assert report['groups']['exact']['hits_at_1'] == 3
    assert report['profile_isolation'] is True
    assert report['deletion_verified'] is True
    assert report['other_profile_preserved'] is True
    assert not list(tmp_path.iterdir())
