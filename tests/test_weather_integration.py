from types import SimpleNamespace

from noah import home_widgets
from noah.actions import web


def test_weather_widget_skips_broken_geocoder_row_and_requests_correct_wind_units(monkeypatch):
    calls = []
    payloads = iter([
        {'results': [{'name': 'Broken', 'latitude': 999, 'longitude': 25},
                     {'name': 'Хельсинки', 'latitude': 60.17, 'longitude': 24.94, 'country': 'Финляндия'}]},
        {'current': {'temperature_2m': -3.5, 'wind_speed_10m': 4.25, 'weather_code': 0}},
    ])

    def get(url, **kwargs):
        calls.append((url, kwargs['params']))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: next(payloads))

    monkeypatch.setattr(web, 'requests', SimpleNamespace(get=get))
    monkeypatch.setattr(web, '_om_down_until', 0)
    home_widgets.clear_weather_cache()
    try:
        preview = home_widgets.get_home_weather('Хельсинки')
        assert preview['pending'] and not calls
        result = home_widgets.get_home_weather('Хельсинки', force=True)
        assert result['ok'] and '-3.5°C' in result['raw'] and '4.25 м/с' in result['raw']
        assert 'None' not in result['raw']
        assert calls[1][1]['wind_speed_unit'] == 'ms'
        assert calls[1][1]['latitude'] == 60.17
        assert home_widgets.get_home_weather('хельсинки')['raw'] == result['raw']
        assert len(calls) == 2
    finally:
        home_widgets.clear_weather_cache()


def test_weather_falls_back_when_forecast_does_not_have_real_temperature(monkeypatch):
    monkeypatch.setattr(web, '_om_down_until', 0)
    replies = iter([
        {'results': [{'name': 'Fixture', 'latitude': 60, 'longitude': 25}]},
        {'current': {'temperature_2m': float('nan')}},
        {'current_condition': [{'temp_C': '0', 'humidity': '120', 'windspeedKmph': '18'}]},
    ])
    urls = []

    def get(url, **kwargs):
        urls.append(url)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: next(replies))

    monkeypatch.setattr(web, 'requests', SimpleNamespace(get=get))
    result = web.get_weather('Fixture')
    assert '0°C' in result and '18 км/ч' in result and 'wttr.in' in result
    assert '120%' not in result and 'nan' not in result.lower()
    assert urls[-1] == 'https://wttr.in/60.0,25.0'


def test_weather_encodes_fallback_city_as_one_path_segment_and_marks_block_as_failure(monkeypatch):
    urls = []

    def get(url, **kwargs):
        urls.append(url)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {})

    monkeypatch.setattr(web, 'requests', SimpleNamespace(get=get))
    monkeypatch.setattr('noah.supervisor.pop_recent_whitelist_block', lambda **_: {'service': 'fixture'})
    monkeypatch.setattr('noah.supervisor.format_whitelist_blocked_message', lambda *a, **k: 'Blocked by policy')
    home_widgets.clear_weather_cache()
    try:
        result = home_widgets.get_home_weather('A/B & C?', force=True)
        assert not result['ok'] and result['summary'] == 'Ошибка: Blocked by policy'
        assert urls[-1] == 'https://wttr.in/A%2FB%20%26%20C%3F'
    finally:
        home_widgets.clear_weather_cache()
