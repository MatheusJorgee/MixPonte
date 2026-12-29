"""O botão de idioma vale mais que a preferência do navegador."""
import pytest

from mixponte import sessions, web

BASE = "http://127.0.0.1:8888"
ENGLISH = {"Accept-Language": "en-US,en;q=0.9"}
PHRASE = {"pt": "Cole um link, uma lista ou uma música.", "en": "Paste a link, a list or a song."}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "cliente")
    sessions.SESSIONS.clear()
    return web.app.test_client()


@pytest.mark.parametrize("code, headers", [("en", {}), ("pt", ENGLISH)])
def test_escolha_vence_o_navegador(client, code, headers):
    assert client.get(f"/idioma/{code}", base_url=BASE, headers=headers).location == "/"
    assert PHRASE[code] in client.get("/", base_url=BASE, headers=headers).text


def test_volta_para_a_mesma_tela_e_nunca_para_fora(client):
    assert client.get("/idioma/en?volta=/historico", base_url=BASE).location == "/historico"
    for outside in ("https://example.com", "//example.com", "/logout"):
        assert client.get(f"/idioma/en?volta={outside}", base_url=BASE).location == "/"


def test_o_botao_oferece_o_outro_idioma(client):
    assert 'href="/idioma/en?volta=/"' in client.get("/", base_url=BASE).text
    assert 'href="/idioma/pt?volta=/"' in client.get("/", base_url=BASE, headers=ENGLISH).text


def test_idioma_desconhecido_nao_existe(client):
    assert client.get("/idioma/xx", base_url=BASE).status_code == 404


def test_palavra_escrita_pelo_css_tem_versao_em_ingles(client):
    css = client.get("/static/css/style.css", base_url=BASE).text
    for selector in (r".group > summary::after", r".group[open] > summary::after"):
        assert f":root:lang(en) {selector} {{ content:" in css, selector
