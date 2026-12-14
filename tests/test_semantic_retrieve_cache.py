"""Кэш чистых note-side функций SemanticLayer.retrieve().

Контракт:
 1. вычисление по тексту кэшируется, результат стабилен между вызовами;
 2. наружу отдаются СВЕЖИЕ контейнеры — вызывающий может мутировать
    результат, не ломая последующие вызовы;
 3. битый JSON продолжает бросать исключение (ошибки не кэшируются);
 4. retrieve() детерминирован: тёплый и «холодный» (с очищенным кэшем)
    прогоны дают одинаковый контекст.
"""
from __future__ import annotations

import json

import pytest

from noah.mind.knowledge import (
    SemanticLayer,
    _char_trigrams,
    _char_trigrams_cached,
    _loads_cached,
    _roots,
    _roots_cached,
)
from noah.mind.memory import KnowledgeStore


@pytest.fixture()
def layer(tmp_path):
    store = KnowledgeStore(tmp_path / "mind.db")
    sem = SemanticLayer(store)
    yield sem
    store.close()


@pytest.fixture()
def populated(layer):
    facts = [
        "Пользователь любит пиццу с грибами и заказывает её по пятницам.",
        "Проект Noah — локальное настольное ядро с изолированными процессами.",
        "Он играет на гитаре и слушает джаз, особенно Coltrane.",
        "Команда использует SQLite и FTS5 для полнотекстового поиска.",
    ]
    for i in range(12):
        text = f"Запись {i}: " + facts[i % len(facts)]
        nid = layer.store.remember(text, topic=f"тема-{i % 3}", kind="факт",
                                   importance=1 + i % 3)
        layer.index_note(nid, text, source="тест")
    return layer


def test_roots_cached_stable_but_fresh_list():
    text = "Пользователь работает над проектом Noah и любит пиццу"
    first, second = _roots(text), _roots(text)
    assert first == second
    assert first is not second          # каждый вызов — новый список
    first.append("мутация")
    assert "мутация" not in _roots(text)  # мутация не попала в кэш


def test_trigrams_cached_stable_but_fresh_dict():
    text = "проект Noah и пицца с грибами на заказ"
    first, second = _char_trigrams(text), _char_trigrams(text)
    assert first == second
    assert first is not second
    first["zzz"] = 9.9
    assert "zzz" not in _char_trigrams(text)
    assert first != _char_trigrams("совсем другой текст для проверки ключей")


def test_loads_cached_value_and_errors_not_cached():
    raw = '{"roots": ["работ", "проект"], "k": 1.5}'
    assert _loads_cached(raw) == json.loads(raw)
    assert _loads_cached(raw) == _loads_cached(raw)
    # битый JSON: исключение каждый раз (lru_cache не кэширует ошибки)
    with pytest.raises(json.JSONDecodeError):
        _loads_cached("{broken")
    with pytest.raises(json.JSONDecodeError):
        _loads_cached("{broken")


def test_retrieve_warm_equals_cold(populated):
    q = "пицца с грибами"
    warm = populated.retrieve(q)
    assert warm["notes"] or warm["chunks"], "фикстура должна находить совпадения"

    _roots_cached.cache_clear()
    _char_trigrams_cached.cache_clear()
    _loads_cached.cache_clear()
    cold = populated.retrieve(q)
    again = populated.retrieve(q)

    assert cold == warm
    assert again == warm


def test_retrieve_queries_do_not_collide(populated):
    pizza = populated.retrieve("пицца грибы")
    guitar = populated.retrieve("гитара джаз")
    assert pizza != guitar  # ключи кэша не смешивают разные запросы
