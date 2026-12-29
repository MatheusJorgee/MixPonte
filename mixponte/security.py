"""Cabeçalhos, formulários, limite de envios e vagas para o trabalho lento."""
from collections import defaultdict, deque
from contextlib import contextmanager
import ipaddress
import logging
import os
import secrets
import sys
import threading
import time
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from werkzeug.middleware.proxy_fix import ProxyFix
from flask import abort, g, request

from . import config, sessions
from .config import setting
from .sessions import COOKIE, csrf_for, sid

log = logging.getLogger(__name__)
# Só roda script marcado com o número do pedido; imagens só das capas do Spotify e do YouTube.
# form-action inclui o Spotify porque colar um link pode redirecionar para o login.
POLICY = ("default-src 'self'; script-src 'nonce-{}'; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data: blob: https://*.scdn.co https://i.ytimg.com; object-src 'none'; "
          "base-uri 'none'; form-action 'self' https://accounts.spotify.com; frame-ancestors 'none'")
HEADERS = {"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",
           "Cross-Origin-Resource-Policy": "same-origin", "Permissions-Policy": "camera=(), microphone=(), geolocation=()"}


def nonce():
    if "nonce" not in g:
        g.nonce = secrets.token_urlsafe(16)
    return g.nonce


MAX_FORM = 256 * 1024  # envio sem arquivo: sobra para uma lista grande, e não pesa na memória


def limit_body():
    if request.mimetype != "multipart/form-data":  # arquivo vai para o disco; o resto fica na memória
        request.max_content_length = MAX_FORM


def check_csrf():
    if request.method == "POST" and not secrets.compare_digest(request.form.get("csrf", "").encode(), csrf_for(sid()).encode()):
        if config.PUBLIC:  # publicado, envio recusado também conta; no computador, um site qualquer travaria o dono
            throttle()
        abort(400)


@contextmanager
def slot(places):
    if not places.acquire(blocking=False):
        abort(429)
    try:
        yield
    finally:
        places.release()


# Freio contra robôs: cada envio pode ler o YouTube ou buscar no Spotify.
# shortcut: conta por IP e na memória de um processo; atrás de um proxy, usar o limite dele
MAX_POSTS = 60  # por minuto; o uso normal não passa de alguns
POSTS = defaultdict(deque)
POSTS_LOCK = threading.Lock()


def throttle():
    if request.method != "POST" and request.path != "/callback":  # a volta do login chama o Spotify
        return
    who = request.remote_addr or ""
    if ":" in who:  # IPv6: quem tem um endereço costuma ter o bloco /64 inteiro
        who = str(ipaddress.ip_network(f"{who}/64", strict=False))
    now = time.monotonic()
    with POSTS_LOCK:
        if len(POSTS) > sessions.MAX_SESSIONS:  # muitos endereços: descartar os já vencidos
            for address in [a for a, times in POSTS.items() if now - times[-1] > 60]:
                del POSTS[address]
        times = POSTS[who]
        while times and now - times[0] > 60:
            times.popleft()
        if len(times) >= MAX_POSTS:
            log.warning("Muitos pedidos de %s", request.remote_addr)
            abort(429)
        times.append(now)


def protect(response):
    response.headers.update(HEADERS)
    response.headers["Content-Security-Policy"] = POLICY.format(nonce())
    if g.get("new_cookie"):  # sem Secure só no computador, que é http em 127.0.0.1
        response.set_cookie(COOKIE, g.sid, max_age=365 * 24 * 3600, httponly=True, samesite="Lax", secure=bool(config.PUBLIC))
    return response


def install(app):
    """Liga as proteções no app; a ordem dos before_request é a de cima."""
    app.add_template_global(nonce)  # global: os moldes importados não recebem o contexto da página
    app.before_request(limit_body)
    app.before_request(check_csrf)
    app.before_request(throttle)
    app.after_request(protect)
    if config.PUBLIC:  # melhor não subir do que subir sem proteção
        address = urlsplit(config.PUBLIC)
        if address.scheme != "https" or not address.hostname or address.path or address.query or address.fragment:
            sys.exit("PUBLIC_URL precisa ser um endereço https:// sem caminho, como https://exemplo.com")
        try:
            Fernet(os.environ.get("MIXPONTE_KEY", ""))
        except ValueError:
            sys.exit("Falta MIXPONTE_KEY válida: é ela que criptografa os logins salvos (README, \"Publicar\").")
        app.config["TRUSTED_HOSTS"] = [address.hostname]
        HEADERS["Strict-Transport-Security"] = "max-age=31536000"
        # o limite por minuto precisa do endereço de quem visita, não o do proxy que faz o https
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=int(setting("PROXY_HOPS", "1")), x_proto=0, x_host=0)
