import ast
import csv
import functools
import io
import re
import json
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from werkzeug.serving import make_server

from mixponte.search_cache import SearchCache
import app as launcher
from mixponte import config, downloads, history, i18n, lookup, matching, playlists, security, sessions, spotify, storage, web, youtube
from mixponte.matching import Track, classify, read_list

ROOT = Path(__file__).resolve().parent.parent
LINK = "https://youtube.com/playlist?list=RDctETsCsIRgk"
BASE = "http://127.0.0.1:8888"
JPEG = b"\xff\xd8\xffcapa"
MIX = [Track("Timidez", ["Cavalo de Pau"], 190), Track("Naquela Mesa", ["Nelson"], 200),
       Track("Sumida", ["Ninguem"], 100), Track("Xote <b>", ["Falamansa"], 180)]
FOUND = {"Timidez": [Track("Timidez", ["Cavalo de Pau"], 192, "uri:timidez")],
         "Naquela Mesa": [Track("Naquela Mesa - Remix", ["Nelson"], 260, "uri:mesa")],
         "Xote <b>": [Track("Xote <b>", ["Falamansa"], 181, "uri:xote")]}


SID = "s" * 43


class Fake:
    """Substitui youtube.read_mix e as chamadas de rede do spotify."""
    def __init__(self):
        self.queries, self.created = [], []
        self.added, self.renamed, self.covers, self.downloads, self.refreshed = [], [], [], [], []
        self.names, self.mixes, self.name_error = [], [], None
        self.search_error = self.create_error = self.read_error = None
        self.add_error = self.cover_error = self.refresh_error = self.download_error = None

    def read_mix(self, video_id):
        if self.read_error:
            raise self.read_error
        self.mixes.append(video_id)
        return MIX

    def find_song(self, text):
        self.names.append(text)
        if self.name_error:
            raise self.name_error
        return "ctETsCsIRgk", "Timidez", ["Cavalo de Pau"]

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

    def add_items(self, token, playlist_id, uris):
        if self.add_error:
            raise self.add_error
        self.added.append((playlist_id, uris))
        return len(uris)

    def rename_playlist(self, token, playlist_id, name):
        if not name.strip():
            raise spotify.SpotifyError("Escreva um nome para a playlist.")
        self.renamed.append((playlist_id, name))

    def set_cover(self, token, playlist_id, jpeg):
        if self.cover_error:
            raise self.cover_error
        self.covers.append((playlist_id, jpeg))

    def refresh(self, client_id, refresh_token):
        self.refreshed.append(refresh_token)
        if self.refresh_error:
            raise self.refresh_error
        return "renovado", refresh_token

    def get(self, url, **kw):
        self.downloads.append((url, kw))
        if self.download_error:
            raise self.download_error
        return SimpleNamespace(status_code=200, content=JPEG)


@pytest.fixture(autouse=True)
def searches(monkeypatch, tmp_path):
    """Nenhum teste usa as buscas guardadas de verdade."""
    monkeypatch.setattr(lookup, "SEARCHES", SearchCache(tmp_path / ".buscas.json"), raising=False)
    return lookup.SEARCHES


@pytest.fixture
def fake(monkeypatch, tmp_path):
    fake = Fake()
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "cliente")
    security.POSTS.clear()
    monkeypatch.setattr(youtube, "read_mix", fake.read_mix)
    monkeypatch.setattr(youtube, "find_song", fake.find_song, raising=False)
    for name in ["search", "create_playlist", "add_items", "rename_playlist", "set_cover", "refresh"]:
        monkeypatch.setattr(spotify, name, getattr(fake, name))
    monkeypatch.setattr(playlists.requests, "get", fake.get)
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path / ".contas")
    monkeypatch.setattr(sessions, "new_sid", lambda: SID)
    monkeypatch.setattr(spotify, "me", lambda token: ("usuario", "Ana <b>"))
    monkeypatch.setattr(storage, "LOG_FILE", tmp_path / ".resultados.jsonl")
    monkeypatch.setattr(spotify, "get_token", lambda *args: ("token", "refresh"))
    sessions.SESSIONS.clear()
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
    return client.post(url, data={"csrf": sessions.csrf_for(SID), **data})


def login(client):
    """Cola o link e volta do Spotify."""
    response = post(client, "/mix", text=LINK)
    state = parse_qs(urlsplit(response.location).query)["state"][0]
    return client.get(f"/callback?code=c&state={state}")


def mix_id(html):
    return re.search(r'name="mix" value="([^"]+)"', html)[1]


def checked(preview):
    return re.findall(r'name="certa" value="(\d+)" checked', preview)


def confirm(client, preview=None, **data):
    """Clica em "Criar playlist privada" na prévia como ela veio."""
    preview = preview or client.get("/review").text
    return post(client, "/create", mix=mix_id(preview), **{"certa": checked(preview), **data})


def done(client):
    """Cola, confere a prévia e confirma: devolve (página do resultado, id do mix)."""
    login(client)
    html = confirm(client).text
    return html, mix_id(html)


@pytest.fixture
def doubtful(monkeypatch):
    """Nenhuma "certa": só entra o que for escolhido."""
    for title, found in list(FOUND.items()):
        track = found[0]
        monkeypatch.setitem(FOUND, title, [Track(track.title + " - Remix", track.artists, 900, track.uri)])


def review(client):
    """Prévia sem nenhuma certa (usar com doubtful)."""
    login(client)
    html = client.get("/review").text
    return html, mix_id(html)


def test_so_o_clique_cria_e_so_com_as_certas(client, fake):
    assert login(client).location == "/review"
    preview = client.get("/review").text
    assert "Criar playlist privada" in preview and ">Mix: Timidez</textarea>" in preview
    assert checked(preview) == ["0", "3"] and not fake.created
    html = confirm(client, preview).text
    assert [(token, name, uris) for token, name, uris in fake.created] == [
        ("token", "Mix: Timidez", ["uri:timidez", "uri:xote"])]
    assert "https://open.spotify.com/playlist/abc" in html and "Playlist privada criada" in html and "2 <small>de 4</small>" in html
    for heading in ["Conferir (1)", "Não encontradas (1)"]:
        assert heading in html
    assert "Xote <b>" not in html and "Sumida" in html
    assert "3:20" in html and "4:20" in html  # duração da origem e do candidato
    assert "Sumida Ninguem" in fake.queries and "Sumida" in fake.queries  # repete só com o título
    assert not re.search(r'value="0"[^>]*checked', html)  # nada marcado para acrescentar


def test_recarregar_nao_duplica(client, fake):
    done(client)
    for _ in range(2):
        assert "playlist/abc" in client.get("/review").text
    assert len(fake.created) == 1


def test_colar_o_mesmo_mix_de_novo_mostra_o_resultado(client, fake):
    done(client)
    assert post(client, "/mix", text=LINK).location == "/review"
    assert "playlist/abc" in client.get("/review").text
    assert len(fake.created) == 1


def test_sem_certa_nao_cria(client, fake, doubtful):
    html, _ = review(client)
    assert "Criar playlist privada" in html and not fake.created


def test_revisao_manual(client, fake, doubtful):
    _, mix = review(client)
    # enviados fora de ordem: vale a ordem do mix
    html = post(client, "/create", mix=mix, escolha3="0", escolha0="0", escolha1="").text
    assert fake.created[0][2] == ["uri:timidez", "uri:xote"]
    assert "playlist/abc" in html
    assert "playlist/abc" in post(client, "/create", mix=mix, escolha0="0").text
    assert len(fake.created) == 1


def test_revisao_antiga_nao_vale_para_mix_novo(client, fake, doubtful):
    _, old = review(client)
    post(client, "/mix", text=LINK)
    client.get("/review")
    assert post(client, "/create", mix=old, escolha0="0").location == "/"
    assert not fake.created


def test_nada_marcado(client, fake, doubtful):
    _, mix = review(client)
    response = post(client, "/create", mix=mix)
    assert response.location == "/review"
    assert "Marque pelo menos uma música" in client.get("/review").text
    assert not fake.created


@pytest.mark.parametrize("url", ["/mix", "/create", "/search", "/add", "/rename", "/cover", "/logout"])
def test_sem_csrf(client, fake, url):
    assert client.post(url, data={"text": LINK}).status_code == 400
    assert client.post(url, data={"text": LINK, "csrf": "é"}).status_code == 400


def test_host_estranho(client):
    assert client.get("/", headers={"Host": "evil.com"}).status_code == 400


@pytest.mark.parametrize("method,url,notice", [
    ("post", "/create", "Essa revisão não vale mais"),
    ("get", "/review", "Cole um link ou uma lista para começar")])
def test_sem_estado(client, method, url, notice):
    response = post(client, url) if method == "post" else client.get(url)
    assert response.location == "/"
    assert notice in client.get("/").text


def test_callback_recusado(client):
    post(client, "/mix", text=LINK)
    state = sessions.SESSIONS[SID]["oauth_state"]
    response = client.get(f"/callback?error=access_denied&state={state}", follow_redirects=True)
    assert "não foi autorizado" in response.text
    assert "token" not in sessions.SESSIONS[SID]


@pytest.mark.parametrize("query", ["code=c&state=errado", "code=c", ""])
def test_callback_state_errado(client, query):
    post(client, "/mix", text=LINK)
    response = client.get(f"/callback?{query}", follow_redirects=True)
    assert "Não foi possível confirmar o login" in response.text
    assert "token" not in sessions.SESSIONS[SID]


@pytest.mark.parametrize("step", ["search", "create"])
def test_401_pede_login_e_depois_continua(client, fake, step):
    error = spotify.SpotifyError("O Spotify respondeu com erro 401.", 401)
    setattr(fake, f"{step}_error", error)
    login(client)
    response = client.get("/review") if step == "search" else confirm(client)
    assert "token" not in sessions.SESSIONS[SID]
    assert "Entrar no Spotify" in response.text and "accounts.spotify.com/authorize" in response.text
    setattr(fake, f"{step}_error", None)
    preview = client.get("/review").text
    assert not fake.created  # entrar de novo não cria nada sozinho
    assert "playlist/abc" in confirm(client, preview).text
    assert len(fake.created) == 1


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


def test_erro_ao_criar_nao_tenta_sozinho_de_novo(client, fake):
    fake.create_error = KeyError("external_urls")
    login(client)
    assert "Algo não saiu como esperado" in confirm(client).text
    fake.create_error = None
    html = client.get("/review").text  # recarregar mostra a prévia, sem criar
    assert "Criar playlist privada" in html and "Confira no Spotify" in html and not fake.created
    post(client, "/mix", text=LINK)  # colar o mesmo link também não cria sozinho
    assert "Criar playlist privada" in client.get("/review").text and not fake.created
    assert post(client, "/create", mix=mix_id(html), certa=["0"]).status_code == 200
    assert len(fake.created) == 1


def test_criacao_parcial(client, fake):
    fake.create_error = spotify.PartialError("O Spotify respondeu com erro 500.", 500,
                                             "https://open.spotify.com/playlist/meia", 1)
    login(client)
    html = confirm(client).text
    assert "https://open.spotify.com/playlist/meia" in html and "Entraram 1 de 2" in html and "incompleta" in html
    post(client, "/add", mix=mix_id(html), certa=["0", "3"])  # o que já entrou não volta
    assert fake.added == [("meia", ["uri:xote"])]
    assert "incompleta" not in client.get("/review").text


def test_erro_do_youtube(client, fake):
    fake.read_error = RuntimeError("O YouTube não respondeu como esperado.")
    response = post(client, "/mix", text=LINK)
    assert response.status_code != 500 and "O YouTube não respondeu como esperado." in response.text


def test_link_invalido(client):
    assert "Não consigo usar esse link" in post(client, "/mix", text="https://youtube.com/watch?v=ctETsCsIRgk&list=WL").text


def test_sem_client_id(client, fake, monkeypatch):
    monkeypatch.delenv("SPOTIFY_CLIENT_ID")
    assert "SPOTIFY_CLIENT_ID" in client.get("/").text
    response = post(client, "/mix", text=LINK)
    assert response.status_code == 200 and "SPOTIFY_CLIENT_ID" in response.text


def test_revisao_lenta_nao_sobrescreve_mix_novo(client, fake, monkeypatch):
    other = [Track("Outra", ["Alguem"], 100)]
    monkeypatch.setitem(FOUND, "Outra", [Track("Outra", ["Alguem"], 100, "uri:outra")])
    login(client)
    newer = []

    def search(token, query):
        if not newer:  # no meio da busca do mix A, o usuário cola o mix B e revisa
            newer.append(None)
            monkeypatch.setattr(youtube, "read_mix", lambda video: other)
            post(client, "/mix", text=LINK)
            newer[0] = client.get("/review").text
        return fake.search(token, query)

    monkeypatch.setattr(spotify, "search", search)
    assert client.get("/review").location == "/review"  # a busca velha é descartada
    assert not fake.created
    confirm(client, newer[0])
    assert [uris for _, _, uris in fake.created] == [["uri:outra"]]


class Slow:
    """Uma chamada do spotify que fica parada até release()."""
    def __init__(self, fake, monkeypatch, error=None, name="create_playlist"):
        self.entered, self.go, self.calls = threading.Event(), threading.Event(), 0

        def slow(*args):
            self.calls += 1
            self.entered.set()
            assert self.go.wait(5)
            if error:
                raise error
            return getattr(fake, name)(*args)

        monkeypatch.setattr(spotify, name, slow)

    def submit(self, mix, url="/create", **data):
        """POST (ou GET, sem mix) em outra thread; devolve (thread, respostas)."""
        responses = []
        client = new_client()
        send = (lambda: client.get(url)) if mix is None else (lambda: post(client, url, mix=mix, **data))
        thread = threading.Thread(target=lambda: responses.append(send()), daemon=True)
        thread.start()
        return thread, responses

    def release(self, *submits):
        self.go.set()
        for thread, _ in submits:
            thread.join(5)
        return [responses[0].text for _, responses in submits]


def test_nada_e_oferecido_enquanto_cria(client, fake, monkeypatch):
    login(client)
    preview = client.get("/review").text
    slow = Slow(fake, monkeypatch)
    first = slow.submit(mix_id(preview), certa=checked(preview))
    assert slow.entered.wait(5)
    during_review = client.get("/review").text
    during_mix = post(client, "/mix", text=LINK).text
    page, = slow.release(first)
    for text in [during_review, during_mix]:
        assert "sendo criada" in text and "Criar playlist privada" not in text
    assert "playlist/abc" in page and slow.calls == 1


def test_duas_buscas_ao_mesmo_tempo_criam_uma_playlist(client, fake, monkeypatch):
    login(client)
    slow = Slow(fake, monkeypatch)
    slow.go.set()
    previews = slow.release(slow.submit(None, "/review"), slow.submit(None, "/review"))
    assert slow.calls == 0
    mix = mix_id(client.get("/review").text)
    # quem chega durante a busca do outro recebe a tela de espera, sem ficar parado no servidor
    assert all("Procurando no Spotify" in page or mix_id(page) == mix for page in previews)
    pages = slow.release(slow.submit(mix, certa=["0"]), slow.submit(mix, certa=["0"]))
    assert all("playlist/abc" in page for page in pages) and slow.calls == 1


def test_clique_duplo_termina_no_link(client, fake, monkeypatch, doubtful):
    _, mix = review(client)
    slow = Slow(fake, monkeypatch)
    first = slow.submit(mix, escolha0="0")
    assert slow.entered.wait(5)
    second = slow.submit(mix, escolha0="0")
    second[0].join(0.3)
    pages = slow.release(first, second)
    assert all("playlist/abc" in page for page in pages) and slow.calls == 1


def test_clique_duplo_com_falha_nao_tenta_de_novo(client, fake, monkeypatch, doubtful):
    _, mix = review(client)
    slow = Slow(fake, monkeypatch, spotify.SpotifyError("Não foi possível falar com o Spotify."))
    first = slow.submit(mix, escolha0="0")
    assert slow.entered.wait(5)
    second = slow.submit(mix, escolha0="0")
    second[0].join(0.3)
    pages = slow.release(first, second)
    assert all("Confira no Spotify" in page for page in pages) and slow.calls == 1


@pytest.mark.parametrize("error", [spotify.SpotifyError("Não foi possível falar com o Spotify."),
                                   spotify.SpotifyError("O Spotify respondeu com erro 500.", 500),
                                   RuntimeError("x"), KeyError("id")])
def test_falha_ao_criar_manda_conferir(client, fake, error):
    fake.create_error = error
    login(client)
    assert "Confira no Spotify" in confirm(client).text


def test_acrescentar_duvidosa_uma_vez_so(client, fake):
    _, mix = done(client)
    for _ in range(2):
        assert post(client, "/add", mix=mix, escolha1="0").location == "/review"
    assert fake.added == [("abc", ["uri:mesa"])]
    html = client.get("/review").text
    assert "Playlist privada criada" in html and "3 <small>de 4</small>" in html and "Conferir (0)" in html


def test_acrescentar_com_clique_duplo_e_falha_nao_tenta_de_novo(client, fake, monkeypatch):
    _, mix = done(client)
    slow = Slow(fake, monkeypatch, spotify.PartialError("O Spotify respondeu com erro 500.", 500, None, 0),
                "add_items")
    first = slow.submit(mix, "/add", escolha1="0")
    assert slow.entered.wait(5)
    second = slow.submit(mix, "/add", escolha1="0")
    second[0].join(0.3)
    slow.release(first, second)
    html = client.get("/review").text
    assert slow.calls == 1 and "erro 500" in html and "Confira" in html and "Conferir (1)" in html


@pytest.mark.parametrize("url", ["/add", "/rename", "/cover"])
def test_edicao_de_mix_antigo_nao_vale(client, fake, url):
    done(client)
    assert post(client, url, mix="velho", name="x").location == "/"
    assert not (fake.added or fake.renamed) and len(fake.covers) == 1


def test_renomear(client, fake):
    _, mix = done(client)
    assert post(client, "/rename", mix=mix, name="Forró").location == "/review"
    assert fake.renamed == [("abc", "Forró")]
    assert ">Forró</textarea>" in client.get("/review").text
    post(client, "/rename", mix=mix, name="  ")
    assert "Escreva um nome" in client.get("/review").text and len(fake.renamed) == 1
    post(client, "/rename", mix=mix, name="a" * 150)
    assert fake.renamed[-1][1] == "a" * 100


def test_capa_padrao_vem_do_youtube(client, fake):
    done(client)
    url, kw = fake.downloads[0]
    assert url == "https://i.ytimg.com/vi/ctETsCsIRgk/hqdefault.jpg"
    assert kw["timeout"] and kw["allow_redirects"] is False
    assert fake.covers == [("abc", JPEG)]


@pytest.mark.parametrize("attribute,error", [("download_error", requests.ConnectionError()),
                                             ("cover_error", spotify.SpotifyError("403", 403)),
                                             ("cover_error", ValueError("x"))])
def test_falha_na_capa_so_avisa(client, fake, attribute, error):
    setattr(fake, attribute, error)
    html, _ = done(client)
    assert "playlist/abc" in html and "capa" in html.lower() and "Não foi possível colocar a capa" in html
    client.get("/review")
    assert len(fake.created) == 1


def upload(client, mix, data):
    return client.post("/cover", data={"csrf": sessions.csrf_for(SID), "mix": mix, "cover": (io.BytesIO(data), "f.jpg")})


def test_enviar_foto(client, fake):
    _, mix = done(client)
    assert upload(client, mix, b"\xff\xd8\xffnova").location == "/review"
    assert fake.covers[-1] == ("abc", b"\xff\xd8\xffnova")
    fake.cover_error = spotify.SpotifyError("A capa precisa ser uma imagem JPEG de até 190 KB.")
    upload(client, mix, b"texto")
    assert "imagem JPEG" in client.get("/review").text


def test_foto_grande_demais(client, fake):
    _, mix = done(client)
    response = upload(client, mix, b"x" * (web.app.config["MAX_CONTENT_LENGTH"] + 1))
    assert response.status_code == 413 and "grande demais" in response.text


def test_login_e_salvo_e_reusado(client, fake):
    done(client)
    assert spotify.load_refresh(sessions.token_file(SID)) == "refresh"
    sessions.SESSIONS.clear()  # programa reiniciado
    assert post(client, "/mix", text=LINK).location == "/review"
    assert "playlist/abc" in confirm(client).text
    assert fake.refreshed == ["refresh"] and fake.created[-1][0] == "renovado"


def test_token_vencido_e_renovado(client, fake):
    _, mix = done(client)
    sessions.SESSIONS[SID]["expires"] = time.time() - 1
    post(client, "/add", mix=mix, escolha1="0")
    assert fake.refreshed == ["refresh"] and fake.added


@pytest.mark.parametrize("content", ["lixo", '{"refresh_token": "r", "scope": "antigo"}'])
def test_login_salvo_que_nao_serve_pede_login(client, fake, content):
    sessions.token_file(SID).parent.mkdir(parents=True)
    sessions.token_file(SID).write_text(content, encoding="utf-8")
    assert "accounts.spotify.com" in post(client, "/mix", text=LINK).location
    assert not fake.refreshed


def test_login_revogado_pede_login(client, fake):
    spotify.save_refresh("velho", sessions.token_file(SID))
    fake.refresh_error = spotify.InvalidGrant("erro 400", 401)
    response = post(client, "/mix", text=LINK)
    assert "accounts.spotify.com" in response.location and not sessions.token_file(SID).exists()


def test_sem_rede_ao_renovar_nao_apaga_o_login(client, fake):
    spotify.save_refresh("bom", sessions.token_file(SID))
    fake.refresh_error = spotify.SpotifyError("Não foi possível falar com o Spotify.")
    assert "Não foi possível falar" in post(client, "/mix", text=LINK).text
    assert sessions.token_file(SID).exists()


def test_login_que_nao_da_para_salvar(client, fake, monkeypatch):
    def fail(*args):
        raise OSError("disco cheio")

    monkeypatch.setattr(spotify, "save_refresh", fail)
    login(client)
    preview = client.get("/review").text
    assert "salvar o login" in preview
    assert "playlist/abc" in confirm(client, preview).text


def test_sair(client, fake):
    done(client)
    assert 'action="/logout"' in client.get("/").text
    assert post(client, "/logout").location == "/"
    assert not sessions.token_file(SID).exists() and "token" not in sessions.SESSIONS[SID]
    assert 'action="/logout"' not in client.get("/").text
    location = post(client, "/mix", text=LINK).location
    assert "accounts.spotify.com" in location and "show_dialog=true" in location


def test_pagina_de_erro_nao_entrega_o_csrf(client, fake):
    done(client)
    assert sessions.csrf_for(SID) not in client.get("/", headers={"Host": "evil.com"}).text


def test_registro_de_resultados(client, fake):
    done(client)
    client.get("/review")
    lines = [json.loads(line) for line in storage.LOG_FILE.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == len(MIX)
    assert lines[0]["origem"] == {"titulo": "Timidez", "artistas": ["Cavalo de Pau"], "duracao": 190}
    assert lines[0]["status"] == "certa" and lines[0]["data"]
    assert lines[0]["candidatos"] == [{"titulo": "Timidez", "artistas": ["Cavalo de Pau"], "duracao": 192}]
    assert "token" not in storage.LOG_FILE.read_text(encoding="utf-8")


def test_registro_que_falha_nao_impede_a_playlist(client, fake, monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "LOG_FILE", tmp_path)  # é uma pasta: não dá para escrever
    assert "playlist/abc" in done(client)[0]


def test_arquivos_ficam_na_pasta_do_programa():
    folder = ROOT
    source = "".join((folder / "mixponte" / name).read_text(encoding="utf-8") for name in ("storage.py", "lookup.py"))
    assert 'APP_DIR / ".resultados.jsonl"' in source
    ignored = (folder / ".gitignore").read_text(encoding="utf-8").split()
    assert 'APP_DIR / ".buscas.json"' in source
    assert {".token.json", ".resultados.jsonl", ".historico.json", ".buscas.json"} <= set(ignored)


def test_musica_do_mix_faz_parte_do_rotulo(client, fake):
    login(client)
    html = client.get("/review").text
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
    css = client.get("/static/css/style.css").text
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
    live = Track("Timidez - Remix", ["Cavalo de Pau"], 190, "uri:live")
    exact = Track("Timidez", ["Cavalo de Pau"], 190, "uri:exata")
    queries = []

    def search(token, query):
        queries.append(query)
        return [live] if query == "Timidez Cavalo de Pau" else [live, exact]

    monkeypatch.setattr(spotify, "search", search)
    result = lookup.find("token", MIX[0])
    assert queries == ["Timidez Cavalo de Pau", "Timidez"]
    assert result["status"] == "certa"
    assert [c.uri for c in result["candidates"]] == ["uri:exata", "uri:live"]  # sem repetir


def test_certa_nao_busca_de_novo(client, fake):
    lookup.find("token", MIX[0])
    assert fake.queries == ["Timidez Cavalo de Pau"]


@pytest.mark.parametrize("link,error", [(LINK, RuntimeError("O YouTube não respondeu como esperado.")),
                                        ("https://evil.com", None)])
def test_leitura_nova_que_falha_nao_oferece_o_mix_anterior(client, fake, link, error):
    login(client)
    assert "já foi lido" in client.get("/").text
    fake.read_error = error
    assert "já foi lido" not in post(client, "/mix", text=link).text
    assert "já foi lido" not in client.get("/").text


@pytest.mark.parametrize("already", ["nada", "done"])
def test_mesmo_link_em_duas_abas_cria_uma_playlist(client, fake, monkeypatch, already):
    """A segunda aba termina de ler depois que a primeira já gravou (e talvez criou) o mix."""
    reads = []

    def read_mix(video):
        if not reads:
            reads.append(None)
            first = new_client()
            post(first, "/mix", text=LINK)
            if already == "done":
                confirm(first)
            reads.append(sessions.SESSIONS[SID]["job"])
        return MIX

    spotify.save_refresh("salvo", sessions.token_file(SID), "usuario")
    monkeypatch.setattr(youtube, "read_mix", read_mix)
    assert post(client, "/mix", text=LINK).location == "/review"
    assert sessions.SESSIONS[SID]["job"] is reads[1]  # o mix da primeira aba não é trocado
    page = client.get("/review").text
    if already == "nada":
        confirm(client, page)
    assert len(fake.created) == 1


def test_sair_durante_a_renovacao_apaga_o_login(client, fake, monkeypatch):
    spotify.save_refresh("salvo", sessions.token_file(SID), "usuario")
    entered, go = threading.Event(), threading.Event()

    def refresh(client_id, token):
        entered.set()
        assert go.wait(5)
        return "renovado", "novo"

    monkeypatch.setattr(spotify, "refresh", refresh)
    renewing = threading.Thread(target=lambda: post(new_client(), "/mix", text=LINK), daemon=True)
    renewing.start()
    assert entered.wait(5)
    leaving = threading.Thread(target=lambda: post(new_client(), "/logout"), daemon=True)
    leaving.start()
    leaving.join(0.3)
    go.set()
    renewing.join(5)
    leaving.join(5)
    assert not sessions.token_file(SID).exists() and "token" not in sessions.SESSIONS[SID]


@pytest.mark.parametrize("status", [400, 401])
def test_outro_erro_ao_renovar_nao_apaga_o_login(client, fake, status):
    spotify.save_refresh("bom", sessions.token_file(SID))
    fake.refresh_error = spotify.SpotifyError(f"O Spotify respondeu com erro {status}.", status)
    post(client, "/mix", text=LINK)
    assert sessions.token_file(SID).exists()


def test_ninguem_escuta_junto_na_porta():
    server = launcher.Server("127.0.0.1", 0, web.app)
    try:
        with socket.socket() as intruder:
            intruder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError):
                intruder.bind(("127.0.0.1", server.server_port))
    finally:
        server.server_close()


@pytest.mark.parametrize("taken", [True, False])
def test_navegador_so_abre_se_a_porta_for_nossa(monkeypatch, taken):
    opened = []

    class Fake:
        def __init__(self, *args, **kw):
            if taken:
                raise SystemExit(1)

        def serve_forever(self):
            pass

    monkeypatch.setattr(launcher, "Server", Fake)
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)
    monkeypatch.setattr(launcher.sys, "argv", ["app.py", "--abrir"])
    if taken:
        with pytest.raises(SystemExit):
            launcher.main()
    else:
        launcher.main()
    assert opened == ([] if taken else [config.URL])


def test_janela_do_atalho_so_fica_aberta_em_erro():
    bat = (ROOT / "MixPonte.bat").read_text()
    assert "if errorlevel 1 pause" in bat and "app.py --abrir" in bat and "start http" not in bat


def test_mix_personalizado_avisa(client, fake):
    login(client)
    link = "https://www.youtube.com/watch?v=QjDuJfygyTk&list=RDGMEMwszhvUZfropUEAqlbVQgiA"
    post(client, "/mix", text=link)
    html = client.get("/review", headers={"Host": "127.0.0.1:8888"}).get_data(as_text=True)
    assert "montado para a sua conta" in html


def test_progresso_durante_a_busca(client, fake, monkeypatch):
    assert client.get("/progress").json == {}
    login(client)
    seen = []

    def search(token, query):
        number = [track.title for track in MIX].index(next(t.title for t in MIX if query.startswith(t.title))) + 1
        limit = time.time() + 5
        while (now := new_client().get("/progress").json)["current"] < number and time.time() < limit:
            time.sleep(0.01)  # as anteriores ainda não terminaram
        seen.append(now)
        return fake.search(token, query)

    monkeypatch.setattr(spotify, "search", search)
    client.get("/review")
    assert seen[0] == {"current": 1, "total": 4, "title": "Timidez"}
    assert seen[-1] == {"current": 4, "total": 4, "title": "Xote <b>"}
    assert [now["current"] for now in seen] == sorted(now["current"] for now in seen)
    assert client.get("/progress").json == {}


def test_progresso_de_mix_substituido_ou_com_erro_some(client, fake, monkeypatch):
    login(client)
    seen = []

    def search(token, query):
        sessions.SESSIONS[SID]["job"]["stale"] = True  # outro link foi colado
        seen.append(new_client().get("/progress").json)
        raise spotify.SpotifyError("x")

    monkeypatch.setattr(spotify, "search", search)
    client.get("/review")
    assert seen and not any(seen)
    del sessions.SESSIONS[SID]["job"]["stale"]
    assert client.get("/progress").json == {}


def test_progresso_so_para_este_computador(client):
    assert client.get("/progress", headers={"Host": "evil.com"}).status_code == 400
    assert client.get("/progress").headers["Cache-Control"] == "no-store"


def test_capa_mostrada(client, fake):
    html, mix = done(client)
    assert 'src="https://i.ytimg.com/vi/ctETsCsIRgk/hqdefault.jpg"' in html
    upload(client, mix, b"\xff\xd8\xffnova")
    sent = 'src="data:image/jpeg;base64,/9j/bm92YQ=="'
    assert sent in client.get("/review").text
    fake.cover_error = spotify.SpotifyError("403", 403)
    upload(client, mix, b"\xff\xd8\xffoutra")
    assert sent in client.get("/review").text  # o envio que falhou não troca a capa mostrada


def test_lista_do_que_entrou_na_ordem_do_mix(client, fake):
    html, mix = done(client)

    def entered(html):
        songs = re.search(r'<ol class="songs">.*?</ol>', html, re.S)[0]
        return re.findall(r"<strong>(.*?)</strong>", songs)

    assert entered(html) == ["Timidez", "Xote &lt;b&gt;"]
    post(client, "/add", mix=mix, escolha1="0")
    assert entered(client.get("/review").text) == ["Timidez", "Naquela Mesa - Remix", "Xote &lt;b&gt;"]


def test_get_nunca_cria(client, fake):
    login(client)
    for url in ["/review", "/review", "/", "/progress", "/review"]:
        client.get(url)
    post(client, "/mix", text=LINK)
    client.get("/review")
    assert not (fake.created or fake.added or fake.covers or fake.downloads)


def test_previa_tem_capa_nome_e_arte(client, fake, monkeypatch):
    monkeypatch.setitem(FOUND, "Timidez", [Track("Timidez", ["Cavalo de Pau"], 192, "uri:timidez", "https://i/a.jpg")])
    login(client)
    html = client.get("/review").text
    form = re.search(r'<form method="post" action="/create".*?</form>', html, re.S)[0]
    assert 'enctype="multipart/form-data"' in form and 'type="file"' in form and 'name="name"' in form
    assert 'src="https://i.ytimg.com/vi/ctETsCsIRgk/hqdefault.jpg"' in form
    assert 'src="https://i/a.jpg"' in form
    # Enter no nome não pode criar: o botão padrão do formulário fica desligado
    assert re.search(r"<button[^>]*>", form)[0] == '<button type="submit" disabled hidden>'


def test_nome_e_desmarcadas_valem_na_criacao(client, fake):
    login(client)
    html = confirm(client, certa=["3"], name="  Forró  ").text
    assert fake.created == [("token", "Forró", ["uri:xote"])] and ">Forró</textarea>" in html
    assert "Certas que não entraram (1)" in html


def test_nome_em_branco_usa_o_padrao(client, fake):
    login(client)
    confirm(client, name="  ")
    assert fake.created[0][1] == "Mix: Timidez"


def test_capa_escolhida_na_previa(client, fake):
    login(client)
    html = confirm(client, cover=(io.BytesIO(b"\xff\xd8\xffnova"), "f.jpg")).text
    assert fake.covers == [("abc", b"\xff\xd8\xffnova")] and not fake.downloads
    assert 'src="data:image/jpeg;base64,/9j/bm92YQ=="' in html


def test_capa_recusada_nao_perde_nem_repete_a_playlist(client, fake):
    fake.cover_error = spotify.SpotifyError("A capa precisa ser uma imagem JPEG de até 190 KB.")
    login(client)
    preview = client.get("/review").text
    html = confirm(client, preview, cover=(io.BytesIO(b"texto"), "f.png")).text
    assert "playlist/abc" in html and "Não foi possível colocar a capa" in html and "data:image" not in html
    confirm(client, preview)
    assert len(fake.created) == 1


def test_falha_ao_criar_guarda_as_escolhas(client, fake):
    fake.create_error = RuntimeError("x")
    login(client)
    confirm(client, certa=["3"], name="Forró", escolha1="0", cover=(io.BytesIO(b"\xff\xd8\xffnova"), "f.jpg"))
    html = client.get("/review").text
    assert checked(html) == ["3"] and ">Forró</textarea>" in html and "base64,/9j/bm92YQ==" in html
    assert re.search(r'name="escolha1" value="0" checked', html)
    fake.create_error = None
    confirm(client, html, escolha1="0", name="Forró")
    assert fake.created == [("token", "Forró", ["uri:mesa", "uri:xote"])]
    assert fake.covers == [("abc", b"\xff\xd8\xffnova")]


PL = "https://youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"


@pytest.fixture
def playlist(monkeypatch):
    reads = {"name": "Forró bom", "tracks": MIX, "video": "video000001", "note": ""}

    def read_playlist(playlist_id):
        return reads["name"], reads["tracks"], reads["video"], reads["note"]

    monkeypatch.setattr(youtube, "read_playlist", read_playlist)
    return reads


def send(client, **data):
    """Cola link ou lista já logado e devolve a prévia."""
    spotify.save_refresh("salvo", sessions.token_file(SID), "usuario")
    assert post(client, "/mix", **data).location == "/review"
    return client.get("/review").text


def test_tela_tem_um_campo_e_um_botao(client):
    html = client.get("/").text
    form = re.search(r'<form method="post" action="/mix".*?</form>', html, re.S)[0]
    assert re.findall(r'<(?:input|textarea|select)[^>]* name="(\w+)"', form) == ["csrf", "text"]
    assert form.count("<button") == 1 and 'type="radio"' not in html and "Destino" not in html
    assert "Cole um link, uma lista ou uma música." in html
    assert "playlist do YouTube" in html and "uma música por linha" in html


def test_playlist_usa_nome_capa_e_aviso(client, fake, playlist):
    playlist["note"] = "82 ficaram de fora."
    preview = send(client, text=PL)
    assert ">Forró bom</textarea>" in preview and "82 ficaram de fora" in preview and not fake.created
    assert "Na playlist:" in preview and "No mix:" not in preview
    html = confirm(client, preview).text
    assert fake.created == [("renovado", "Forró bom", ["uri:timidez", "uri:xote"])]
    assert fake.downloads[0][0] == "https://i.ytimg.com/vi/video000001/hqdefault.jpg"
    assert "82 ficaram de fora" in html


def test_mesma_playlist_nao_duplica_e_outra_origem_le_de_novo(client, fake, playlist):
    confirm(client, send(client, text=PL))
    assert "playlist/abc" in send(client, text=PL + "&si=x")
    assert len(fake.created) == 1
    assert "playlist/abc" not in send(client, text=LINK)


def test_lista_de_texto(client, fake):
    preview = send(client, text="Cavalo de Pau - Timidez\nFalamansa - Xote <b>\nSumida")
    assert ">Minha lista</textarea>" in preview and checked(preview) == ["0", "1"]
    assert "0:00" not in preview and "Na lista:" in preview
    assert "placeholder.gif" not in preview and 'src="data:image/gif' in preview
    html = confirm(client, preview).text
    assert fake.created == [("renovado", "Minha lista", ["uri:timidez", "uri:xote"])]
    assert not fake.downloads and not fake.covers and "0:00" not in html and "capa" not in sessions.SESSIONS[SID].get("notice", "")
    assert "playlist/abc" in send(client, text="1. Cavalo de Pau - Timidez\n\nFalamansa - Xote <b>\nSumida")
    assert len(fake.created) == 1


def test_lista_na_ordem_invertida(client, fake):
    preview = send(client, text="Timidez - Cavalo de Pau\nSumida")
    assert checked(preview) == ["0"] and "Na lista: Timidez · Cavalo de Pau" in preview


def test_linha_sem_artista_vai_para_conferir(client, fake):
    preview = send(client, text="Timidez\nSumida")
    assert checked(preview) == [] and "Conferir (1)" in preview


def test_campo_vazio_avisa(client, fake):
    assert "Cole um link, uma lista" in post(client, "/mix", text="  \n ").text


@pytest.mark.parametrize("text", [
    "https://open.spotify.com/playlist/37i9dQ", "open.spotify.com/playlist/37i9dQ", "https://evil.com/?list=" + "RD" + "a" * 11,
    "youtube.com", "www.exemplo.xyz", "https://youtu.be/curto", "https://[youtube.com", "HTTPS://EXEMPLO.COM"])
def test_link_que_nao_serve_avisa_e_nunca_vira_texto(client, fake, text):
    html = post(client, "/mix", text=text).text
    assert "Não consigo usar esse link" in html and not fake.names and "job" not in sessions.SESSIONS[SID]


@pytest.mark.parametrize("text", [f"olha {LINK}", f"Falamansa - Xote\n{LINK}", f"{LINK}\n{LINK}"])
def test_link_misturado_com_texto_avisa(client, fake, text):
    assert "Cole só o link" in post(client, "/mix", text=text).text
    assert not fake.names and "job" not in sessions.SESSIONS[SID]


@pytest.mark.parametrize("text", ["Timidez", " Cavalo de Pau - Timidez \r\n\r\n", "will.i.am", "Dr.Dre/Snoop", "AC/DC", "R.E.M."])
def test_uma_linha_de_texto_vira_o_mix_da_musica(client, fake, text):
    preview = send(client, text=text)
    assert fake.names == [text.strip()] and fake.mixes == ["ctETsCsIRgk"]
    assert "Mix a partir de «Timidez – Cavalo de Pau»" in preview and ">Mix: Timidez</textarea>" in preview
    assert "No mix:" in preview and checked(preview) == ["0", "3"] and not fake.created
    assert "Mix a partir de" in confirm(client, preview).text


def test_mesmo_nome_nao_duplica(client, fake):
    confirm(client, send(client, text="Timidez"))
    assert 'name="destino"' in send(client, text="  timidez ")  # oferece atualizar a que já existe
    assert len(fake.created) == 1


def test_nome_que_nao_existe_avisa(client, fake):
    fake.name_error = RuntimeError("Não encontrei essa música.")
    assert "Não encontrei essa música." in post(client, "/mix", text="zzz").text


def test_link_sem_https_e_com_espacos(client, fake):
    assert ">Mix: Timidez</textarea>" in send(client, text=f" {LINK.removeprefix('https://')}\r\n")
    assert not fake.names


def test_paginas_nao_pedem_nada_de_fora(client):
    html, css = client.get("/").text, client.get("/static/css/style.css").text
    assert re.findall(r'<link[^>]*href="([^"]*)"', html) == ["/static/css/style.css"]  # só arquivos do próprio app
    assert not re.search(r"@import|url\(|<script src", html) and not re.search(r"@import|url\((?!\.\./fonts/)", css)
    fonts = re.findall(r"url\(\.\./fonts/([^)]+)\)", css)
    assert fonts and all(client.get(f"/static/fonts/{font}").data[:4] == b"wOF2" for font in fonts)


def numbers(count):
    """Lista de texto com músicas que o Spotify tem, uma por número."""
    return "\n".join(f"Banda {n} - Faixa {n}" for n in range(count))


def test_busca_em_paralelo_mantem_a_ordem(client, fake, monkeypatch):
    lock, active, most = threading.Lock(), [0], [0]

    def search(token, query):
        with lock:
            active[0] += 1
            most[0] = max(most[0], active[0])
        number = int(query.split()[1])
        time.sleep(0.03 if number % 4 == 0 else 0.005)  # as primeiras terminam por último
        with lock:
            active[0] -= 1
        return [Track(f"Faixa {number}", [f"Banda {number}"], 100, f"uri:{number}")]

    monkeypatch.setattr(spotify, "search", search)
    confirm(client, send(client, text=numbers(20)))
    assert fake.created[0][2] == [f"uri:{n}" for n in range(20)]
    assert 1 < most[0] <= lookup.SEARCH_WORKERS <= 5


@pytest.mark.parametrize("status,message", [(429, "pausa longa"), (401, "Entre de novo")])
def test_erro_em_uma_busca_para_as_outras(client, fake, monkeypatch, status, message):
    """Nem com a primeira ainda em andamento as que estão na fila podem sair."""
    asked, failed = [], threading.Event()

    def search(token, query):
        asked.append(query)
        if query.startswith("Faixa 0 "):
            assert failed.wait(5)
            time.sleep(0.1)
            return [Track("Faixa 0", ["Banda 0"], 100, "uri:0")]
        if query.startswith("Faixa 1 "):
            failed.set()
            raise spotify.SpotifyError("O Spotify pediu uma pausa longa.", status)
        failed.wait(5)
        time.sleep(0.02)
        return [Track("Faixa", ["Banda"], 100, "uri:x")]

    monkeypatch.setattr(spotify, "search", search)
    assert message in send(client, text=numbers(40))
    assert len({query.split()[1] for query in asked if query.startswith("Faixa")}) <= lookup.SEARCH_WORKERS
    assert "results" not in sessions.SESSIONS[SID]["job"] and client.get("/progress").json == {}


def test_link_de_um_video_carrega_o_mix_dele(client, fake):
    confirm(client, send(client, text="https://youtu.be/ctETsCsIRgk?si=x"))
    assert fake.mixes == ["ctETsCsIRgk"] and fake.created[0][1] == "Mix: Timidez"
    assert "playlist/abc" in send(client, text="https://youtube.com/shorts/ctETsCsIRgk")
    assert len(fake.created) == 1


def test_log_do_servidor_nao_mostra_o_code(client, fake, caplog):
    caplog.set_level("INFO")
    server = make_server("127.0.0.1", 0, web.app, request_handler=launcher.Handler)
    thread = threading.Thread(target=server.handle_request)
    thread.start()
    with socket.create_connection(("127.0.0.1", server.server_port), timeout=5) as sock:
        sock.sendall(b"GET /callback?code=SEGREDO&state=x HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        assert b"302" in sock.recv(100)
    thread.join(5)
    server.server_close()
    assert "GET /callback" in caplog.text and "SEGREDO" not in caplog.text


def test_servidor_usa_o_log_sem_code(monkeypatch):
    built = []

    class Fake:
        def __init__(self, host, port, app, handler):
            built.append((host, handler))

        def serve_forever(self):
            pass

    monkeypatch.setattr(launcher, "Server", Fake)
    monkeypatch.setattr(launcher.sys, "argv", ["app.py"])
    launcher.main()
    assert built == [("127.0.0.1", launcher.Handler)]


HITS = [Track(f"Sumida {n}", ["Achada"], 100 + n, f"uri:achada{n}") for n in range(7)]


@pytest.fixture
def by_hand(monkeypatch):
    """O Spotify passa a ter uma música que só aparece com outro nome."""
    monkeypatch.setitem(FOUND, "outro nome", HITS)


def hand(client, mix, number=2, text="outro nome", **data):
    return post(client, "/search", mix=mix, buscar=str(number), **{f"busca{number}": text, **data})


def options(html, number):
    """[(valor, marcado, título)] das opções de uma música."""
    return [(value, bool(on), title) for value, on, title in re.findall(
        rf'name="escolha{number}" value="(\d+)"( checked)?>(?:<img[^>]*>|<span class="thumb"[^>]*></span>)<span class="what"><strong>(.*?)</strong>', html)]


def test_buscar_a_mao_na_previa_nao_perde_as_escolhas(client, fake, by_hand):
    login(client)
    mix = mix_id(client.get("/review").text)
    response = hand(client, mix, certa=["3"], escolha1="0", name="Forró", busca1="rascunho",
                    cover=(io.BytesIO(b"\xff\xd8\xffnova"), "f.jpg"))
    assert response.location == "/review#m2" and fake.queries[-1] == "outro nome"
    html = client.get("/review").text
    assert 'id="m2"' in html and options(html, 2) == [(str(n), False, f"Sumida {n}") for n in range(5)]
    assert checked(html) == ["3"] and options(html, 1)[0][1] and ">Forró</textarea>" in html
    assert "base64,/9j/bm92YQ==" in html and 'value="outro nome"' in html and 'value="rascunho"' in html
    assert "Conferir (2)" in html and "Não encontradas" not in html and not fake.created
    confirm(client, html, certa=["3"], escolha1="0", escolha2="4", name="Forró")
    assert fake.created == [("token", "Forró", ["uri:mesa", "uri:achada4", "uri:xote"])]


def test_buscar_de_novo_guarda_a_escolhida_e_os_indices(client, fake, by_hand, monkeypatch):
    """Uma aba antiga manda índices da busca anterior: eles têm de continuar apontando para a mesma música."""
    monkeypatch.setitem(FOUND, "terceiro", [HITS[4], Track("Certa", ["X"], 100, "uri:certa")])
    login(client)
    mix = mix_id(client.get("/review").text)
    hand(client, mix, 1)
    assert [title for _, _, title in options(client.get("/review").text, 1)] == [
        "Naquela Mesa - Remix", *(f"Sumida {n}" for n in range(5))]
    hand(client, mix, 1, "terceiro", escolha1="3")
    # sobram a original, a marcada e os resultados novos, sem repetir
    html = client.get("/review").text
    assert options(html, 1) == [("0", False, "Naquela Mesa - Remix"), ("3", True, "Sumida 2"),
                                ("5", False, "Sumida 4"), ("6", False, "Certa")]
    post(client, "/create", mix=mix, escolha1="1")
    assert fake.created[0][2] == ["uri:achada0"]


def test_buscar_a_mao_sem_resultado_ou_vazio(client, fake):
    login(client)
    mix = mix_id(client.get("/review").text)
    asked = len(fake.queries)
    assert hand(client, mix, text="   ", certa=["3"]).location == "/review#m2"
    html = client.get("/review").text
    assert len(fake.queries) == asked and "Escreva o nome" in html and checked(html) == ["3"]
    assert hand(client, mix, text="nada <x>").location == "/review#m2"
    html = client.get("/review").text
    assert "Nada encontrado para «nada &lt;x&gt;»" in html and "Não encontradas (1)" in html


@pytest.mark.parametrize("number", ["0", "99", "-1", "x", "", "\u0662"])
def test_buscar_a_mao_so_em_duvidosa_ou_nao_encontrada(client, fake, number):
    login(client)
    mix = mix_id(client.get("/review").text)
    asked = len(fake.queries)
    assert hand(client, mix, number).status_code == 400 and len(fake.queries) == asked


def test_buscar_a_mao_em_mix_antigo_nao_vale(client, fake, by_hand):
    login(client)
    old = mix_id(client.get("/review").text)
    post(client, "/mix", text=LINK)
    client.get("/review")
    asked = len(fake.queries)
    assert hand(client, old).location == "/" and len(fake.queries) == asked
    assert "Essa revisão não vale mais" in client.get("/").text
    assert "Não encontradas (1)" in client.get("/review").text


def test_buscar_a_mao_depois_de_criada(client, fake, by_hand):
    html, mix = done(client)
    form = re.search(r'<form method="post" action="/add".*?</form>', html, re.S)[0]
    assert 'name="busca1"' in form and 'name="busca2"' in form
    # Enter na busca não pode acrescentar: o botão padrão do formulário fica desligado
    assert re.search(r"<button[^>]*>", form)[0] == '<button type="submit" disabled hidden>'
    assert hand(client, mix, escolha1="0").location == "/review#m2"
    html = client.get("/review").text
    assert "playlist/abc" in html and options(html, 1)[0][1] and len(options(html, 2)) == 5
    assert len(fake.created) == 1 and not fake.added  # buscar não cria nem acrescenta
    post(client, "/add", mix=mix, escolha1="0", escolha2="1")
    assert fake.added == [("abc", ["uri:mesa", "uri:achada1"])]
    html = client.get("/review").text
    assert "4 <small>de 4</small>" in html and "Conferir (0)" in html
    entered = re.search(r'<ol class="songs">.*?</ol>', html, re.S)[0]
    assert re.findall(r"<strong>(.*?)</strong>", entered) == ["Timidez", "Naquela Mesa - Remix", "Sumida 1", "Xote &lt;b&gt;"]


def test_so_nao_encontradas_depois_de_criada_tambem_busca(client, fake, by_hand):
    preview = send(client, text="Cavalo de Pau - Timidez\nSumida")
    mix = mix_id(confirm(client, preview).text)
    hand(client, mix, 1)
    post(client, "/add", mix=mix, escolha1="0")
    assert fake.added == [("abc", ["uri:achada0"])]


def test_resultado_que_ja_esta_na_playlist_nao_some_com_a_musica(client, fake, monkeypatch):
    """A busca à mão pode achar uma música que outra linha já levou."""
    monkeypatch.setitem(FOUND, "parecida", [FOUND["Timidez"][0], HITS[0]])
    _, mix = done(client)
    hand(client, mix, 2, "parecida")
    html = client.get("/review").text
    assert [title for _, _, title in options(html, 2)] == ["Timidez", "Sumida 0"]
    post(client, "/add", mix=mix, escolha2="0")  # já está lá: resolve sem repetir na playlist
    html = client.get("/review").text
    assert not fake.added and "2 <small>de 4</small>" in html and "Sumida 0" not in html


def test_buscar_na_previa_velha_depois_de_criar_nao_cria_de_novo(client, fake, by_hand):
    login(client)
    preview = client.get("/review").text
    confirm(client, preview)
    assert hand(client, mix_id(preview), certa=["0", "3"]).location == "/review#m2"
    assert "playlist/abc" in client.get("/review").text and len(fake.created) == 1 and not fake.added


@pytest.mark.parametrize("created", [False, True])
def test_erro_ao_buscar_a_mao_nao_perde_as_escolhas(client, fake, created):
    login(client)
    html = confirm(client).text if created else client.get("/review").text
    fake.search_error = spotify.SpotifyError("O Spotify pediu uma pausa longa.", 429)
    assert hand(client, mix_id(html), escolha1="0").location == "/review"
    html = client.get("/review").text
    assert "pausa longa" in html and options(html, 1)[0][1]
    fake.search_error = spotify.SpotifyError("O Spotify respondeu com erro 401.", 401)
    assert "accounts.spotify.com/authorize" in hand(client, mix_id(html), escolha1="0").text
    fake.search_error = None
    assert options(client.get("/review").text, 1)[0][1] and len(fake.created) == int(created)


def saved_history():
    """O arquivo de histórico da conta, com a sessão já sabendo de quem é."""
    sessions.SESSIONS[SID]["user"] = "usuario"
    path = history.history_file("usuario")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def past(client):
    """Linhas da página Histórico: [(link, nome, detalhes)]."""
    response = client.get("/historico")
    assert response.status_code == 200
    return [(link, name, when + " · " + count) for link, name, when, count in re.findall(r'<li><a href="(.*?)">(.*?)</a><span class="meta">(.*?)</span><span class="meta">(.*?)</span>', response.text)]


def test_historico_vazio_e_link_no_topo(client, fake):
    assert past(client) == [] and "Nenhuma playlist" in client.get("/historico").text
    header = re.search(r"<header>.*?</header>", client.get("/").text, re.S)[0]
    assert 'href="/historico"' in header
    login(client)
    client.get("/review")
    assert past(client) == [] and not history.history_file("usuario").exists()  # só a prévia não conta


def test_historico_guarda_data_nome_link_e_quantidade(client, fake):
    _, mix = done(client)
    (link, name, details), = past(client)
    assert (link, name) == ("https://open.spotify.com/playlist/abc", "Mix: Timidez")
    assert re.fullmatch(r"\d\d/\d\d/\d{4} · 2 músicas", details)
    saved = history.history_file("usuario").read_text(encoding="utf-8")
    assert set(json.loads(saved)) == {"data", "nome", "link", "quantidade", "capas", "origem", "faixas"} and "token" not in saved
    # nome e quantidade acompanham a playlist, sem repetir a linha
    post(client, "/rename", mix=mix, name="Forró <b>")
    post(client, "/add", mix=mix, escolha1="0")
    (_, name, now), = past(client)
    assert name == "Forró &lt;b&gt;" and now == details.replace("2 músicas", "3 músicas")


def test_historico_mais_nova_primeiro_e_sobrevive_ao_reinicio(client, fake, monkeypatch):
    done(client)
    monkeypatch.setattr(spotify, "create_playlist", lambda token, name, uris: ("https://open.spotify.com/playlist/def", 1))
    confirm(client, send(client, text="Cavalo de Pau - Timidez\nSumida"))
    sessions.SESSIONS.clear()
    assert [(link[-3:], details.split(" · ")[1]) for link, _, details in past(client)] == [
        ("def", "1 música"), ("abc", "2 músicas")]


GOOD = '{"data": "2026-12-24T10:00:00", "nome": "Boa", "link": "https://open.spotify.com/playlist/boa", "quantidade": 3}'


@pytest.mark.parametrize("content", [
    b"", b"{quebrado", b"\xff\xfe\x00", b"[]", b"null", b"5", b"[" * 100_000,
    *(GOOD.replace(old, new).encode() for old, new in [
        ('"Boa"', "null"), ("https://open.spotify.com", "javascript:alert(1)//"), ("3}", '"3"}'), ("3}", "true}"),
        ("2026-12-24T10:00:00", "ontem"), ('"2026-12-24T10:00:00"', "5"), ('"https://open.spotify.com/playlist/boa"', "[]")])])
def test_historico_corrompido_abre_vazio_e_continua_guardando(client, fake, content):
    saved_history().write_bytes(content)
    assert past(client) == []
    done(client)
    assert [name for _, name, _ in past(client)] == ["Mix: Timidez"]
    assert history.history_file("usuario").read_bytes().startswith(content)  # nada do que havia é apagado


def test_historico_aproveita_as_linhas_boas(client, fake):
    saved_history().write_text(GOOD + '\n{"data": "20', encoding="utf-8")  # gravação interrompida
    done(client)
    assert [name for _, name, _ in past(client)] == ["Mix: Timidez", "Boa"]


def test_historico_ilegivel_nao_impede_a_playlist(client, fake, monkeypatch, tmp_path):
    monkeypatch.setattr(history, "history_file", lambda user: tmp_path)  # é uma pasta
    assert past(client) == [] and "playlist/abc" in done(client)[0]


def export(client, kind, mix):
    response = client.get(f"/lista.{kind}?mix={mix}")
    assert response.status_code == 200 and "attachment" in response.headers["Content-Disposition"]
    assert f".{kind}" in response.headers["Content-Disposition"]
    return response.data


@pytest.mark.parametrize("created", [False, True])
def test_baixar_a_lista_na_previa_e_no_resultado(client, fake, created):
    login(client)
    html = confirm(client).text if created else client.get("/review").text
    mix = mix_id(html)
    assert f'href="/lista.txt?mix={mix}"' in html and f'href="/lista.csv?mix={mix}"' in html
    assert export(client, "txt", mix).decode() == (
        "Cavalo de Pau - Timidez\nNelson - Naquela Mesa\nNinguem - Sumida\nFalamansa - Xote <b>\n")
    rows = list(csv.reader(io.StringIO(export(client, "csv", mix).decode("utf-8-sig")), delimiter=";"))
    assert rows[:2] == [["Artista", "Música", "Duração"], ["Cavalo de Pau", "Timidez", "3:10"]] and len(rows) == 5
    assert len(fake.created) == int(created)


HARD = [Track("Down - Live", ["311"], 100), Track("Só - Remix", [], 100), Track("Ela\nVoltou", ["A - B"], 100),
        Track("1. Sol", [], 0), Track("Voando", ["Anitta", "Outro"], 100), Track("99 Luftballons", ["Nena"], 100),
        Track("07 Dias", ["Zé"], 100), Track("Fim", ["2) Dois"], 100)]


def test_txt_e_relido_pelo_app(client, fake, monkeypatch):
    monkeypatch.setattr(youtube, "read_mix", lambda video: HARD)
    login(client)
    text = export(client, "txt", mix_id(client.get("/review").text)).decode()
    again = read_list(text)[1]
    assert [(t.artists, t.title) for t in again] == [
        (["311"], "Down - Live"), ([], "Só-Remix"), (["A-B"], "Ela Voltou"), ([], "1. Sol"), (["Anitta"], "Voando"),
        (["Nena"], "99 Luftballons"), (["Zé"], "07 Dias"), (["2) Dois"], "Fim")]
    # a mesma música do Spotify continua sendo reconhecida depois de ir e voltar
    assert classify(again[4], [Track("Voando", ["Anitta", "Outro"], 100, "u")])[0] == "certa"
    assert "Anitta - Voando\n" in text  # numeração só onde o texto seria lido errado
    assert "07 Dias" in send(client, text=text)


def test_csv_aberto_no_excel(client, fake, monkeypatch):
    bad = ['=HYPERLINK("http://x";"y")', "+1", "-1", "@SUM(A1)", "\t=1", "\r=1", " =1", "\uff1d1"]
    monkeypatch.setattr(youtube, "read_mix", lambda video: [
        *(Track(cell, [cell], 60) for cell in bad), Track('Coração; "ação"', ["Zé", "Ana"], 0)])
    login(client)
    data = export(client, "csv", mix_id(client.get("/review").text))
    assert data.startswith(b"\xef\xbb\xbf")  # sem isso o Excel estraga os acentos
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), delimiter=";"))[1:]
    assert len(rows) == 9 and rows[0][0] == "'" + bad[0]
    assert all(cell[0] == "'" for row in rows[:8] for cell in row[:2])
    assert rows[8] == ["Zé, Ana", 'Coração; "ação"', ""]


@pytest.mark.parametrize("url", ["/lista.txt", "/lista.csv?mix=velho"])
def test_baixar_lista_antiga_nao_vale(client, fake, url):
    assert client.get(url).location == "/"
    done(client)
    assert client.get(url).location == "/"
    assert client.get("/lista.exe").status_code == 404


@pytest.mark.parametrize("name", ["Fim\u2028de tarde", "Emoji cortado \ud83d"])
def test_historico_com_nome_estranho(client, fake, name):
    history.remember({"name": name, "url": "https://open.spotify.com/playlist/abc", "added": {"u"}}, "usuario")
    assert [entry["nome"] for entry in history.read_history("usuario")] == [name]


def test_busca_de_novo_sem_o_canal(monkeypatch):
    queries = []

    def search(token, query):
        queries.append(query)
        return [Track("RAW", ["Brandão85"], 175, "uri:raw")] if query == "RAW BRANDÃO85" else []

    monkeypatch.setattr(spotify, "search", search)
    result = lookup.find("token", Track("BRANDÃO85 - RAW", ["30PRAUM"], 175))
    assert queries[-1] == "RAW BRANDÃO85" and result["status"] == "certa"


def restart(monkeypatch):
    """O programa abre de novo: a memória some, o arquivo fica."""
    monkeypatch.setattr(lookup, "SEARCHES", SearchCache(lookup.SEARCHES.path))
    sessions.SESSIONS.clear()


def test_musica_repetida_nao_busca_de_novo(client, fake, monkeypatch):
    first = checked(send(client, text=LINK))
    restart(monkeypatch)
    fake.queries.clear()
    assert checked(send(client, text=LINK)) == first
    assert fake.queries == ["Sumida Ninguem", "Sumida"]  # o que não foi achado continua sendo procurado
    assert "token" not in lookup.SEARCHES.path.read_text(encoding="utf-8")


def test_busca_a_mao_tambem_fica_guardada(client, fake, by_hand, monkeypatch):
    login(client)
    hand(client, mix_id(client.get("/review").text))
    restart(monkeypatch)
    fake.queries.clear()
    assert [t.uri for t in lookup.search("token", "Outro  NOME")] == [t.uri for t in HITS] and not fake.queries


def test_erro_no_meio_guarda_o_que_ja_achou(client, fake, monkeypatch):
    def search(token, query):
        if query.startswith("Sumida"):
            raise spotify.SpotifyError("O Spotify pediu uma pausa longa.", 429)
        return fake.search(token, query)

    monkeypatch.setattr(spotify, "search", search)
    assert "pausa longa" in send(client, text=LINK)
    assert SearchCache(lookup.SEARCHES.path).get("Timidez Cavalo de Pau")


def test_buscas_que_nao_dao_para_gravar_nao_impedem_a_playlist(client, fake, monkeypatch, tmp_path):
    monkeypatch.setattr(lookup, "SEARCHES", SearchCache(tmp_path))  # é uma pasta
    assert "playlist/abc" in done(client)[0]


NAVIGATE = {"Sec-Fetch-Dest": "document"}


def test_navegador_recebe_a_conversa_antes_da_busca(client, fake):
    login(client)
    page = client.get("/review", headers=NAVIGATE).text
    assert LINK in page and "Procurando no Spotify" in page and not fake.queries
    assert re.search(r'<noscript><meta http-equiv="refresh" content="0;url=/review\?buscar=1">', page)
    preview = client.get("/review?buscar=1", headers=NAVIGATE).text
    assert checked(preview) == ["0", "3"] and LINK in preview
    assert "Criar playlist privada" in client.get("/review", headers=NAVIGATE).text  # já buscou: direto na prévia
    assert LINK in confirm(client, preview).text and len(fake.created) == 1


def test_mensagem_mandada_e_escapada(client, fake):
    assert "Falamansa - Xote &lt;b&gt;" in send(client, text="Falamansa - Xote <b>\nSumida")


def test_musicas_so_entram_em_cena_na_primeira_vez(client, fake):
    login(client)
    first, again = client.get("/review").text, client.get("/review").text
    assert 'class="fresh"' in first and 'class="fresh"' not in again
    assert 'class="fresh"' in confirm(client, first).text and 'class="fresh"' not in client.get("/review").text


@pytest.mark.parametrize("since,titles", [("0", ["Timidez", "Naquela Mesa"]), ("1", ["Naquela Mesa"]), ("9", []),
                                          ("-1", ["Timidez", "Naquela Mesa"])])
def test_progresso_diz_as_musicas_uma_a_uma(client, fake, since, titles):
    post(client, "/mix", text=LINK)
    sessions.SESSIONS[SID]["job"]["progress"] = {"current": 2, "total": 4, "title": "Naquela Mesa"}
    assert client.get(f"/progress?desde={since}").json["titles"] == titles
    assert "titles" not in client.get("/progress").json and "titles" not in client.get("/progress?desde=x").json


def test_titulo_da_pagina_inicial_vem_completo_sem_javascript(client):
    title = re.search(r"<h1.*?</h1>", client.get("/").text, re.S)[0]
    assert title == "<h1>Sua lista do YouTube no Spotify</h1>"


def test_sem_nome_nem_material_de_outra_marca(client):
    assert "suno" not in client.get("/").text.lower()


def test_minhas_playlists_so_fora_do_inicio_e_so_capas_de_hosts_conhecidos(client, fake):
    saved_history().write_text(json.dumps({"data": "2026-12-25T10:00:00", "nome": "Forró <b>", "quantidade": 3,
                                            "link": "https://open.spotify.com/playlist/abc",
                                            "capas": ["https://i.scdn.co/image/x", "javascript:alert(1)", 7]}), encoding="utf-8")
    assert "Forr" + chr(243) + " &lt;b&gt;" not in client.get("/").text
    html = client.get("/historico").text
    assert "Forró &lt;b&gt;" in html
    assert 'src="https://i.scdn.co/image/x"' in html and "javascript:alert" not in html


def test_inicio_nao_escreve_marcacao_na_tela(client):
    html = client.get("/").text
    assert html.count("<figure><svg") >= 8 and "&lt;figure" not in html


def test_progresso_entrega_so_capas_do_spotify(client, monkeypatch):
    tracks = [matching.Track(name, ["A"], 100) for name in ["um", "dois"]]
    monkeypatch.setitem(sessions.SESSIONS[SID], "job", {"tracks": tracks, "progress": {"current": 2, "total": 2, "title": "dois"},
                                           "covers": ["https://i.scdn.co/image/x", "http://outro/y"]})
    found = client.get("/progress?desde=0").get_json()
    assert found["titles"] == ["um", "dois"] and found["covers"] == ["https://i.scdn.co/image/x", ""]


def test_colar_o_mesmo_mix_adiciona_so_as_novas(client, fake):
    html, mix = done(client)  # duas certas entram
    first = list(fake.created)
    sessions.SESSIONS.clear()  # como depois de reiniciar o app
    review = send(client, text=LINK)
    link = "https://open.spotify.com/playlist/abc"
    assert f'name="destino" value="{link}"' in review and "Já está na playlist" in review
    post(client, "/create", mix=mix_id(review), certa=["0", "1"], destino=link)
    assert "Nada de novo" in client.get("/review").text and fake.created == first
    post(client, "/create", mix=mix_id(review), certa=["0"], escolha1="0", destino=link)
    assert fake.created == first and len(past(client)) == 1
    saved = history.read_history("usuario")[0]
    assert saved["quantidade"] == len(saved["faixas"]) == 3


def other_browser():
    client = new_client()
    client.set_cookie(sessions.COOKIE, "o" * 43, domain="127.0.0.1")
    return client


def test_outra_sessao_nao_ve_nem_mexe(client, fake):
    done(client)
    other = other_browser()
    assert "playlist/abc" not in other.get("/historico").text + other.get("/").text
    assert "Cole um link" in other.get("/review", follow_redirects=True).text
    assert other.get("/progress").json == {}
    assert post(other, "/mix", text=LINK).status_code == 400  # o token de formulário é de outra sessão
    assert "playlist/abc" in client.get("/historico").text


def test_outra_conta_no_mesmo_navegador_nao_ve_o_historico(client, fake, monkeypatch):
    done(client)
    post(client, "/logout")
    assert "playlist/abc" not in client.get("/historico").text
    monkeypatch.setattr(spotify, "me", lambda token: ("outra", "Outra"))
    login(client)
    assert "playlist/abc" not in client.get("/historico").text


def test_login_troca_o_cookie(client, fake, monkeypatch):
    ids = iter(["a" * 43, "b" * 43])
    monkeypatch.setattr(sessions, "new_sid", lambda: next(ids))
    client.get("/")
    planted = client.get_cookie(sessions.COOKIE, domain="127.0.0.1").value
    with client.application.test_request_context(headers={"Cookie": f"{sessions.COOKIE}={planted}"}):
        sessions.renew_session()
        assert sessions.sid() != planted


def test_sem_saber_a_conta_ainda_cria_a_playlist(client, fake, monkeypatch):
    def refuse(token):
        raise spotify.SpotifyError("O Spotify respondeu com erro 403.", 403)

    monkeypatch.setattr(spotify, "me", refuse)
    assert "playlist/abc" in done(client)[0]
    assert "playlist/abc" not in client.get("/historico").text


def test_cabecalhos_de_protecao_e_todo_script_marcado(client, fake):
    done(client)
    for url in ("/", "/historico", "/review", "/nao-existe"):
        response = client.get(url, follow_redirects=True)
        policy = response.headers["Content-Security-Policy"]
        nonce = re.search(r"'nonce-([^']+)'", policy)[1]
        tags = re.findall(r"<script[^>]*>", response.text)
        assert tags and set(tags) == {f'<script nonce="{nonce}">'}, url
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in policy


def test_visitas_anonimas_em_massa_nao_apagam_quem_esta_usando(client, fake, monkeypatch):
    done(client)
    monkeypatch.setattr(sessions, "MAX_SESSIONS", 3)
    ids = iter(f"{n:043}" for n in range(10))
    monkeypatch.setattr(sessions, "new_sid", lambda: next(ids))
    for _ in range(10):
        new_client().get("/")
    assert len(sessions.SESSIONS) == 3 and "job" in sessions.SESSIONS[SID]


def test_muitos_envios_seguidos_sao_freados_e_depois_liberados(client, fake, monkeypatch):
    monkeypatch.setattr(security, "MAX_POSTS", 3)
    clock = [1000.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: clock[0])
    codes = [client.post("/mix", data={"csrf": "errado"}).status_code for _ in range(5)]
    assert codes == [400] * 5  # envio forjado (de outro site) é recusado sem gastar o limite de ninguém
    assert [post(client, "/logout").status_code for _ in range(5)] == [302, 302, 302, 429, 429]
    assert client.get("/").status_code == 200
    clock[0] += 61
    assert post(client, "/mix", text=LINK).status_code != 429


def test_capa_enorme_nao_fica_guardada_na_memoria(client, fake):
    login(client)
    send(client, text=LINK)
    client.get("/review", follow_redirects=True)
    huge = (io.BytesIO(b"\xff\xd8\xff" + b"0" * 2_000_000), "foto.jpg")
    post(client, "/create", cover=huge, mix=sessions.SESSIONS[SID]["job"]["id"])
    assert len(sessions.SESSIONS[SID]["job"]["cover"]) == spotify.MAX_COVER + 1


def test_recarregar_a_conferencia_varias_vezes_busca_uma_vez_so(client, fake, monkeypatch):
    login(client)
    searches, real = [], lookup.find_all

    def slow(token, job):
        searches.append(1)
        time.sleep(.3)
        return real(token, job)

    monkeypatch.setattr(lookup, "find_all", slow)

    def reload():
        other = new_client()
        other.set_cookie(sessions.COOKIE, SID, domain="127.0.0.1")
        other.get("/review?buscar=1")

    threads = [threading.Thread(target=reload) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert searches == [1]


def test_volta_falsa_do_login_nao_cancela_o_login_em_andamento(client, fake):
    post(client, "/mix", text=LINK)
    state = sessions.SESSIONS[SID]["oauth_state"]
    client.get("/callback?error=x")
    client.get("/callback?code=c&state=errado")
    assert sessions.SESSIONS[SID]["oauth_state"] == state


def test_formula_depois_de_virgula_tambem_e_neutralizada():
    assert downloads.cell("x,=1+1, @y") == "x,'=1+1, '@y"
    assert downloads.cell("=1+1") == "'=1+1"
    assert downloads.cell("Ontem, hoje e amanhã") == "Ontem, hoje e amanhã"


def test_cheio_saem_primeiro_as_sessoes_anonimas(client, fake, monkeypatch):
    done(client)
    sessions.SESSIONS[SID].pop("job")  # entrou e não tem nada em andamento
    monkeypatch.setattr(sessions, "MAX_SESSIONS", 3)
    ids = iter(f"{n:043}" for n in range(10))
    monkeypatch.setattr(sessions, "new_sid", lambda: next(ids))
    for _ in range(10):
        visitor = new_client()
        sessions.SESSIONS.setdefault(f"anonimo{_}", {"job": {}})  # anônimo que colou uma lista
        visitor.get("/")
    assert SID in sessions.SESSIONS


def test_enxurrada_de_um_endereco_nao_apaga_a_conferencia_de_quem_nao_entrou(client, monkeypatch):
    monkeypatch.setattr(sessions, "MAX_SESSIONS", 3)
    ids = iter(f"{n:043}" for n in range(10))
    monkeypatch.setattr(sessions, "new_sid", lambda: next(ids))
    client.set_cookie(sessions.COOKIE, SID, domain="127.0.0.1")
    assert post(client, "/mix", text="A - um\nB - dois").status_code == 302
    for _ in range(6):
        visitor = new_client()
        visitor.environ_base["REMOTE_ADDR"] = "10.0.0.9"
        visitor.get("/")
        value = visitor.get_cookie(sessions.COOKIE, domain="127.0.0.1").value
        visitor.post("/mix", data={"csrf": sessions.csrf_for(value), "text": "C - tres\nD - quatro"})
    assert "job" in sessions.SESSIONS.get(SID, {})


@pytest.mark.parametrize("title", ['x,"=cmd', 'x, " =1', 'x;"@y', '"=1+1'])
def test_formula_escondida_atras_de_aspas(title):
    for cell in re.split("[,;]", downloads.cell(title)):
        assert not cell.strip().strip('"').strip().startswith(("=", "@"))


def test_dois_cookies_com_o_mesmo_nome_nao_valem(client, fake):
    login(client)
    cookie = f"{sessions.COOKIE}={'a' * 43}; {sessions.COOKIE}={SID}"
    with web.app.test_request_context(headers={"Cookie": cookie}):
        sessions.sid()
        assert sessions.g.new_cookie  # nenhum dos dois foi aceito


def test_conta_conectada_aparece_na_conferencia(client, fake):
    login(client)
    html = client.get("/review").text
    assert "Vai para a conta <strong>Ana &lt;b&gt;</strong>" in html
    sessions.SESSIONS.clear()  # depois de reiniciar, o nome vem do login salvo
    client.set_cookie(sessions.COOKIE, client.get_cookie(sessions.COOKIE, domain="127.0.0.1").value, domain="127.0.0.1")
    assert "Ana &lt;b&gt;" in client.get("/").text


def test_envio_grande_sem_arquivo_e_recusado(client, fake):
    response = post(client, "/mix", text="a\n" * 200_000)
    assert response.status_code == 413 and fake.mixes == []


def test_lista_enorme_vira_so_as_primeiras():
    name, tracks, _, note = read_list("a\n" * 5000)
    assert len(tracks) == 100 and "5000 músicas" in note


def test_link_gigante_nao_vai_para_o_urlparse(monkeypatch):
    monkeypatch.setattr("mixponte.youtube.urlparse", lambda url: pytest.fail("não deveria ler"))
    assert youtube.query("youtube.com/?v=" + "a" * 3000) == {}


def test_publicado_o_envio_sem_token_tambem_conta(client, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC", "https://ponte.example")
    monkeypatch.setattr(security, "MAX_POSTS", 1)
    security.POSTS.clear()
    codes = [client.post("/mix", base_url=BASE).status_code for _ in range(2)]
    assert codes == [400, 429]


def test_volta_do_login_entra_no_limite(client, monkeypatch):
    monkeypatch.setattr(security, "MAX_POSTS", 1)
    security.POSTS.clear()
    codes = [client.get("/callback", base_url=BASE).status_code for _ in range(2)]
    assert codes[1] == 429


def test_ipv6_conta_o_bloco_inteiro(client, monkeypatch):
    monkeypatch.setattr(security, "MAX_POSTS", 1)
    security.POSTS.clear()
    codes = [client.get("/callback", base_url=BASE, environ_base={"REMOTE_ADDR": f"2001:db8::{n}"}).status_code
             for n in (1, 2)]
    assert codes[1] == 429


def test_sem_vaga_para_ler_o_youtube_responde_429(client, fake, monkeypatch):
    monkeypatch.setattr(web, "READS", threading.BoundedSemaphore(1))
    web.READS.acquire()
    assert post(client, "/mix", text=LINK).status_code == 429


def test_sessao_guarda_so_os_campos_usados():
    form = web.MultiDict([("certa", "0"), ("escolha1", "x" * 999), ("lixo", "y"), ("csrf", "z")])
    kept = web.kept(form, [{}, {}])
    assert set(kept) == {"certa", "escolha1"} and len(kept["escolha1"]) == 200


def test_historico_tem_uma_linha_por_playlist_e_um_limite(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path / ".contas")
    monkeypatch.setattr(history, "MAX_PLAYLISTS", 3)
    link = "https://open.spotify.com/playlist/"
    for number in [1, 1, 1, 2, 3, 4]:
        history.remember({"name": f"n{number}", "url": link + str(number), "added": []}, "usuario")
    assert len(history.history_file("usuario").read_text(encoding="utf-8").splitlines()) == 3
    assert [entry["nome"] for entry in history.read_history("usuario")] == ["n4", "n3", "n2"]


def test_busca_em_andamento_nao_segura_o_pedido(client, fake):
    login(client)
    sessions.SESSIONS[SID]["job"]["searching"] = busy = threading.Lock()
    busy.acquire()
    response = client.get("/review?buscar=1")
    assert response.headers["Refresh"] == "3" and "location.replace" not in response.text and fake.queries == []


def test_nome_so_com_espacos_nao_renomeia(client, fake):
    _, mix = done(client)
    post(client, "/rename", mix=mix, name="   ")
    assert "Escreva um nome" in client.get("/review").text
    assert past(client)[0][1] == "Mix: Timidez"


def test_link_recusado_continua_no_campo_sem_virar_html(client, fake):
    html = post(client, "/mix", text="https://example.com/</textarea><script>x</script>").text
    assert "&lt;/textarea&gt;&lt;script&gt;x" in html and "<script>x" not in html
    assert "example.com" not in client.get("/").text


ENGLISH = {"Accept-Language": "en-US,en;q=0.9,pt;q=0.5"}


def mensagens(source):
    """Frases em português que o código manda para a tela sem passar por t(): só são traduzidas lá."""
    def texto(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value
        elif isinstance(node, ast.JoinedStr):  # f-string com palavras não tem tradução possível
            fixo = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
            if re.search(r"[^\W\d_]", fixo) and fixo != "imagem respondeu ":  # essa vai só para o log
                yield "f-string: " + fixo

    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            called = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if called in {"ValueError", "RuntimeError", "SpotifyError", "InvalidGrant", "back", "t"} and node.args:
                yield from texto(node.args[0])
            for keyword in node.keywords:
                if keyword.arg == "notice":
                    yield from texto(keyword.value)
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Subscript):
            if getattr(node.targets[0].slice, "value", None) in ("notice", "message"):
                yield from texto(node.value)


def test_toda_frase_tem_traducao():
    root = ROOT
    texts = set()
    for name in [p.relative_to(ROOT) for p in (ROOT / "mixponte").glob("*.py") if p.name != "i18n.py"]:
        texts.update(mensagens(root / name))
    for template in root.glob("mixponte/templates/**/*.html"):
        for call in re.findall(r'\bt\(((?:"[^"]*"|[^()"]|\([^()]*\))*)', template.read_text(encoding="utf-8")):
            texts.update(re.findall(r'"([^"]*)"', call))  # inclui os dois lados de um "a if x else b"
    texts |= {config.NO_CLIENT_ID, playlists.CHECK, playlists.UNEXPECTED, web.CREATING, web.EXPIRED, web.PICK_ONE, *web.ERRORS.values(),
              spotify.UNEXPECTED, youtube.NO_PLAYLIST, "No mix", "Na playlist", "Na lista"}
    assert len(texts - {""}) > 120 and not sorted(texts - set(i18n.EN) - {""})


def test_telas_em_ingles_sem_sobra_em_portugues(client, fake):
    client.environ_base["HTTP_ACCEPT_LANGUAGE"] = ENGLISH["Accept-Language"]
    pages = [client.get("/").text]
    login(client)
    pages.append(client.get("/review").text)
    pages.append(confirm(client, pages[-1]).text)
    pages += [client.get("/historico").text, client.get("/nao-existe").text]
    assert 'lang="en"' in pages[0] and "Paste a link, a list or a song." in pages[0]
    assert "Create private playlist" in pages[1] and "Open in Spotify" in pages[2] and "My playlists" in pages[3]
    for html in pages:
        text = re.sub(r"(?s)<style>.*?</style>|<!--.*?-->|//[^\n]*", "", html)  # comentários do CSS e do JS ficam
        assert not re.findall(r"(?i)\b(você|não|músicas?|playlists criadas|cole|criar|salvar|nenhuma|conferir|certas)\b(?! - )", text), text[:200]


def test_sem_preferencia_ou_em_portugues_fica_em_portugues(client):
    for headers in ({}, {"Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8"}, {"Accept-Language": "*"}):
        assert "Cole um link, uma lista ou uma música." in client.get("/", headers=headers).text


def test_erro_durante_a_busca_sai_no_idioma_do_navegador(client, fake, monkeypatch):
    def search(token, query):  # como spotify._call: a frase é montada na hora, dentro da busca em paralelo
        raise spotify.SpotifyError(i18n.t("O Spotify respondeu com erro {status}.", status=500), 500)

    client.environ_base["HTTP_ACCEPT_LANGUAGE"] = ENGLISH["Accept-Language"]
    login(client)
    monkeypatch.setattr(spotify, "search", search)
    assert "Spotify returned error 500." in client.get("/review").text


def test_csv_em_ingles_usa_virgula_e_cabecalho_em_ingles(client, fake):
    client.environ_base["HTTP_ACCEPT_LANGUAGE"] = ENGLISH["Accept-Language"]
    login(client)
    data = export(client, "csv", mix_id(client.get("/review").text)).decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(data, newline=""), delimiter=","))
    assert rows[0] == ["Artist", "Song", "Length"] and len(rows[1]) == 3


def test_data_do_historico_em_ingles(client, fake):
    done(client)
    assert re.search(r"[A-Z][a-z]{2} \d{2}, \d{4}", client.get("/historico", headers=ENGLISH).text)


def test_erro_ao_criar_sai_em_ingles(client, fake):
    client.environ_base["HTTP_ACCEPT_LANGUAGE"] = ENGLISH["Accept-Language"]
    fake.create_error = spotify.SpotifyError("Não foi possível falar com o Spotify.", None)
    login(client)
    html = confirm(client).text
    assert "reach Spotify." in html and "Check on Spotify whether the playlist was created" in html


def test_novas_conta_as_que_entraram_numa_falha_parcial(client, fake):
    login(client)
    confirm(client, certa=["0"])  # playlist com uma música
    review = send(client, text=LINK)
    link = "https://open.spotify.com/playlist/abc"
    fake.add_error = spotify.PartialError("O Spotify respondeu com erro 500.", 500, link, 0)
    post(client, "/create", mix=mix_id(review), certa=["3"], destino=link)
    fake.add_error = spotify.PartialError("O Spotify respondeu com erro 500.", 500, link, 1)
    post(client, "/add", mix=mix_id(review), certa=["3"], escolha1="0")  # só a primeira das duas entra
    assert "1 <small>nova</small>" in client.get("/review").text
