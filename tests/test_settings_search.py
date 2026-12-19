from noah.ui.settings_search import settings_match


def test_settings_search_matches_prefixes_across_labels():
    assert settings_match("API ключ", "Внешний API", "API-ключи")
    assert settings_match("резерв коп", "Резервная копия")
    assert settings_match("учёт", "Учет активности")
    assert settings_match("MICRO", "microphone speaker")
    assert not settings_match("model privacy", "model tokens")
    assert not settings_match("  …  ", "Модели")
