"""Modo demonstração: nada sai para o Spotify nem para o YouTube, e nada real é lido ou gravado."""
import io
import re
from urllib.parse import urlsplit

import pytest
import requests

import app
from mixponte import demo, lookup, sessions, spotify, storage, web
from mixponte.search_cache import SearchCache

BASE = "http://127.0.0.1:8888"
LINK = "https://youtube.com/watch?v=abcdefghijk"
ENGLISH = {"Accept-Language": "en-US,en;q=0.9"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    def proibido(*args, **kw):
        raise AssertionError("o modo demonstração tentou acessar a rede")

    monkeypatch.setattr(requests, "request", proibido)
    monkeypatch.setattr(requests, "get", proibido)
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "cliente-real")
    monkeypatch.setitem(web.app.jinja_env.globals, "demo", False)
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path / "real")  # os três "arquivos de verdade"
    monkeypatch.setattr(storage, "LOG_FILE", tmp_path / "real.jsonl")
    monkeypatch.setattr(lookup, "SEARCHES", SearchCache(tmp_path / "real.json"))
    sessions.SESSIONS.clear()
    demo.install(monkeypatch.setattr, pause=0)
    web.app.jinja_env.cache.clear()  # os moldes importados guardam o valor de `demo`
    yield web.app.test_client()
    web.app.jinja_env.cache.clear()


def create_from_link(client, headers=None):
    """Cola, passa pelo login de mentira, confere e cria: devolve (prévia, resultado)."""
    get = lambda url: client.get(url, base_url=BASE, headers=headers)
    send = lambda url, **data: client.post(url, base_url=BASE, headers=headers, data=data)
    token = lambda html: re.search(r'name="csrf" value="([^"]+)"', html)[1]
    login = send("/mix", csrf=token(get("/").text), text=LINK).location
    if urlsplit(login).path == "/callback":  # quem já entrou vai direto para a revisão
        get(login)
    review = get("/review").text
    mix = re.search(r'name="mix" value="([^"]+)"', review)[1]
    picked = re.findall(r'name="certa" value="(\d+)" checked', review)
    return review, send("/create", csrf=token(review), mix=mix, certa=picked).text


def test_percorre_o_app_inteiro_sem_rede(client, tmp_path):
    review, result = create_from_link(client)
    assert "Modo demonstração" in review and "Lua de Barro" in review and "Playlist privada criada" in result
    assert 'href="https://open.spotify.com' not in result  # não há playlist de verdade para abrir
    history = client.get("/historico", base_url=BASE).text
    assert "/static/demo/" in history and 'href="https://open.spotify.com' not in history
    assert not list(tmp_path.glob("real*"))  # nada gravado nos arquivos de verdade


def test_em_ingles_as_musicas_tambem_sao_em_ingles(client):
    review, _ = create_from_link(client, ENGLISH)
    assert "Clay Moon" in review and "Demo mode" in review and "Lua de Barro" not in review


def test_cookie_proprio_nao_derruba_o_login_de_verdade(client):
    assert client.get("/", base_url=BASE).headers["Set-Cookie"].startswith("mixponte-demo=")


def test_capas_de_exemplo_existem(client):
    for number in range(4):
        assert client.get(f"/static/demo/{number}.svg", base_url=BASE).status_code == 200


def test_busca_a_mao_nao_liga_para_maiusculas():
    assert demo.results("lua de barro")[0].title == "Lua de Barro" and demo.results("cantiga sem nome") == []


def test_bind_do_env_nao_abre_o_app_do_computador_para_a_rede(monkeypatch):
    monkeypatch.setenv("BIND", "0.0.0.0")
    monkeypatch.delenv("MIXPONTE_CONTAINER", raising=False)
    assert app.local_host() == "127.0.0.1"


def test_um_visitante_nao_ve_as_playlists_do_outro(client):
    create_from_link(client)
    assert "Mix: Lua de Barro" in client.get("/historico", base_url=BASE).text
    other = web.app.test_client()  # só entra, sem criar nada
    token = re.search(r'name="csrf" value="([^"]+)"', other.get("/", base_url=BASE).text)[1]
    other.get(other.post("/mix", base_url=BASE, data={"csrf": token, "text": LINK}).location, base_url=BASE)
    assert "Lua de Barro" not in other.get("/historico", base_url=BASE).text


def test_a_segunda_playlist_nao_apaga_a_primeira(client):
    create_from_link(client)
    create_from_link(client, ENGLISH)
    history = client.get("/historico", base_url=BASE).text
    assert "Mix: Lua de Barro" in history and "Mix: Clay Moon" in history


def test_capa_grande_nao_fica_na_memoria(client):
    review, _ = create_from_link(client)
    token = re.search(r'name="csrf" value="([^"]+)"', review)[1]
    mix = re.search(r'name="mix" value="([^"]+)"', review)[1]
    big = b"\xff\xd8\xff" + b"x" * spotify.MAX_COVER
    client.post("/cover", base_url=BASE, content_type="multipart/form-data",
                data={"csrf": token, "mix": mix, "cover": (io.BytesIO(big), "capa.jpg")})
    assert not any(state.get("job", {}).get("done", {}).get("cover") for state in sessions.SESSIONS.values())


@pytest.mark.parametrize("value", ["", "0", "false"])
def test_so_o_1_abre_o_app_para_fora_do_computador(monkeypatch, value):
    monkeypatch.setenv("MIXPONTE_CONTAINER", value)
    assert app.local_host() == "127.0.0.1"


def test_opcao_digitada_errada_nao_abre_o_app_de_verdade(monkeypatch):
    monkeypatch.setattr(app.sys, "argv", ["app.py", "--Demo"])
    with pytest.raises(SystemExit, match="--Demo"):
        app.main()


def test_o_que_nao_foi_trocado_tambem_nao_sai_do_computador(client):
    assert spotify._call("GET", "https://api.spotify.com/v1/qualquer-coisa") is None


def test_a_opcao_demo_liga_o_modo_antes_do_servidor(monkeypatch):
    done = []

    class Fake:
        def __init__(self, *args, **kw):
            done.append("servidor")

        def serve_forever(self):
            pass

    monkeypatch.setattr(app.demo, "install", lambda: done.append("demo"))
    monkeypatch.setattr(app, "Server", Fake)
    monkeypatch.setattr(app.sys, "argv", ["app.py", "--demo"])
    app.main()
    assert done == ["demo", "servidor"]
