"""Cliente do Spotify (OAuth PKCE, sem client secret). Nunca registrar token nem código."""
import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode

import requests

from matching import Track

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"
SCOPE = "playlist-modify-private"
MAX_WAIT = 30  # segundos de Retry-After que vale a pena esperar


class SpotifyError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class PartialError(SpotifyError):
    """A playlist foi criada, mas nem todas as músicas entraram."""

    def __init__(self, message, status, url, added):
        super().__init__(message, status)
        self.url = url
        self.added = added


def _call(method, url, **kw):
    for attempt in range(4):
        # "from None": a exceção original pode carregar o corpo da resposta (com o token)
        try:
            response = requests.request(method, url, timeout=15, **kw)
        except requests.RequestException:
            raise SpotifyError("Não foi possível falar com o Spotify.") from None
        status = response.status_code
        if status == 429:
            try:
                body = response.json()
                reason = body.get("reason") or body.get("error", {}).get("reason")
            except (ValueError, AttributeError):
                reason = None
            if reason == "QUOTA_EXCEEDED":
                raise SpotifyError("A cota do app no Spotify acabou.", status)
            if attempt < 3:
                wait = response.headers.get("Retry-After", "")
                seconds = int(wait) if wait.isdigit() else 1
                if seconds > MAX_WAIT:  # não prender a requisição web
                    raise SpotifyError("O Spotify pediu uma pausa longa. Tente de novo mais tarde.", status)
                time.sleep(seconds)
                continue
        if not 200 <= status < 300:
            raise SpotifyError(f"O Spotify respondeu com erro {status}.", status)
        try:
            return response.json()
        except ValueError:
            raise SpotifyError("O Spotify respondeu de forma inesperada.", status) from None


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
    data = {"grant_type": "authorization_code", "client_id": client_id, "redirect_uri": redirect_uri,
            "code": code, "code_verifier": verifier}
    return _call("POST", f"{ACCOUNTS}/api/token", data=data)["access_token"]


def search(token, query):
    body = _call("GET", f"{API}/search", headers=_auth(token),
                 params={"type": "track", "limit": 10, "q": query[:250]})
    return [Track(t["name"], [a["name"] for a in t["artists"]], t["duration_ms"] // 1000, t["uri"])
            for t in body["tracks"]["items"] if t]


def create_playlist(token, name, uris):
    """Cria a playlist privada; devolve (url, quantas entraram)."""
    playlist = _call("POST", f"{API}/me/playlists", headers=_auth(token),
                     json={"name": name, "public": False})
    url = playlist["external_urls"]["spotify"]
    for start in range(0, len(uris), 100):
        try:
            _call("POST", f"{API}/playlists/{playlist['id']}/items", headers=_auth(token),
                  json={"uris": uris[start:start + 100]})
        except SpotifyError as error:
            raise PartialError(str(error), error.status, url, start) from None
    return url, len(uris)
