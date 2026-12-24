import functools
import re
from urllib.parse import parse_qs, urlsplit

import pytest

import app as web
import spotify
from matching import Track

LINK = "https://youtube.com/playlist?list=RDctETsCsIRgk"
BASE = "http://127.0.0.1:8888"
MIX = [Track("Timidez", ["Cavalo de Pau"], 190), Track("Naquela Mesa", ["Nelson"], 200),
       Track("Sumida", ["Ninguem"], 100), Track("Xote <b>", ["Falamansa"], 180)]
FOUND = {"Timidez": [Track("Timidez", ["Cavalo de Pau"], 192, "uri:timidez")],
         "Naquela Mesa": [Track("Naquela Mesa", ["Nelson"], 260, "uri:mesa")],
         "Xote <b>": [Track("Xote <b>", ["Falamansa"], 181, "uri:xote")]}


class Fake:
    """Substitui youtube.read_mix e as chamadas de rede do spotify."""
    def __init__(self):
        self.queries, self.created = [], []
        self.search_error = self.create_error = self.read_error = None

    def read_mix(self, video_id):
        if self.read_error:
            raise self.read_error
        return MIX

    def search(self, token, query):
        if self.search_error:
            raise self.search_error
        self.queries.append(query)
        return next((found for title, found in FOUND.items() if query.startswith(title)), [])

    def create_playlist(self, token, name, uris):
        if self.create_error:
            raise self.create_error
        self.created.append((token, name, uris))
        return "https://open.spotify.com/playlist/abc", len(uris)


@pytest.fixture
def fake(monkeypatch):
    fake = Fake()
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "cliente")
    monkeypatch.setattr(web, "read_mix", fake.read_mix)
    monkeypatch.setattr(spotify, "search", fake.search)
    monkeypatch.setattr(spotify, "create_playlist", fake.create_playlist)
    monkeypatch.setattr(spotify, "get_token", lambda *args: "token")
    web.STATE.clear()
    return fake


@pytest.fixture
def client(fake):
    client = web.app.test_client()
    client.get = functools.partial(client.get, base_url=BASE)
    client.post = functools.partial(client.post, base_url=BASE)
    return client


def post(client, url, **data):
    return client.post(url, data={"csrf": web.CSRF, **data})


def login(client):
    """Cola o link e volta do Spotify."""
    response = post(client, "/mix", link=LINK)
    state = parse_qs(urlsplit(response.location).query)["state"][0]
    return client.get(f"/callback?code=c&state={state}")


def review(client):
    login(client)
    html = client.get("/review").text
    return html, re.search(r'name="mix" value="([^"]+)"', html)[1]


def test_fluxo_completo(client, fake):
    assert login(client).location == "/review"
    html = client.get("/review").text
    for heading in ["Certas", "Conferir", "Não encontradas"]:
        assert heading in html
    assert "Xote &lt;b&gt;" in html and "Xote <b>" not in html
    assert "3:20" in html and "4:20" in html  # duração da origem e do candidato
    assert "Sumida Ninguem" in fake.queries and "Sumida" in fake.queries  # repete só com o título
    mix = re.search(r'name="mix" value="([^"]+)"', html)[1]
    # enviados fora de ordem: vale a ordem do mix
    done = post(client, "/create", mix=mix, certa=["3", "0"], escolha1="0")
    assert fake.created[0][0] == "token"
    assert fake.created[0][2] == ["uri:timidez", "uri:mesa", "uri:xote"]
    assert "https://open.spotify.com/playlist/abc" in done.text and "Sumida" in done.text


def test_conferir_sem_escolha_nao_entra(client, fake):
    _, mix = review(client)
    post(client, "/create", mix=mix, certa=["0", "1"], escolha1="")
    assert fake.created[0][2] == ["uri:timidez"]


def test_envio_repetido_nao_duplica(client, fake):
    _, mix = review(client)
    post(client, "/create", mix=mix, certa=["0"])
    assert post(client, "/create", mix=mix, certa=["0"]).location == "/"
    assert len(fake.created) == 1


def test_revisao_antiga_nao_vale_para_mix_novo(client, fake):
    _, old = review(client)
    post(client, "/mix", link=LINK)
    client.get("/review")
    assert post(client, "/create", mix=old, certa=["0"]).location == "/"
    assert not fake.created


def test_nada_marcado(client, fake):
    _, mix = review(client)
    response = post(client, "/create", mix=mix)
    assert response.location == "/review"
    assert "Marque pelo menos uma música" in client.get("/review").text
    assert not fake.created


@pytest.mark.parametrize("url", ["/mix", "/create"])
def test_sem_csrf(client, fake, url):
    assert client.post(url, data={"link": LINK}).status_code == 400
    assert client.post(url, data={"link": LINK, "csrf": "é"}).status_code == 400


def test_host_estranho(client):
    assert client.get("/", headers={"Host": "evil.com"}).status_code == 400


@pytest.mark.parametrize("method,url,notice", [
    ("post", "/create", "Essa revisão não vale mais"),
    ("get", "/review", "Cole o link de um mix para começar")])
def test_sem_estado(client, method, url, notice):
    response = post(client, url) if method == "post" else client.get(url)
    assert response.location == "/"
    assert notice in client.get("/").text


def test_callback_recusado(client):
    post(client, "/mix", link=LINK)
    response = client.get("/callback?error=access_denied", follow_redirects=True)
    assert "não foi autorizado" in response.text
    assert "token" not in web.STATE


@pytest.mark.parametrize("query", ["code=c&state=errado", "code=c", ""])
def test_callback_state_errado(client, query):
    post(client, "/mix", link=LINK)
    response = client.get(f"/callback?{query}", follow_redirects=True)
    assert "Não foi possível confirmar o login" in response.text
    assert "token" not in web.STATE


@pytest.mark.parametrize("step", ["search", "create"])
def test_401_pede_login_de_novo(client, fake, step):
    _, mix = review(client)
    error = spotify.SpotifyError("O Spotify respondeu com erro 401.", 401)
    if step == "search":
        post(client, "/mix", link=LINK)
        fake.search_error = error
        response = client.get("/review")
    else:
        fake.create_error = error
        response = post(client, "/create", mix=mix, certa=["0"])
    assert "token" not in web.STATE
    assert "Entrar no Spotify" in response.text and "accounts.spotify.com/authorize" in response.text


@pytest.mark.parametrize("error,message", [
    (spotify.SpotifyError("O Spotify pediu uma pausa longa.", 429), "pausa longa"),
    (KeyError("tracks"), "Algo não saiu como esperado"),
    (TypeError("x"), "Algo não saiu como esperado")])
def test_erro_na_busca_vira_mensagem(client, fake, error, message):
    fake.search_error = error
    login(client)
    response = client.get("/review")
    assert response.status_code != 500 and message in response.text
    assert 'href="/review"' in response.text  # dá para tentar de novo


def test_erro_ao_criar_preserva_a_revisao(client, fake):
    _, mix = review(client)
    fake.create_error = KeyError("external_urls")
    assert "Algo não saiu como esperado" in post(client, "/create", mix=mix, certa=["0"]).text
    fake.create_error = None
    assert post(client, "/create", mix=mix, certa=["0"]).status_code == 200
    assert len(fake.created) == 1


def test_criacao_parcial(client, fake):
    _, mix = review(client)
    fake.create_error = spotify.PartialError("O Spotify respondeu com erro 500.", 500,
                                             "https://open.spotify.com/playlist/meia", 0)
    html = post(client, "/create", mix=mix, certa=["0"]).text
    assert "https://open.spotify.com/playlist/meia" in html and "0 de 1" in html


def test_erro_do_youtube(client, fake):
    fake.read_error = RuntimeError("O YouTube não respondeu como esperado.")
    response = post(client, "/mix", link=LINK)
    assert response.status_code != 500 and "O YouTube não respondeu como esperado." in response.text


def test_link_invalido(client):
    assert "Cole o link de um mix de música" in post(client, "/mix", link="abc").text


def test_sem_client_id(client, fake, monkeypatch):
    monkeypatch.delenv("SPOTIFY_CLIENT_ID")
    assert "SPOTIFY_CLIENT_ID" in client.get("/").text
    response = post(client, "/mix", link=LINK)
    assert response.status_code == 200 and "SPOTIFY_CLIENT_ID" in response.text
