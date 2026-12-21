from __future__ import annotations

from noah.core_chat_routing import (
    BASE_TOOLS,
    detect_task_profile,
    select_tools_for_query,
    task_profile_guidance,
    task_guidances_for_query,
)


def _tools(*names: str) -> list[dict]:
    all_names = list(names) + sorted(BASE_TOOLS) + [f"unrelated_{i}" for i in range(30)]
    return [{"function": {"name": name}} for name in all_names]


def _selected(query: str, names: tuple[str, ...]) -> set[str]:
    result = select_tools_for_query(_tools(*names), query)
    return {item["function"]["name"] for item in result or []}


def test_natural_app_requests_select_appgen_profile_and_tools():
    query = "Собери мне сайт-визитку для мастерской"
    names = ("appgen_generate", "appgen_iterate", "studio_generate_image", "code_agent")
    assert detect_task_profile(query) == "appgen"
    selected = _selected(query, names)
    assert "appgen_generate" in selected
    assert "code_agent" not in selected


def test_natural_creative_requests_select_studio_profile_and_tools():
    names = ("studio_generate_image", "studio_style_save", "appgen_generate", "code_agent")
    query = "Сделай логотип для кофейни в спокойном стиле"
    assert detect_task_profile(query) == "studio"
    assert "studio_generate_image" in _selected(query, names)
    english_query = "Generate an image of a cat"
    assert detect_task_profile(english_query) == "studio"
    assert "studio_generate_image" in _selected(english_query, names)
    illustrator_query = "Illustrate a fox in watercolor"
    assert detect_task_profile(illustrator_query) == "studio"
    assert "studio_generate_image" in _selected(illustrator_query, names)


def test_natural_coding_requests_select_code_profile_and_tools():
    query = "Напиши Python-скрипт, который переименует фотографии по дате"
    names = ("code_agent", "sandbox_python", "appgen_generate", "studio_generate_image")
    assert detect_task_profile(query) == "code"
    assert {"code_agent", "sandbox_python"}.issubset(_selected(query, names))


def test_english_bug_fixes_select_programming_tools():
    query = "Fix this bug in my code"
    names = ("code_agent", "sandbox_python", "appgen_generate", "studio_generate_image")
    assert detect_task_profile(query) == "code"
    selected = _selected(query, names)
    assert {"code_agent", "sandbox_python"}.issubset(selected)
    assert "appgen_generate" not in selected


def test_studio_design_request_does_not_enable_appgen_tools():
    query = "Сделай дизайн логотипа для кофейни"
    names = ("studio_generate_image", "appgen_generate", "code_agent")
    assert detect_task_profile(query) == "studio"
    selected = _selected(query, names)
    assert "studio_generate_image" in selected
    assert "appgen_generate" not in selected


def test_questions_about_apps_do_not_become_creation_tasks():
    assert detect_task_profile("Объясни, как устроены сайты-визитки") == "chat"
    assert detect_task_profile("Что такое логотип и зачем он нужен?") == "chat"
    appgen_question = "What is Appgen?"
    assert detect_task_profile(appgen_question) == "chat"
    assert "appgen_generate" not in _selected(
        appgen_question, ("appgen_generate", "appgen_status", "code_agent")
    )


def test_appgen_operations_still_route_to_appgen_tools():
    rollback = "Roll back the Appgen project"
    assert detect_task_profile(rollback) == "appgen"
    assert "appgen_rollback" in _selected(
        rollback, ("appgen_rollback", "appgen_style", "code_agent")
    )
    styling = "Поменяй стиль Appgen проекта"
    assert detect_task_profile(styling) == "appgen"
    assert "appgen_style" in _selected(
        styling, ("appgen_rollback", "appgen_style", "code_agent")
    )


def test_studio_information_questions_do_not_enable_studio_tools():
    for query in ("What is Studio?", "What is ComfyUI?"):
        assert detect_task_profile(query) == "chat"
        assert "studio_generate_image" not in _selected(
            query, ("studio_generate_image", "studio_status", "appgen_generate")
        )


def test_studio_product_operations_route_to_studio_tools():
    query = "Open the Studio gallery"
    assert detect_task_profile(query) == "studio"
    assert "studio_gallery" in _selected(
        query, ("studio_gallery", "studio_generate_image", "appgen_generate")
    )


def test_generic_programming_concept_questions_stay_in_chat():
    for query in ("What is Python?", "What is a function?", "Что такое программирование?"):
        assert detect_task_profile(query) == "chat"
        selected = _selected(
            query, ("code_agent", "sandbox_python", "appgen_generate")
        )
        assert "code_agent" not in selected
        assert "sandbox_python" not in selected


def test_task_guidance_preserves_chat_first_and_confirmation_contracts():
    appgen = task_profile_guidance("appgen", "ru")
    assert "Appgen в чате" in appgen
    assert "лишь после системного подтверждения" in appgen
    assert task_profile_guidance("chat", "ru") == ""
    assert "after system approval" in task_profile_guidance("appgen", "en")
    studio = task_profile_guidance("studio", "ru")
    assert "промпт и ключевые параметры" in studio
    code = task_profile_guidance("code", "ru")
    assert "план или проверку за изменение" in code
    assert "clarify the workspace" in task_profile_guidance("code", "en")


def test_compound_app_and_logo_request_gets_both_task_guidance_blocks():
    query = "Build a bakery website with a custom logo"
    guidance = task_guidances_for_query(query, "en")
    assert len(guidance) == 2
    assert "For app creation" in guidance[0]
    assert "For creative work" in guidance[1]
    selected = _selected(
        query,
        ("appgen_generate", "studio_generate_image", "code_agent"),
    )
    assert {"appgen_generate", "studio_generate_image"}.issubset(selected)
    assert "code_agent" not in selected


def test_compound_app_or_studio_requests_add_code_guidance_when_needed():
    cases = (
        (
            "Build a website with a Python script for data import",
            {"appgen_generate", "code_agent"},
            {"For app creation", "For programming"},
        ),
        (
            "Design a logo and write a Python image generator",
            {"studio_generate_image", "code_agent"},
            {"For creative work", "For programming"},
        ),
    )
    for query, expected_tools, expected_guidance in cases:
        guidance = task_guidances_for_query(query, "en")
        assert all(any(text in block for block in guidance) for text in expected_guidance)
        selected = _selected(
            query,
            ("appgen_generate", "studio_generate_image", "code_agent"),
        )
        assert expected_tools.issubset(selected)


def test_task_profiles_route_app_studio_and_code_requests():
    assert detect_task_profile("Сделай сайт-портфолио") == "appgen"
    assert detect_task_profile("Build me a mobile app for tracking habits") == "appgen"
    assert detect_task_profile("Create an application to track expenses") == "appgen"
    assert detect_task_profile("Design a website for my bakery") == "appgen"
    english_app = "Build me a mobile app for tracking habits"
    assert detect_task_profile(english_app) == "appgen"
    assert "appgen_generate" in _selected(
        english_app, ("appgen_generate", "code_agent", "studio_generate_image")
    )
    assert "code_agent" not in _selected(
        english_app, ("appgen_generate", "code_agent", "studio_generate_image")
    )
    assert detect_task_profile("Generate an image of a cat") == "studio"
    assert detect_task_profile("Draw a logo for my bakery") == "studio"
    assert detect_task_profile("Design a logo for my bakery") == "studio"
    assert detect_task_profile("Нарисуй картинку кота") == "studio"
    assert detect_task_profile("Проверь этот Python код") == "code"
    assert detect_task_profile("Fix this bug in my code") == "code"


def test_software_alternatives_do_not_expose_install():
    names = ('find_software', 'install_software')
    for query in ('Найди бесплатный аналог Photoshop', 'Find an alternative to Photoshop',
                  'Найди аналог и установи его, но без установки'):
        selected = _selected(query, names)
        assert 'find_software' in selected
        assert 'install_software' not in selected


def test_explicit_software_install_is_routed_without_shell():
    names = ('find_software', 'install_software', 'run_shell')
    for query in ('Ной, установи 7-Zip', 'Please install VLC', 'Найди аналог и поставь его'):
        selected = _selected(query, names)
        assert {'find_software', 'install_software'} <= selected
        assert 'run_shell' not in selected


def test_small_tool_catalog_also_hides_software_install_on_unrelated_queries():
    tools = [{'function': {'name': name}} for name in ('find_software', 'install_software', 'get_weather')]
    assert select_tools_for_query(tools, 'Какая погода?') == tools[-1:]


def test_roleplay_table_routes_local_model_and_table_tools():
    names = ('sillytavern_probe_model', 'sillytavern_table', 'install_software', 'run_shell')
    selected = _selected('Открой ролевой стол для ДНД', names)
    assert {'sillytavern_probe_model', 'sillytavern_table'} <= selected
    assert not {'install_software', 'run_shell'} & selected


def test_software_check_and_open_are_separate_from_install():
    tools = [{'function': {'name': name}} for name in (
        'check_software', 'open_software', 'install_software', 'find_software')]
    for query, expected in [('Проверь, установлен ли VLC', {'check_software'}),
                            ('Ной, открой Krita', {'open_software'}),
                            ('Установи VLC и открой VLC', {'install_software', 'find_software', 'open_software'}),
                            ('Проверь GIMP, но не запускай GIMP', {'check_software'}),
                            ('Открой файл', set())]:
        assert {t['function']['name'] for t in select_tools_for_query(tools, query)} == expected


def test_comparison_of_exact_catalog_names_is_read_only():
    tools = [{'function': {'name': name}} for name in ('find_software', 'install_software', 'open_software')]
    for query in ('Сравни GIMP и Krita', 'Compare VLC and GIMP', 'Подбери архиватор'):
        assert [t['function']['name'] for t in select_tools_for_query(tools, query)] == ['find_software']
