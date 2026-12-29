"""O login no Spotify desta sessão."""
import logging
import time

from . import spotify
from .config import REDIRECT_URI, client_id
from .sessions import STATE, TOKEN_LOCK, token_file

log = logging.getLogger(__name__)
TOKEN_SECONDS = 3000  # o acesso do Spotify vale 3600 s; renovar com folga


def current_user():
    """A conta do Spotify desta sessão, ou None."""
    return STATE.get("user") or spotify.load_user(token_file())


def account_name():
    """O nome da conta conectada, para a pessoa ver em qual conta a playlist vai entrar."""
    return STATE.get("name") or spotify.load_name(token_file())


def authorize_url():
    url, STATE["oauth_state"], STATE["verifier"] = spotify.auth_url(client_id(), REDIRECT_URI)
    return url + ("&show_dialog=true" if STATE.get("switch") else "")  # depois de sair: deixar trocar de conta


def logged():
    return "token" in STATE or spotify.load_refresh(token_file()) is not None


def keep_login(access, refresh_token):
    user = current_user()
    name = account_name()
    if not (user and name):
        try:
            user, name = spotify.me(access)
        except spotify.SpotifyError:  # entrar não depende disso: sem a conta, só o histórico não aparece
            log.warning("O Spotify não disse qual é a conta", exc_info=True)
    STATE.update(token=access, expires=time.time() + TOKEN_SECONDS, user=user, name=name)
    STATE.pop("switch", None)
    try:
        spotify.save_refresh(refresh_token, token_file(), user, name)
    except OSError:
        log.warning("Não foi possível gravar o arquivo de login")
        STATE["notice"] = "Não foi possível salvar o login neste computador: será preciso entrar de novo depois."


def current_token():
    """Token de acesso válido, renovado pelo login salvo se preciso; None = precisa entrar."""
    with TOKEN_LOCK:
        if "token" in STATE and time.time() < STATE["expires"]:
            return STATE["token"]
        STATE.pop("token", None)
        saved = spotify.load_refresh(token_file())
        if not (saved and client_id()):
            return None
        try:
            access, refresh_token = spotify.refresh(client_id(), saved)
        except spotify.InvalidGrant:  # qualquer outro erro mantém o login salvo
            spotify.forget_refresh(token_file())
            return None
        keep_login(access, refresh_token)
        return access
