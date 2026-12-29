"""Um estado, uma trava e um token de formulário para cada navegador."""
from collections import Counter, defaultdict
import hmac
import re
import secrets
import threading

from werkzeug.local import LocalProxy
from flask import g, request

from . import config
from .storage import private

# Cada navegador tem sua sessão (cookie): estado, login, trava e token de formulário próprios.
# STATE é o da sessão do pedido; STATE["job"] junta id, origem, músicas, resultados e playlist.
# shortcut: as sessões vivem na memória de um processo; com mais de um servidor, levar para um banco
COOKIE = "__Host-mixponte" if config.PUBLIC else "mixponte"  # __Host-: outro endereço não planta nem sobrescreve
MAX_SESSIONS = 1000  # saem primeiro as sem nada em andamento; quem tinha login salvo continua logado
SESSIONS = defaultdict(dict)
LOCKS = defaultdict(threading.Lock)  # preso enquanto uma playlist está sendo criada ou alterada
TOKEN_LOCKS = defaultdict(threading.Lock)
SECRET = secrets.token_bytes(32)
STATE = LocalProxy(lambda: SESSIONS.setdefault(sid(), {"ip": request.remote_addr}))
CREATE_LOCK = LocalProxy(lambda: LOCKS[sid()])
TOKEN_LOCK = LocalProxy(lambda: TOKEN_LOCKS[sid()])  # duas renovações juntas poderiam invalidar o login salvo


def new_sid():
    return secrets.token_urlsafe(32)


def sid():
    if "sid" not in g:
        values = request.cookies.getlist(COOKIE)  # dois: alguém plantou um por cima, não vale nenhum
        value = values[0] if len(values) == 1 else ""
        g.new_cookie = not re.fullmatch(r"[A-Za-z0-9_-]{43}", value)
        g.sid = new_sid() if g.new_cookie else value
        while len(SESSIONS) >= MAX_SESSIONS and g.sid not in SESSIONS:
            # visitas em massa não podem apagar o que é de quem entrou: saem primeiro as anônimas
            # entre iguais, sai primeiro quem vem do endereço que mais abriu sessões
            entries = list(SESSIONS.items())
            opened = Counter(state.get("ip") for _, state in entries)
            oldest = min(entries, key=lambda e: ("user" in e[1], "job" in e[1], -opened[e[1].get("ip")]))[0]
            for table in (SESSIONS, LOCKS, TOKEN_LOCKS):
                table.pop(oldest, None)
    return g.sid


def renew_session():
    """Id novo depois do login: um cookie plantado antes não leva à conta."""
    old, fresh = sid(), new_sid()
    SESSIONS[fresh] = SESSIONS.pop(old, {})
    if old in LOCKS:
        LOCKS[fresh] = LOCKS.pop(old)
    TOKEN_LOCKS.pop(old, None)
    g.sid, g.new_cookie = fresh, True
    token_file(old).unlink(missing_ok=True)


def csrf_for(session):
    return hmac.new(SECRET, session.encode(), "sha256").hexdigest()


def token_file(session=None):
    return private("logins", session or sid())
