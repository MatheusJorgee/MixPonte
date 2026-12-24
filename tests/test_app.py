import functools
import re
import threading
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
    monkeypatch.setattr(spotify, "get_token", lambda *args: ("token", "refresh"))
    web.STATE.clear()
    return fake


@pytest.fixture
def client(fake):
    return new_client()


def new_client():
    """Um por thread."""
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
    for _ in range(2):
        assert "playlist/abc" in post(client, "/create", mix=mix, certa=["0"]).text
    assert "playlist/abc" in client.get("/review").text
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


def test_revisao_lenta_nao_sobrescreve_mix_novo(client, fake, monkeypatch):
    other = [Track("Outra", ["Alguem"], 100)]
    monkeypatch.setitem(FOUND, "Outra", [Track("Outra", ["Alguem"], 100, "uri:outra")])
    login(client)
    newer = []

    def search(token, query):
        if not newer:  # no meio da busca do mix A, o usuário cola o mix B e revisa
            newer.append(None)
            monkeypatch.setattr(web, "read_mix", lambda video: other)
            post(client, "/mix", link=LINK)
            newer[0] = re.search(r'name="mix" value="([^"]+)"', client.get("/review").text)[1]
        return fake.search(token, query)

    monkeypatch.setattr(spotify, "search", search)
    client.get("/review")
    post(client, "/create", mix=newer[0], certa=["0"])
    assert [uris for _, _, uris in fake.created] == [["uri:outra"]]


class Slow:
    """create_playlist que fica parado até release()."""
    def __init__(self, fake, monkeypatch, error=None):
        self.entered, self.go, self.calls = threading.Event(), threading.Event(), 0

        def create_playlist(*args):
            self.calls += 1
            self.entered.set()
            assert self.go.wait(5)
            if error:
                raise error
            return fake.create_playlist(*args)

        monkeypatch.setattr(spotify, "create_playlist", create_playlist)

    def submit(self, mix):
        """/create em outra thread; devolve (thread, respostas)."""
        responses = []
        client = new_client()
        thread = threading.Thread(target=lambda: responses.append(post(client, "/create", mix=mix, certa=["0"])),
                                  daemon=True)
        thread.start()
        return thread, responses

    def release(self, *submits):
        self.go.set()
        for thread, _ in submits:
            thread.join(5)
        return [responses[0].text for _, responses in submits]


def test_nada_e_oferecido_enquanto_cria(client, fake, monkeypatch):
    _, mix = review(client)
    slow = Slow(fake, monkeypatch)
    first = slow.submit(mix)
    assert slow.entered.wait(5)
    during_review = client.get("/review").text
    during_mix = post(client, "/mix", link=LINK).text
    page, = slow.release(first)
    for text in [during_review, during_mix]:
        assert "sendo criada" in text and "Criar playlist privada" not in text
    assert "playlist/abc" in page and slow.calls == 1


def test_clique_duplo_termina_no_link(client, fake, monkeypatch):
    _, mix = review(client)
    slow = Slow(fake, monkeypatch)
    first = slow.submit(mix)
    assert slow.entered.wait(5)
    second = slow.submit(mix)
    second[0].join(0.3)
    pages = slow.release(first, second)
    assert all("playlist/abc" in page for page in pages) and slow.calls == 1


def test_clique_duplo_com_falha_nao_tenta_de_novo(client, fake, monkeypatch):
    _, mix = review(client)
    slow = Slow(fake, monkeypatch, spotify.SpotifyError("Não foi possível falar com o Spotify."))
    first = slow.submit(mix)
    assert slow.entered.wait(5)
    second = slow.submit(mix)
    second[0].join(0.3)
    pages = slow.release(first, second)
    assert all("Confira no Spotify" in page for page in pages) and slow.calls == 1


@pytest.mark.parametrize("error", [spotify.SpotifyError("Não foi possível falar com o Spotify."),
                                   spotify.SpotifyError("O Spotify respondeu com erro 500.", 500),
                                   RuntimeError("x"), KeyError("id")])
def test_falha_ao_criar_manda_conferir(client, fake, error):
    _, mix = review(client)
    fake.create_error = error
    assert "Confira no Spotify" in post(client, "/create", mix=mix, certa=["0"]).text


def test_musica_do_mix_faz_parte_do_rotulo(client):
    html, _ = review(client)
    labels = re.findall(r'<label class="pick"><input type="checkbox".*?</label>', html, re.S)
    assert labels and all("No mix:" in label for label in labels)


def contrast(a, b):
    def luminance(color):
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    low, high = sorted([luminance(a), luminance(b)])
    return (high + 0.05) / (low + 0.05)


def test_borda_do_campo_tem_contraste(client):
    css = client.get("/").text
    colors = dict(re.findall(r"--(\w+):(#[0-9a-f]{6})", css))
    border = colors[re.search(r"input\[type=text\][^}]*border:2px solid var\(--(\w+)\)", css)[1]]
    assert contrast(border, colors["paper"]) >= 3 and contrast(border, "#ffffff") >= 3


@pytest.mark.parametrize("request_,status", [
    (lambda c: c.get("/nada"), 404), (lambda c: c.get("/create"), 405),
    (lambda c: c.post("/create"), 400), (lambda c: c.get("/", headers={"Host": "evil.com"}), 400)])
def test_paginas_de_erro_em_portugues(client, request_, status):
    response = request_(client)
    assert response.status_code == status
    assert 'lang="pt-BR"' in response.text and "Voltar ao início" in response.text


def test_conferir_tambem_busca_so_pelo_titulo(client, fake, monkeypatch):
    live = Track("Timidez - Ao Vivo", ["Cavalo de Pau"], 190, "uri:live")
    exact = Track("Timidez", ["Cavalo de Pau"], 190, "uri:exata")
    queries = []

    def search(token, query):
        queries.append(query)
        return [live] if query == "Timidez Cavalo de Pau" else [live, exact]

    monkeypatch.setattr(spotify, "search", search)
    result = web.find("token", MIX[0])
    assert queries == ["Timidez Cavalo de Pau", "Timidez"]
    assert result["status"] == "certa"
    assert [c.uri for c in result["candidates"]] == ["uri:exata", "uri:live"]  # sem repetir


def test_certa_nao_busca_de_novo(client, fake):
    web.find("token", MIX[0])
    assert fake.queries == ["Timidez Cavalo de Pau"]


@pytest.mark.parametrize("link,error", [(LINK, RuntimeError("O YouTube não respondeu como esperado.")),
                                        ("abc", None)])
def test_leitura_nova_que_falha_nao_oferece_o_mix_anterior(client, fake, link, error):
    login(client)
    assert "mix já lido" in client.get("/").text
    fake.read_error = error
    assert "mix já lido" not in post(client, "/mix", link=link).text
    assert "mix já lido" not in client.get("/").text
