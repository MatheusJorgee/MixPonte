"""Cliente do Spotify (OAuth PKCE, sem client secret). Nunca registrar token nem código."""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken

from matching import Track
from idioma import t

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"
SCOPE = "playlist-modify-private ugc-image-upload"
MAX_WAIT = 30  # segundos de Retry-After que vale a pena esperar
UNEXPECTED = "O Spotify respondeu de forma inesperada."
PAUSE = threading.Lock()  # preso durante um Retry-After: a pausa vale para todas as chamadas, não só a que levou o 429
MAX_COVER = 190_000  # bytes; em base64 cabe no limite de 256 KB do Spotify


class SpotifyError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class InvalidGrant(SpotifyError):
    """O login salvo expirou ou foi revogado."""


class PartialError(SpotifyError):
    """A playlist existe, mas nem todas as músicas entraram."""

    def __init__(self, message, status, url, added):
        super().__init__(message, status)
        self.url = url
        self.added = added


def _wait(response, retry):
    """Trata o 429: espera e devolve True para tentar de novo."""
    try:
        body = response.json()
        reason = body.get("reason") or body.get("error", {}).get("reason")
    except (ValueError, AttributeError):
        reason = None
    if reason == "QUOTA_EXCEEDED":
        raise SpotifyError("A cota do app no Spotify acabou.", 429)
    if not retry:
        return False
    after = response.headers.get("Retry-After", "")
    seconds = int(after) if after.isdigit() else 1
    if seconds > MAX_WAIT:  # não prender a requisição web
        raise SpotifyError("O Spotify pediu uma pausa longa. Tente de novo mais tarde.", 429)
    until = time.monotonic() + seconds
    with PAUSE:  # quem esperou a pausa de outra chamada dorme só o que falta da sua
        time.sleep(max(0, until - time.monotonic()))
    return True


def _call(method, url, empty=False, **kw):
    """empty=True: o sucesso vem sem corpo."""
    for attempt in range(4):
        with PAUSE:
            pass
        # "from None": a exceção original pode carregar o corpo da resposta (com o token)
        try:
            response = requests.request(method, url, timeout=15, **kw)
        except requests.RequestException:
            raise SpotifyError("Não foi possível falar com o Spotify.") from None
        status = response.status_code
        if status == 429 and _wait(response, attempt < 3):
            continue
        if status == 400:
            try:
                if response.json().get("error") == "invalid_grant":  # login salvo expirado ou revogado
                    raise InvalidGrant("O login no Spotify expirou ou foi revogado.", 401)
            except (ValueError, AttributeError):
                pass
        if not 200 <= status < 300:
            raise SpotifyError(t("O Spotify respondeu com erro {status}.", status=status), status)
        if empty:
            return None
        try:
            return response.json()
        except ValueError:
            raise SpotifyError(UNEXPECTED, status) from None


@contextmanager
def _complete():
    """Resposta de sucesso sem os campos esperados vira SpotifyError, sem levar o corpo junto."""
    try:
        yield
    except (KeyError, TypeError, AttributeError, IndexError):
        raise SpotifyError(UNEXPECTED) from None


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def auth_url(client_id, redirect_uri):
    """Devolve (url, state, verifier); quem chama confere o state no retorno."""
    state, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = urlencode({"client_id": client_id, "response_type": "code", "redirect_uri": redirect_uri,
                       "scope": SCOPE, "state": state, "code_challenge_method": "S256",
                       "code_challenge": challenge})
    return f"{ACCOUNTS}/authorize?{query}", state, verifier


def get_token(client_id, redirect_uri, code, verifier):
    """Devolve (access, refresh)."""
    data = {"grant_type": "authorization_code", "client_id": client_id, "redirect_uri": redirect_uri,
            "code": code, "code_verifier": verifier}
    body = _call("POST", f"{ACCOUNTS}/api/token", data=data)
    with _complete():
        return body["access_token"], body["refresh_token"]


def refresh(client_id, refresh_token):
    """Devolve (access, refresh); o Spotify nem sempre manda um refresh novo."""
    data = {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id}
    body = _call("POST", f"{ACCOUNTS}/api/token", data=data)
    with _complete():
        return body["access_token"], body.get("refresh_token") or refresh_token


def me(token):
    """O id e o nome da conta (não pede escopo)."""
    body = _call("GET", f"{API}/me", headers=_auth(token))
    with _complete():
        return str(body["id"]), str(body.get("display_name") or body["id"])


def _cipher():
    """Com MIXPONTE_KEY o login é gravado criptografado; sem ela, como está."""
    key = os.environ.get("MIXPONTE_KEY", "").strip()
    return Fernet(key) if key else None


def save_refresh(token, path, user=None, name=None):
    Path(path).parent.parent.mkdir(mode=0o700, parents=True, exist_ok=True)  # .contas também
    Path(path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)  # em servidor, só o dono lê
    cipher = _cipher()
    if cipher:
        token = cipher.encrypt(token.encode()).decode()
    saved = {"refresh_token": token, "scope": SCOPE, **({"encrypted": True} if cipher else {}), **({"user": user} if user else {}),
             **({"name": name} if name else {})}
    Path(path).touch(mode=0o600)
    Path(path).chmod(0o600)
    Path(path).write_text(json.dumps(saved), encoding="utf-8")


def load_user(path, key="user"):
    """A conta do login salvo, ou None."""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) and value else None


def load_name(path):
    return load_user(path, "name")


def load_refresh(path):
    """None se não há login salvo que sirva (ausente, ilegível ou de outro escopo)."""
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(saved, dict) or saved.get("scope") != SCOPE:
        return None
    token = saved.get("refresh_token")
    if not (isinstance(token, str) and token):
        return None
    if not saved.get("encrypted"):  # de antes da chave: passa a ser criptografado na próxima gravação
        return token
    cipher = _cipher()
    try:
        return cipher.decrypt(token.encode()).decode() if cipher else None
    except InvalidToken:  # chave trocada: a pessoa entra de novo
        return None


def forget_refresh(path):
    Path(path).unlink(missing_ok=True)


def search(token, query):
    body = _call("GET", f"{API}/search", headers=_auth(token),
                 params={"type": "track", "limit": 10, "q": query[:250]})
    with _complete():
        return [Track(item["name"], [a["name"] for a in item["artists"]], item["duration_ms"] // 1000, item["uri"],
                      ((item.get("album") or {}).get("images") or [{}])[-2:][0].get("url", ""))  # vêm da maior para a menor: a penúltima é a média
                for item in body["tracks"]["items"] if item]


def create_playlist(token, name, uris):
    """Cria a playlist privada; devolve (url, quantas entraram)."""
    playlist = _call("POST", f"{API}/me/playlists", headers=_auth(token),
                     json={"name": name, "public": False})
    with _complete():
        url, playlist_id = playlist["external_urls"]["spotify"], playlist["id"]
    try:
        return url, add_items(token, playlist_id, uris)
    except PartialError as error:
        error.url = url
        raise


def add_items(token, playlist_id, uris):
    """Acrescenta ao fim da playlist; devolve quantas entraram."""
    for start in range(0, len(uris), 100):
        try:
            _call("POST", f"{API}/playlists/{playlist_id}/items", headers=_auth(token),
                  json={"uris": uris[start:start + 100]})
        except SpotifyError as error:
            raise PartialError(str(error), error.status, None, start) from None
    return len(uris)


def rename_playlist(token, playlist_id, name):
    name = name.strip()[:100]
    if not name:
        raise SpotifyError("Escreva um nome para a playlist.")
    _call("PUT", f"{API}/playlists/{playlist_id}", empty=True, headers=_auth(token), json={"name": name})


def set_cover(token, playlist_id, jpeg):
    if not jpeg.startswith(b"\xff\xd8\xff") or len(jpeg) > MAX_COVER:
        raise SpotifyError("A capa precisa ser uma imagem JPEG de até 190 KB.")
    _call("PUT", f"{API}/playlists/{playlist_id}/images", empty=True, data=base64.b64encode(jpeg),
          headers={**_auth(token), "Content-Type": "image/jpeg"})
