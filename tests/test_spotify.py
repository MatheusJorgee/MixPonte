import base64
import hashlib
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from mixponte import spotify


class Response:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code = status
        self.body = body
        self.headers = headers or {}

    def json(self):
        if self.body is None:
            raise requests.JSONDecodeError("sem JSON", "", 0)
        return self.body


@pytest.fixture
def http(monkeypatch):
    """Fila de respostas; guarda as chamadas e as esperas."""
    class Http:
        responses, calls, sleeps = [], [], []

    Http.responses, Http.calls, Http.sleeps = [], [], []

    def request(method, url, **kw):
        Http.calls.append((method, url, kw))
        item = Http.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(requests, "request", request)
    monkeypatch.setattr(spotify.time, "sleep", Http.sleeps.append)
    return Http


def test_pkce():
    url, state, verifier = spotify.auth_url("cid", "http://127.0.0.1:8888/callback")
    assert url.startswith("https://accounts.spotify.com/authorize?")
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    digest = hashlib.sha256(verifier.encode()).digest()
    assert q == {
        "client_id": "cid",
        "response_type": "code",
        "redirect_uri": "http://127.0.0.1:8888/callback",
        "scope": "playlist-modify-private ugc-image-upload",
        "state": state,
        "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
    }
    assert 43 <= len(verifier) <= 128 and state
    assert spotify.auth_url("cid", "x")[1:] != (state, verifier)


def test_token_sem_secret(http):
    http.responses += [Response(body={"access_token": "tok", "refresh_token": "ref"})]
    assert spotify.get_token("cid", "uri", "code123", "ver") == ("tok", "ref")
    method, url, kw = http.calls[0]
    assert (method, url) == ("POST", "https://accounts.spotify.com/api/token")
    assert kw["data"] == {"grant_type": "authorization_code", "client_id": "cid",
                          "redirect_uri": "uri", "code": "code123", "code_verifier": "ver"}
    assert kw["timeout"] == 15 and "auth" not in kw and "headers" not in kw


def test_busca(http):
    item = {"name": "Nome", "uri": "spotify:track:1", "duration_ms": 190500,
            "artists": [{"name": "A"}, {"name": "B"}],
            "album": {"images": [{"url": "https://i.scdn.co/image/grande"}, {"url": "https://i.scdn.co/image/media"}, {"url": "https://i.scdn.co/image/pequena"}]}}
    http.responses += [Response(body={"tracks": {"items": [item, None]}})]
    assert spotify.search("tok", "q" * 300) == [spotify.Track("Nome", ["A", "B"], 190, "spotify:track:1", "https://i.scdn.co/image/media")]
    method, url, kw = http.calls[0]
    assert (method, url) == ("GET", "https://api.spotify.com/v1/search")
    assert kw["params"] == {"type": "track", "limit": 10, "q": "q" * 250}
    assert kw["headers"] == {"Authorization": "Bearer tok"}
    assert kw["timeout"] == 15


def ok():
    return Response(body={"tracks": {"items": []}})


def test_429(http):
    http.responses += [Response(429, headers={"Retry-After": "2"}), ok()]
    assert spotify.search("tok", "x") == []
    assert http.sleeps == pytest.approx([2], abs=0.1)


def test_429_no_maximo_3_repeticoes(http):
    http.responses += [Response(429, headers={"Retry-After": "2"}) for _ in range(4)]
    with pytest.raises(spotify.SpotifyError) as e:
        spotify.search("tok", "x")
    assert e.value.status == 429
    assert len(http.calls) == 4 and http.sleeps == pytest.approx([2, 2, 2], abs=0.1)


@pytest.mark.parametrize("body", [
    {"reason": "QUOTA_EXCEEDED"},
    {"error": {"status": 429, "reason": "QUOTA_EXCEEDED"}},
])
def test_cota(http, body):
    http.responses += [Response(429, body, {"Retry-After": "2"})]
    with pytest.raises(spotify.SpotifyError) as e:
        spotify.search("tok", "x")
    assert e.value.status == 429 and len(http.calls) == 1 and http.sleeps == []


@pytest.mark.parametrize("item", [
    Response(401, {"error": {"message": "segredo tok"}}),
    Response(200),  # corpo que não é JSON
    requests.ConnectionError("segredo tok"),
])
def test_erros_viram_spotify_error_sem_segredos(http, item):
    http.responses += [item]
    with pytest.raises(spotify.SpotifyError) as e:
        spotify.search("tok", "x")
    assert "tok" not in str(e.value)
    # sem exceção encadeada: o traceback não pode carregar o corpo da resposta
    assert e.value.__context__ is None or e.value.__suppress_context__


def created():
    return Response(201, {"id": "p1", "external_urls": {"spotify": "https://open.spotify.com/playlist/p1"}})


def uris(n):
    return [f"spotify:track:{i}" for i in range(n)]


def test_criacao(http):
    http.responses += [created(), Response(201, {}), Response(201, {})]
    assert spotify.create_playlist("tok", "Mix", uris(150)) == ("https://open.spotify.com/playlist/p1", 150)
    assert [(m, u) for m, u, _ in http.calls] == [
        ("POST", "https://api.spotify.com/v1/me/playlists"),
        ("POST", "https://api.spotify.com/v1/playlists/p1/items"),
        ("POST", "https://api.spotify.com/v1/playlists/p1/items"),
    ]
    assert http.calls[0][2]["json"] == {"name": "Mix", "public": False}
    assert [c[2]["json"]["uris"] for c in http.calls[1:]] == [uris(150)[:100], uris(150)[100:]]


@pytest.mark.parametrize("failure", [Response(500), requests.Timeout()])
def test_falha_parcial(http, failure):
    http.responses += [created(), Response(201, {}), failure]
    with pytest.raises(spotify.PartialError) as e:
        spotify.create_playlist("tok", "Mix", uris(150))
    assert e.value.added == 100
    assert e.value.url == "https://open.spotify.com/playlist/p1"
    assert e.value.status == getattr(failure, "status_code", None)


def test_429_espera_longa_nao_trava(http):
    http.responses += [Response(429, headers={"Retry-After": "31"})]
    with pytest.raises(spotify.SpotifyError, match="mais tarde") as e:
        spotify.search("tok", "x")
    assert e.value.status == 429 and len(http.calls) == 1 and http.sleeps == []


def test_429_no_limite_ainda_espera(http):
    http.responses += [Response(429, headers={"Retry-After": "30"}), ok()]
    assert spotify.search("tok", "x") == []
    assert http.sleeps == pytest.approx([30], abs=0.1)


def test_429_espera_longa_no_lote_vira_falha_parcial(http):
    http.responses += [created(), Response(201, {}), Response(429, headers={"Retry-After": "86400"})]
    with pytest.raises(spotify.PartialError, match="mais tarde") as e:
        spotify.create_playlist("tok", "Mix", uris(150))
    assert (e.value.status, e.value.added) == (429, 100)
    assert e.value.url == "https://open.spotify.com/playlist/p1"
    assert http.sleeps == []


@pytest.mark.parametrize("body, kept", [
    ({"access_token": "a2", "refresh_token": "r2"}, "r2"),
    ({"access_token": "a2"}, "r1"),
])
def test_refresh(http, body, kept):
    http.responses += [Response(body=body)]
    assert spotify.refresh("cid", "r1") == ("a2", kept)
    method, url, kw = http.calls[0]
    assert (method, url) == ("POST", "https://accounts.spotify.com/api/token")
    assert kw["data"] == {"grant_type": "refresh_token", "refresh_token": "r1", "client_id": "cid"}
    assert "auth" not in kw and "headers" not in kw


@pytest.mark.parametrize("body, status", [
    ({"error": "invalid_grant", "error_description": "Refresh token revoked"}, 401),
    ({"error": "invalid_client"}, 400),
    (None, 400),
])
def test_refresh_recusado(http, body, status):
    http.responses += [Response(400, body)]
    with pytest.raises(spotify.SpotifyError) as e:
        spotify.refresh("cid", "r1")
    assert e.value.status == status and "r1" not in str(e.value)
    assert isinstance(e.value, spotify.InvalidGrant) == (status == 401)


def test_token_salvo_lido_e_esquecido(tmp_path):
    path = tmp_path / ".token.json"
    assert spotify.load_refresh(path) is None
    spotify.save_refresh("ref", path)
    assert spotify.load_refresh(path) == "ref"
    spotify.forget_refresh(path)
    spotify.forget_refresh(path)  # sem arquivo não é erro
    assert not path.exists()


@pytest.mark.parametrize("content", [
    b"", b"{quebrado", b"\xff\xfe\x00", b"[]", b"null",
    b'{"scope": "playlist-modify-private ugc-image-upload"}',
    b'{"refresh_token": 5, "scope": "playlist-modify-private ugc-image-upload"}',
    b'{"refresh_token": "ref", "scope": "playlist-modify-private"}',  # escopo antigo
])
def test_token_ilegivel_ou_antigo(tmp_path, content):
    path = tmp_path / ".token.json"
    path.write_bytes(content)
    assert spotify.load_refresh(path) is None


def test_acrescentar(http):
    http.responses += [Response(201, {}), Response(201, {})]
    assert spotify.add_items("tok", "p1", uris(150)) == 150
    assert [u for _, u, _ in http.calls] == ["https://api.spotify.com/v1/playlists/p1/items"] * 2


def test_acrescentar_falha_diz_quantas_entraram(http):
    http.responses += [Response(201, {}), Response(500)]
    with pytest.raises(spotify.PartialError) as e:
        spotify.add_items("tok", "p1", uris(150))
    assert (e.value.added, e.value.status) == (100, 500)


@pytest.mark.parametrize("name, sent", [("  Novo  ", "Novo"), ("n" * 150, "n" * 100)])
def test_renomear(http, name, sent):
    http.responses += [Response(200)]  # corpo vazio
    spotify.rename_playlist("tok", "p1", name)
    method, url, kw = http.calls[0]
    assert (method, url) == ("PUT", "https://api.spotify.com/v1/playlists/p1")
    assert kw["json"] == {"name": sent}
    assert kw["headers"] == {"Authorization": "Bearer tok"}


def test_renomear_vazio_nao_chama(http):
    with pytest.raises(spotify.SpotifyError):
        spotify.rename_playlist("tok", "p1", "   ")
    assert http.calls == []


JPEG = b"\xff\xd8\xff" + b"0" * 100


def test_capa(http):
    http.responses += [Response(202)]  # corpo vazio
    spotify.set_cover("tok", "p1", JPEG)
    method, url, kw = http.calls[0]
    assert (method, url) == ("PUT", "https://api.spotify.com/v1/playlists/p1/images")
    assert base64.b64decode(kw["data"]) == JPEG
    assert kw["headers"] == {"Authorization": "Bearer tok", "Content-Type": "image/jpeg"}


@pytest.mark.parametrize("image", [b"", b"\x89PNG\r\n", JPEG + b"0" * 190_000])
def test_capa_recusada_antes_de_chamar(http, image):
    with pytest.raises(spotify.SpotifyError):
        spotify.set_cover("tok", "p1", image)
    assert http.calls == []


def test_capa_403(http):
    http.responses += [Response(403)]
    with pytest.raises(spotify.SpotifyError) as e:
        spotify.set_cover("tok", "p1", JPEG)
    assert e.value.status == 403


@pytest.mark.parametrize("call,body", [
    (lambda: spotify.search("tok", "x"), {}),
    (lambda: spotify.search("tok", "x"), []),
    (lambda: spotify.search("tok", "x"), {"tracks": None}),
    (lambda: spotify.search("tok", "x"), {"tracks": {"items": [{"name": "segredo"}]}}),
    (lambda: spotify.get_token("cid", "uri", "code", "ver"), {"access_token": "segredo"}),
    (lambda: spotify.refresh("cid", "r1"), {"token_type": "segredo"}),
    (lambda: spotify.create_playlist("tok", "Mix", ["u"]), {"id": "segredo"}),
    (lambda: spotify.create_playlist("tok", "Mix", ["u"]), {"external_urls": {"spotify": "segredo"}})])
def test_sucesso_incompleto_vira_spotify_error(http, call, body):
    http.responses += [Response(200, body)]
    with pytest.raises(spotify.SpotifyError, match="inesperada") as e:
        call()
    assert "segredo" not in str(e.value) and e.value.__suppress_context__ and len(http.calls) == 1


def test_429_segura_as_outras_buscas(monkeypatch):
    """Enquanto uma busca espera o Retry-After, nenhuma outra sai; e esperas simultâneas não se somam."""
    calls, refused, lock, both = [], [], threading.Lock(), threading.Barrier(2, timeout=5)

    def request(method, url, **kw):
        query = kw["params"]["q"]
        with lock:
            calls.append((query, time.monotonic()))
            first = query != "c" and query not in refused
            if first:
                refused.append(query)
        if first:
            both.wait()
            return Response(429, headers={"Retry-After": "1"})
        return ok()

    monkeypatch.setattr(requests, "request", request)
    start = time.monotonic()
    threads = [threading.Thread(target=spotify.search, args=("tok", q)) for q in "ab"]
    for thread in threads:
        thread.start()
    time.sleep(0.3)
    spotify.search("tok", "c")
    for thread in threads:
        thread.join(5)
    assert sorted(q for q, _ in calls) == ["a", "a", "b", "b", "c"]
    assert all(0.9 < when - start < 1.8 for _, when in calls[2:])
