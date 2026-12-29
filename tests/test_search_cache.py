import json
import threading

import pytest

from mixponte import search_cache
from mixponte.search_cache import SearchCache
from mixponte.matching import Track

HIT = [Track("Timidez", ["Cavalo de Pau"], 192, "uri:timidez", "https://i/a.jpg")]


@pytest.fixture
def path(tmp_path):
    return tmp_path / ".buscas.json"


def stored(path, hits=HIT, query="Timidez"):
    cache = SearchCache(path)
    cache.put(query, hits)
    cache.save()
    return cache


def test_guarda_e_le_depois_de_reiniciar(path):
    stored(path)
    assert SearchCache(path).get("  TIMIDEZ ") == HIT
    assert SearchCache(path).get("outra") is None


def test_quem_le_nao_altera_o_guardado(path):
    cache = stored(path)
    cache.get("Timidez").clear()
    assert cache.get("Timidez") == HIT


def test_vazio_nao_e_guardado(path):
    assert stored(path, []).get("Timidez") is None and not path.exists()


def test_vence_depois_de_alguns_dias(path, monkeypatch):
    now = [1_000_000]
    monkeypatch.setattr(search_cache.time, "time", lambda: now[0])
    cache = stored(path)
    now[0] += search_cache.MAX_AGE - 1
    assert cache.get("Timidez") and SearchCache(path).get("Timidez")
    now[0] += 1
    assert cache.get("Timidez") is None and SearchCache(path).get("Timidez") is None
    now[0] = 5  # relógio atrasado: data no futuro não vale para sempre
    assert SearchCache(path).get("Timidez") is None


def test_tamanho_limitado_descarta_as_mais_antigas(path, monkeypatch):
    monkeypatch.setattr(search_cache, "MAX_ENTRIES", 3)
    cache = SearchCache(path)
    for number in [0, 1, 2, 0, 3]:  # a 0 foi renovada
        cache.put(str(number), HIT)
    cache.save()
    assert [bool(SearchCache(path).get(str(n))) for n in range(4)] == [True, False, True, True]
    assert len(json.loads(path.read_text(encoding="utf-8"))) == 3


GOOD = [9e99, [["Boa", ["A"], 1, "uri:a", ""]]]


@pytest.mark.parametrize("content", [b"", b"{quebrado", b"\xff\xfe\x00", b"[]", b"null", b"[" * 100_000, *(
    json.dumps({"timidez": entry}).encode() for entry in [
        None, 5, [], ["ontem", []], [0], GOOD, [None, GOOD[1]], *([1e9, hits] for hits in [
            None, 5, "abc", [], [None], [[]], [[1, ["A"], 1, "u", ""]], [["B", "A", 1, "u", ""]], [["B", [1], 1, "u", ""]],
            [["B", ["A"], "1", "u", ""]], [["B", ["A"], 1, None, ""]], [["B", ["A"], 1, "u", None]]])])])
def test_arquivo_estragado_vale_como_vazio_e_volta_a_guardar(path, monkeypatch, content):
    monkeypatch.setattr(search_cache.time, "time", lambda: 1e9)
    path.write_bytes(content)
    assert SearchCache(path).get("Timidez") is None
    stored(path)
    assert SearchCache(path).get("Timidez") == HIT


def test_uso_ao_mesmo_tempo(path, monkeypatch):
    monkeypatch.setattr(search_cache, "MAX_ENTRIES", 20)
    cache, errors = SearchCache(path), []

    def work(name):
        try:
            for number in range(50):
                cache.put(f"{name} {number}", HIT)
                cache.get(f"{name} {number - 1}")
                cache.save()
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=work, args=(name,)) for name in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors and len(json.loads(path.read_text(encoding="utf-8"))) == 20
