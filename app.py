"""MixPonte: página local que leva um mix, uma playlist do YouTube ou uma lista para o Spotify."""
import base64
import csv
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import requests
from cryptography.fernet import Fernet
from dotenv import load_dotenv
from flask import Flask, Response, abort, g, redirect, render_template, request
from waitress import serve
from werkzeug.datastructures import MultiDict
from werkzeug.local import LocalProxy
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.serving import ThreadedWSGIServer, WSGIRequestHandler

import spotify
from buscas import SearchCache
from idioma import english, t
from matching import Track, classify, clean, read_list, write_list
from youtube import find_song, has_link, personal, playlist_id, read_mix, read_playlist, video_id

load_dotenv()
# vazio = só neste computador. Com endereço https, liga o modo publicado (README, "Publicar")


def setting(name, default=""):
    return os.environ.get(name, "").strip() or default  # "NOME=" em branco no .env vale o padrão


PUBLIC = setting("PUBLIC_URL").rstrip("/")
URL = PUBLIC or "http://127.0.0.1:8888"

APP_DIR = Path(__file__).resolve().parent  # não depende da pasta de onde o programa foi aberto
DATA_DIR = APP_DIR / ".contas"  # logins (um por navegador) e históricos (um por conta do Spotify)
LOG_FILE = APP_DIR / ".resultados.jsonl"
SEARCHES = SearchCache(APP_DIR / ".buscas.json")  # só músicas públicas: nada de token ou conta
TOKEN_SECONDS = 3000  # o acesso do Spotify vale 3600 s; renovar com folga
SEARCH_WORKERS = 4  # buscas simultâneas no Spotify; poucas, para não provocar 429
REDIRECT_URI = URL + "/callback"
NO_CLIENT_ID = "Falta o SPOTIFY_CLIENT_ID no arquivo .env. Veja o README e reinicie o programa."
CHECK = "Confira no Spotify se a playlist foi criada antes de tentar de novo."
UNEXPECTED = f"Algo não saiu como esperado. {CHECK}"
CREATING = "A playlist está sendo criada. Aguarde um pouco e recarregue a página."
ERRORS = {400: "Pedido inválido ou formulário expirado. Abra {url} e tente de novo.",
          404: "Página não encontrada.", 405: "Essa página não pode ser aberta desse jeito.",
          413: "Envio grande demais. Escolha uma imagem menor ou uma lista mais curta.",
          429: "Muitos pedidos seguidos. Espere um minuto e tente de novo."}
EXPIRED = "Essa revisão não vale mais. Cole o link ou a lista de novo."
PICK_ONE = "Marque pelo menos uma música."
MAX_HITS = 5  # resultados mostrados em uma busca à mão
MAX_FORM = 256 * 1024  # envio sem arquivo: sobra para uma lista grande, e não pesa na memória
MAX_PLAYLISTS = 200  # guardadas no histórico de cada conta
# trabalho lento em outros serviços nunca ocupa os 16 pedidos simultâneos do servidor
READS = threading.BoundedSemaphore(8)  # leituras do YouTube e trocas de código no Spotify
SEARCHING = threading.BoundedSemaphore(4)  # buscas de listas inteiras
HISTORY_LOCK = threading.Lock()

app = Flask(__name__)
app.config["TRUSTED_HOSTS"] = ["127.0.0.1"]  # barra DNS rebinding
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

# Cada navegador tem sua sessão (cookie): estado, login, trava e token de formulário próprios.
# STATE é o da sessão do pedido; STATE["job"] junta id, origem, músicas, resultados e playlist.
# shortcut: as sessões vivem na memória de um processo; com mais de um servidor, levar para um banco
COOKIE = "__Host-mixponte" if PUBLIC else "mixponte"  # __Host-: outro endereço não planta nem sobrescreve
MAX_SESSIONS = 1000  # saem primeiro as sem nada em andamento; quem tinha login salvo continua logado
SESSIONS = defaultdict(dict)
LOCKS = defaultdict(threading.Lock)  # preso enquanto uma playlist está sendo criada ou alterada
SECRET = secrets.token_bytes(32)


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


STATE = LocalProxy(lambda: SESSIONS.setdefault(sid(), {"ip": request.remote_addr}))
CREATE_LOCK = LocalProxy(lambda: LOCKS[sid()])
TOKEN_LOCKS = defaultdict(threading.Lock)
TOKEN_LOCK = LocalProxy(lambda: TOKEN_LOCKS[sid()])  # duas renovações juntas poderiam invalidar o login salvo


# Só roda script marcado com o número do pedido; imagens só das capas do Spotify e do YouTube.
# form-action inclui o Spotify porque colar um link pode redirecionar para o login.
POLICY = ("default-src 'self'; script-src 'nonce-{}'; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data: blob: https://*.scdn.co https://i.ytimg.com; object-src 'none'; "
          "base-uri 'none'; form-action 'self' https://accounts.spotify.com; frame-ancestors 'none'")
HEADERS = {"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",
           "Cross-Origin-Resource-Policy": "same-origin", "Permissions-Policy": "camera=(), microphone=(), geolocation=()"}

if PUBLIC:  # melhor não subir do que subir sem proteção
    address = urlsplit(PUBLIC)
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


@app.template_global()  # global: os moldes importados não recebem o contexto da página
def nonce():
    if "nonce" not in g:
        g.nonce = secrets.token_urlsafe(16)
    return g.nonce


def csrf_for(session):
    return hmac.new(SECRET, session.encode(), "sha256").hexdigest()


def private(folder, key):
    return DATA_DIR / folder / (hashlib.sha256(key.encode()).hexdigest() + ".json")


def token_file(session=None):
    return private("logins", session or sid())


def history_file(user):
    return private("historicos", user)


def current_user():
    """A conta do Spotify desta sessão, ou None."""
    return STATE.get("user") or spotify.load_user(token_file())


def account_name():
    """O nome da conta conectada, para a pessoa ver em qual conta a playlist vai entrar."""
    return STATE.get("name") or spotify.load_name(token_file())


def client_id():
    return os.environ.get("SPOTIFY_CLIENT_ID", "").strip()


app.add_template_global(t)
app.add_template_global(english)


@app.template_filter("mss")
def mss(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


@app.context_processor
def context():
    return {"csrf": csrf_for(sid()), "account": account_name(), "public": bool(PUBLIC)}


@app.before_request
def limit_body():
    if request.mimetype != "multipart/form-data":  # arquivo vai para o disco; o resto fica na memória
        request.max_content_length = MAX_FORM


@app.before_request
def check_csrf():
    if request.method == "POST" and not secrets.compare_digest(request.form.get("csrf", "").encode(), csrf_for(sid()).encode()):
        if PUBLIC:  # publicado, envio recusado também conta; no computador, um site qualquer travaria o dono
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


@app.before_request
def throttle():
    if request.method != "POST" and request.path != "/callback":  # a volta do login chama o Spotify
        return
    who = request.remote_addr or ""
    if ":" in who:  # IPv6: quem tem um endereço costuma ter o bloco /64 inteiro
        who = str(ipaddress.ip_network(f"{who}/64", strict=False))
    now = time.monotonic()
    with POSTS_LOCK:
        if len(POSTS) > MAX_SESSIONS:  # muitos endereços: descartar os já vencidos
            for address in [a for a, times in POSTS.items() if now - times[-1] > 60]:
                del POSTS[address]
        times = POSTS[who]
        while times and now - times[0] > 60:
            times.popleft()
        if len(times) >= MAX_POSTS:
            app.logger.warning("Muitos pedidos de %s", request.remote_addr)
            abort(429)
        times.append(now)


@app.after_request
def protect(response):
    response.headers.update(HEADERS)
    response.headers["Content-Security-Policy"] = POLICY.format(nonce())
    if g.get("new_cookie"):  # sem Secure só no computador, que é http em 127.0.0.1
        response.set_cookie(COOKIE, g.sid, max_age=365 * 24 * 3600, httponly=True, samesite="Lax", secure=bool(PUBLIC))
    return response


def page(**context):
    notice = STATE.pop("notice", None) or (None if client_id() else NO_CLIENT_ID)
    context.setdefault("notice", notice)
    context.setdefault("typed", STATE.pop("typed", ""))
    job = STATE.get("job")
    return render_template("index.html", retry=bool(job) and not {"done", "stale"} & job.keys(),
                           logged=logged(), **context)


def back(notice, url="/"):
    STATE["notice"] = notice
    return redirect(url)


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
            app.logger.warning("O Spotify não disse qual é a conta", exc_info=True)
    STATE.update(token=access, expires=time.time() + TOKEN_SECONDS, user=user, name=name)
    STATE.pop("switch", None)
    try:
        spotify.save_refresh(refresh_token, token_file(), user, name)
    except OSError:
        app.logger.warning("Não foi possível gravar o arquivo de login")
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


def ask_login():
    return page(notice="Entre no Spotify para continuar.", login_url=authorize_url())


@app.errorhandler(Exception)
def friendly(error):
    if isinstance(error, HTTPException):
        if error.code < 400:
            return error
        message = t(ERRORS.get(error.code, "Não foi possível atender esse pedido."), url=URL)
        return render_template("error.html", notice=message), error.code
    if isinstance(error, spotify.SpotifyError) and error.status == 401:
        STATE.pop("token", None)
        # link em vez de redirect: um 401 persistente viraria um laço de login
        return page(notice="O login no Spotify expirou. Entre de novo.", login_url=authorize_url())
    if isinstance(error, (spotify.SpotifyError, RuntimeError)):
        return page(notice=str(error))
    app.logger.exception("Falha inesperada")
    return page(notice=UNEXPECTED)


@app.get("/")
def index():
    return page()


def created(job):
    return "done" in job or "failed" in job  # já criou, ou pode ter criado


def request_source(text):
    """(tipo, referência, leitor) do que foi colado; o leitor devolve (nome, faixas, id do vídeo, aviso)."""
    if not text:
        raise ValueError("Cole um link, uma lista ou escreva o nome de uma música.")
    if has_link(text):
        if len(text.split()) > 1:
            raise ValueError("Cole só o link, sem outro texto junto.")
        if playlist := playlist_id(text):
            return "playlist", playlist, lambda: read_playlist(playlist)
        video = video_id(text)

        def mix_reader():
            tracks = read_mix(video)
            return f"Mix: {tracks[0].title}", tracks, video, ""

        return "mix", video, mix_reader
    if len(text.splitlines()) > 1:
        found = read_list(text)
        key = hashlib.sha256(repr(found[1]).encode()).hexdigest()
        return "lista", key, lambda: found
    name = text[:200]

    def name_reader():
        video, title, artists = find_song(name)
        song = " – ".join([title, *([", ".join(artists)] if artists else [])])
        return f"Mix: {title}", read_mix(video), video, t("Mix a partir de «{song}»", song=song)

    return "nome", name.casefold(), name_reader


def reuse(job):
    job.pop("stale", None)
    return redirect("/review")


def store(job, before):
    """Guarda o que foi lido, se nada tiver mudado enquanto a leitura corria."""
    if not CREATE_LOCK.acquire(blocking=False):  # a criação pode ter começado durante a leitura
        return page(notice=CREATING)
    try:
        current = STATE.get("job")  # outra aba pode ter gravado ou criado esta origem durante a leitura
        if current and current["source"] == job["source"] and (current is not before or keeps(current)):
            return reuse(current)
        STATE["job"] = {"id": secrets.token_urlsafe(8), **job}
    finally:
        CREATE_LOCK.release()
    return redirect("/review" if current_token() else authorize_url())


@app.post("/mix")
def mix():
    if not client_id():
        return page()
    if "job" in STATE:  # pediu outro mix: o anterior não é mais oferecido, mesmo se a leitura falhar
        STATE["job"]["stale"] = True
    text = request.form.get("text", "").strip()
    STATE["typed"] = text  # se algo falhar, o campo volta preenchido
    try:
        kind, ref, read = request_source(text)
    except ValueError as error:
        return page(notice=str(error))
    before = STATE.get("job")
    source = (kind, ref)
    if before and before["source"] == source and keeps(before):
        STATE.pop("typed", None)
        return reuse(before)
    if CREATE_LOCK.locked():
        return page(notice=CREATING)
    with slot(READS):
        title, tracks, video, note = read()
    STATE.pop("typed", None)
    job = {"source": source, "title": title[:100], "tracks": tracks, "video": video, "note": note,
           "said": text[:600], "personal": kind == "mix" and personal(text)}
    return store(job, before)


@app.get("/callback")
def callback():
    expected = STATE.get("oauth_state")
    wrong = "Não foi possível confirmar o login. Cole o link ou a lista e tente de novo."
    if not (expected and secrets.compare_digest(request.args.get("state", "").encode(), expected.encode())):
        return back(wrong)
    STATE.pop("oauth_state", None)
    verifier = STATE.pop("verifier", None)
    if request.args.get("error"):
        return back("O acesso ao Spotify não foi autorizado.")
    code = request.args.get("code")
    if not code:
        return back(wrong)
    with slot(READS):
        tokens = spotify.get_token(client_id(), REDIRECT_URI, code, verifier)
    STATE.pop("user", None)  # pode ter entrado outra conta
    renew_session()
    keep_login(*tokens)
    return redirect("/review")


def search(token, query):
    """Busca no Spotify, ou o que já se sabe dela."""
    hits = SEARCHES.get(query)
    if hits is None:
        hits = spotify.search(token, query)
        SEARCHES.put(query, hits)
    return hits


def save_searches():
    try:
        SEARCHES.save()
    except OSError:
        app.logger.warning("Não foi possível guardar as buscas")


def find(token, track, invertible=False):
    """invertible: linha de texto, que pode ter vindo como "Música - Artista"."""
    result = match(token, track)
    if invertible and track.artists and result["status"] != "certa":
        other = match(token, Track(track.artists[0], [track.title], 0))
        rank = ["nao_encontrada", "conferir", "certa"].index
        if rank(other["status"]) > rank(result["status"]):
            return other
    return result


def find_all(token, job):
    """Busca as músicas em paralelo, na ordem da origem; o primeiro erro para as que ainda não começaram."""
    tracks, failed = job["tracks"], threading.Event()
    covers = job["covers"] = [""] * len(tracks)  # a tela de espera mostra cada capa assim que a busca dela volta

    def work(position, track):
        if failed.is_set():  # a fila é em ordem: quem lê os resultados chega ao erro antes desta
            return None
        try:
            result = find(token, track, job["source"][0] == "lista")
            if result["status"] != "nao_encontrada" and result["candidates"]:
                covers[position] = result["candidates"][0].image
            return result
        except Exception:
            failed.set()
            raise

    def report(number):
        job["progress"] = {"current": number, "total": len(tracks), "title": tracks[number - 1].title}

    report(1)
    try:
        with ThreadPoolExecutor(SEARCH_WORKERS) as pool:
            results = []
            for number, future in enumerate([pool.submit(copy_context().run, work, position, track)  # leva o idioma do pedido
                                             for position, track in enumerate(tracks)], 1):
                report(number)
                results.append(future.result())
            return results
    finally:
        job.pop("progress", None)
        job.pop("covers", None)
        save_searches()  # também depois de um erro: a nova tentativa não repete o que já achou


def match(token, track):
    cleaned = clean(track)
    title = cleaned.title or track.title
    found = search(token, " ".join([title, *cleaned.artists[:1]]))
    status, candidates = classify(track, found)
    if status != "certa" and cleaned.artists:
        union = {c.uri: c for c in found + search(token, title)}
        status, candidates = classify(track, list(union.values()))
    parts = title.split(" - ")
    if status != "certa" and len(parts) > 1:  # título com o artista e canal que não é o artista (selo)
        union = {c.uri: c for c in candidates + search(token, " ".join(reversed(parts)))}
        status, candidates = classify(track, list(union.values()))
    return {"source": track, "status": status, "candidates": candidates}


def log_results(results):
    def data(track):
        return {"titulo": track.title, "artistas": track.artists, "duracao": track.seconds}

    if PUBLIC:  # o registro serve para afinar a busca no computador; publicado, juntaria o que cada um ouve
        return
    now = datetime.now().isoformat(timespec="seconds")
    lines = [json.dumps({"data": now, "origem": data(r["source"]), "status": r["status"],
                         "candidatos": [data(c) for c in r["candidates"]]}, ensure_ascii=False) + "\n"
             for r in results]
    try:
        with open(LOG_FILE, "a", encoding="utf-8", opener=only_owner) as file:
            file.writelines(lines)
    except OSError:
        app.logger.warning("Não foi possível gravar o registro de resultados")


COVER_HOSTS = ("https://i.scdn.co/", "https://i.ytimg.com/", "https://mosaic.scdn.co/")


def cover_images(job):
    """Capas para a estante: a do vídeo, ou até quatro dos álbuns que entraram."""
    if job["video"]:
        return [thumbnail(job["video"])]
    added = job["done"]["added"]
    images = [c.image for r in job["results"] for c in r["candidates"] if c.uri in added and c.image]
    return list(dict.fromkeys(images))[:4]


def remember(done, user=None):
    """Uma linha a cada criação ou mudança; na leitura vale a última de cada playlist."""
    entry = {"data": datetime.now().isoformat(timespec="seconds"), "nome": done["name"], "link": done["url"],
             "quantidade": len(done["added"])}
    if done.get("capas"):
        entry["capas"] = done["capas"]
    # o app não lê a playlist no Spotify (escopo): o que entrou fica anotado aqui
    if done.get("origem"):
        entry.update(origem=done["origem"], faixas=sorted(done["added"]))
    user = user or current_user()
    if not user:
        return
    try:
        with HISTORY_LOCK:
            write_history(history_file(user), entry)
    except OSError:
        app.logger.warning("Não foi possível gravar o histórico")


def private_dirs(folder):
    for directory in (DATA_DIR, folder):  # um de cada vez: mkdir só aplica o modo na última pasta
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)


def only_owner(path, flags):
    return os.open(path, flags, 0o600)


def write_history(path, entry):
    """Uma linha por playlist, com a data da criação; só as mais novas ficam."""
    try:
        lines = path.read_text(encoding="utf-8", errors="surrogateescape").split("\n")
    except FileNotFoundError:
        lines = []
    entries, unreadable = {}, []
    for line in [*lines, json.dumps(entry)]:
        try:
            item = json.loads(line)
            old = entries.get(item["link"])
            entries[item["link"]] = {**item, "data": old["data"]} if old else item
        except (ValueError, KeyError, TypeError, RecursionError):
            if line:
                unreadable.append(line)  # o que não se entende não é apagado
    private_dirs(path.parent)
    temporary = path.with_suffix(".tmp")
    with open(temporary, "w", encoding="utf-8", errors="surrogateescape", newline="", opener=only_owner) as file:
        file.write("\n".join(unreadable + [json.dumps(item) for item in list(entries.values())[-MAX_PLAYLISTS:]]))
    os.replace(temporary, path)


def read_history(user=None):
    """Da mais nova para a mais antiga; o que não der para ler é pulado."""
    user = user or current_user()
    if not user:
        return []
    try:
        lines = history_file(user).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    entries = {}
    for line in lines:
        try:
            entry = json.loads(line)
            name, link, count = entry["nome"], entry["link"], entry["quantidade"]
            date = datetime.fromisoformat(entry["data"]).strftime("%b %d, %Y" if english() else "%d/%m/%Y")
            valid = isinstance(name, str) and link.startswith("https://open.spotify.com/") and type(count) is int
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
        if valid:
            date = entries[link]["data"] if link in entries else date  # a data é a da criação
            entries[link] = {"data": date, "nome": name, "link": link, "quantidade": count}
            tracks, origin = entry.get("faixas"), entry.get("origem")
            if isinstance(tracks, list) and isinstance(origin, list):
                entries[link].update(origem=origin,
                                     faixas=[uri for uri in tracks if isinstance(uri, str)])
            covers = entry.get("capas")
            if isinstance(covers, list):
                entries[link]["capas"] = [c for c in covers if isinstance(c, str) and c.startswith(COVER_HOSTS)][:4]
    return list(entries.values())[::-1]


def playlist_of(source):
    """A playlist mais nova criada a partir desta origem, das que o app sabe o que têm dentro."""
    return next((e for e in read_history() if e.get("origem") == list(source)), None)


def keeps(job):
    """Colar de novo a mesma origem volta ao desfecho; se dá para atualizar a playlist, lê outra vez."""
    return created(job) and not ("done" in job and playlist_of(job["source"]))


def grouped(results):
    groups = {"certa": [], "conferir": [], "nao_encontrada": []}
    for number, result in enumerate(results):
        groups[result["status"]].append((number, result))
    return groups


def cover_src(job, jpeg):
    """A foto escolhida (se for mesmo um JPEG) ou a capa do vídeo."""
    if jpeg and jpeg.startswith(b"\xff\xd8\xff"):
        return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    return thumbnail(job["video"]) if job["video"] else None


def thumbnail(video):
    return f"https://i.ytimg.com/vi/{video}/hqdefault.jpg"


def labels(job):
    """Como a tela chama a origem de cada música."""
    return {"origin": {"mix": "No mix", "nome": "No mix", "playlist": "Na playlist", "lista": "Na lista"}[job["source"][0]],
            "note": job["note"], "said": job["said"]}


def show_done(job, fresh=False):
    done = job["done"]
    groups = grouped(job["results"])
    entered = {}  # o que está na playlist, na ordem do mix
    for number, result in enumerate(job["results"]):
        # em "conferir" vale a escolha desta música: a candidata pode ter entrado por outra linha
        uris = done["added"] if result["status"] == "certa" else result.get("entered", set())
        inside = [c for c in result["candidates"][:1 if result["status"] == "certa" else None] if c.uri in uris]
        if inside:  # só fica nos grupos o que ainda não entrou
            groups[result["status"]].remove((number, result))
        for c in inside:
            entered.setdefault(c.uri, c)
    form = job.get("add_form")  # depois de uma busca à mão, as escolhas voltam como estavam
    return render_template("done.html", done=done, groups=groups, mix=job["id"], logged=logged(),
                           picked=form.getlist("certa") if form else [], choices=form or {},
                           entered=list(entered.values()), fresh=fresh, total=len(job["tracks"]),
                           cover=cover_src(job, done.get("cover")),
                           personal=job["personal"], notice=STATE.pop("notice", None), **labels(job))


def waiting(job, busy=False):
    """A tela de espera; busy: a busca já roda em outro pedido, então só olhar de novo daqui a pouco."""
    html = render_template("wait.html", total=len(job["tracks"]), busy=busy, logged=logged(), **labels(job))
    return html, {"Refresh": "3"} if busy else {}


def search_once(job, token):
    """Faz a busca uma vez só; devolve a resposta a mostrar quando não dá para seguir para a prévia."""
    if request.headers.get("Sec-Fetch-Dest") == "document" and "buscar" not in request.args:
        # o navegador mostra a conversa na hora; é ela que pede a busca e acompanha o progresso
        return waiting(job)
    # shortcut: busca dentro da requisição e recomeça se falhar; fila e progresso se virar site
    # recarregar várias vezes não multiplica as buscas nem deixa pedidos parados esperando
    lock = job.setdefault("searching", threading.Lock())
    if not lock.acquire(blocking=False):
        return waiting(job, busy=True)
    try:
        if "results" not in job:
            if not SEARCHING.acquire(blocking=False):
                return waiting(job, busy=True)
            try:
                results = find_all(token, job)
            finally:
                SEARCHING.release()
            if STATE.get("job") is not job:  # outro mix foi colado durante a busca
                return redirect("/review")
            job["results"] = results
            log_results(results)
    finally:
        lock.release()
    return None


@app.get("/review")
def review():
    job = STATE.get("job")
    if not job:
        return back("Cole um link ou uma lista para começar.")
    if "done" in job:
        return show_done(job)
    if CREATE_LOCK.locked():
        return page(notice=CREATING)
    token = current_token()
    if not token:
        return ask_login()
    fresh = "results" not in job
    if fresh and (stop := search_once(job, token)):
        return stop
    # GET nunca cria: daqui sai só a prévia; quem cria é o POST /create
    groups = grouped(job["results"])
    form = job.get("form")  # depois de uma falha, as escolhas voltam como estavam
    picked = set(form.getlist("certa")) if form else {str(number) for number, _ in groups["certa"]}
    notice = STATE.pop("notice", None) or (CHECK if "failed" in job else None)
    target = playlist_of(job["source"])
    have = set(target["faixas"]) if target else set()
    fresh_songs = sum(r["candidates"][0].uri not in have for _, r in groups["certa"])
    return render_template("review.html", target=target, have=have, news=fresh_songs,
                           groups=groups, mix=job["id"], logged=logged(),
                           picked=picked, choices=form or {}, total=len(job["tracks"]),
                           fresh=fresh, name=job.get("name") or (target["nome"] if target else job["title"]), default_name=job["title"],
                           cover=cover_src(job, job.get("cover")), personal=job["personal"], notice=notice,
                           **labels(job))


@app.get("/progress")
def progress():
    """Só leitura: em que música a busca de GET /review está; {} quando não há busca.

    Com ?desde=N vêm também os títulos da N-ésima em diante, até a atual, e as capas desde seis antes,
    porque a capa só chega depois que a busca daquela música volta."""
    job = STATE.get("job", {})
    found = {} if "stale" in job else job.get("progress", {})
    since = request.args.get("desde", type=int)
    if found and since is not None:
        covers = job.get("covers", [])[max(0, since - 6):found["current"]]
        found = {**found, "titles": [track.title for track in job["tracks"][max(0, since):found["current"]]],
                 "covers": [url if url.startswith(COVER_HOSTS) else "" for url in covers]}
    return found, {"Cache-Control": "no-store"}


def chosen(results, form):
    """{número da música: URI aprovada}, na ordem do mix."""
    certain = set(form.getlist("certa"))
    uris = {}
    for number, result in enumerate(results):
        candidates = result["candidates"]
        if result["status"] == "certa" and str(number) in certain:
            uris[number] = candidates[0].uri
        elif result["status"] == "conferir":
            options = {str(i): candidate for i, candidate in enumerate(candidates)}
            if pick := options.get(form.get(f"escolha{number}")):
                uris[number] = pick.uri
    return uris


def mark_entered(job, picks):
    """Anota em cada música o que ela pôs na playlist."""
    for number, uri in picks.items():
        if uri in job["done"]["added"]:
            job["results"][number].setdefault("entered", set()).add(uri)


def current_job():
    """O mix a que o formulário ou link se refere, ou None se não vale mais."""
    job = STATE.get("job")
    return job if job and "results" in job and request.values.get("mix") == job["id"] else None


def kept(form, results):
    """Do que veio no envio, só o que as telas leem de volta: o resto não fica na memória."""
    names = ["certa", *(f"{field}{n}" for n in range(len(results)) for field in ("escolha", "busca"))]
    return MultiDict((name, value[:200]) for name in names for value in form.getlist(name)[:len(results)])


def keep_preview(job):
    """Guarda o que foi preenchido na prévia; devolve (nome, capa)."""
    name = " ".join(request.form.get("name", "").split())[:100]
    upload = request.files.get("cover")
    # um byte além do limite basta para o Spotify recusar; o resto não fica na memória
    jpeg = (upload.read(spotify.MAX_COVER + 1) if upload else b"") or job.get("cover")
    if "done" not in job:
        job.update(form=kept(request.form, job["results"]), name=name, cover=jpeg)
    return name, jpeg


@app.get("/historico")
def history():
    return render_template("history.html", entries=read_history(), logged=logged())


def cell(text):
    """Texto de uma célula; com apóstrofo quando o Excel leria uma fórmula."""
    text = " ".join(text.split())
    return re.sub(r"""(^|[,;])([\s"']*)(?=[=+\-@＝＋－＠])""", r"\1\2'", text)  # também depois de vírgula, que separa colunas em algumas planilhas


def write_csv(tracks):
    """BOM para o Excel mostrar os acentos; em português separa com ponto e vírgula, em inglês com vírgula."""
    out = io.StringIO()
    rows = csv.writer(out, delimiter="," if english() else ";")
    rows.writerow([t("Artista"), t("Música"), t("Duração")])
    rows.writerows([cell(", ".join(track.artists)), cell(track.title), mss(track.seconds) if track.seconds else ""] for track in tracks)
    return "\ufeff" + out.getvalue()


@app.get("/lista.<any(txt, csv):kind>")
def download(kind):
    """A lista de origem inteira, na ordem lida."""
    job = current_job()
    if not job:
        return back(EXPIRED)
    text = write_list(job["tracks"]) if kind == "txt" else write_csv(job["tracks"])
    return Response(text, content_type=f"text/{'plain' if kind == 'txt' else 'csv'}; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="lista.{kind}"', "Cache-Control": "no-store"})


@app.post("/create")
def create():
    job = current_job()
    if not job:
        return back(EXPIRED)
    name, jpeg = keep_preview(job)
    picks = chosen(job["results"], request.form)
    if "done" not in job and not picks:
        return back(PICK_ONE, "/review")
    target = None
    if "done" not in job and (link := request.form.get("destino")):
        target = playlist_of(job["source"])
        if not target or target["link"] != link:
            return back("Essa playlist não está mais disponível para atualizar.", "/review")
        if set(picks.values()) <= set(target["faixas"]):
            return back("Nada de novo para adicionar.", "/review")
        name = name or target["nome"]
    return create_once(job, picks, name or job["title"], jpeg, target)


@app.post("/search")
def search_by_hand():
    """Outro nome para uma duvidosa ou não encontrada; só acrescenta opções, quem escolhe é o usuário."""
    job = current_job()
    if not job:
        return back(EXPIRED)
    number = request.form.get("buscar", "")
    result = {str(n): r for n, r in enumerate(job["results"]) if r["status"] != "certa"}.get(number)
    if not result:
        abort(400)
    if "done" in job:
        job["add_form"] = kept(request.form, job["results"])
    else:
        keep_preview(job)
    text = request.form.get(f"busca{number}", "").strip()[:200]
    here = f"/review#m{number}"
    if not text:
        result["message"] = "Escreva o nome da música para buscar."
        return redirect(here)
    token = current_token()
    if not token:
        return ask_login()
    try:
        hits = search(token, text)[:MAX_HITS]
        save_searches()
    except spotify.SpotifyError as error:
        if error.status == 401:
            raise
        return back(str(error), "/review")
    result["message"] = "" if hits else t("Nada encontrado para «{text}».", text=text)
    if hits:
        # os candidatos só crescem: uma aba antiga ainda manda índices que apontam para eles
        candidates = result["candidates"]
        first = result.setdefault("first", {c.uri for c in candidates})
        known = {c.uri for c in candidates}
        candidates.extend(hit for hit in hits if hit.uri not in known)
        result["shown"] = first | {hit.uri for hit in hits}
        result["status"] = "conferir"
    return redirect(here)


def create_once(job, picks, name, jpeg, target=None):
    failures = job.get("failures", 0)
    with CREATE_LOCK:  # um segundo clique espera aqui e recebe o mesmo desfecho
        if "done" in job:
            return show_done(job)
        if job.get("failures", 0) != failures:  # o primeiro clique falhou: não tentar sozinho
            raise job["error"]
        if STATE.get("job") is not job:
            return back(EXPIRED)
        token = current_token()
        if not token:
            return redirect("/review")
        try:
            uris = list(picks.values())
            job["done"] = update_playlist(token, uris, name, target) if target else make_playlist(token, uris, name)
            job["done"]["origem"] = list(job["source"])
            mark_entered(job, picks)
            job["done"]["capas"] = cover_images(job)
            remember(job["done"])
        except Exception as error:
            if getattr(error, "status", None) != 401:  # 401 não criou nada; o resto pode ter criado
                job.update(error=error, failures=failures + 1, failed=True)
            raise
        if jpeg or not target:  # atualizar não troca a capa que a playlist já tem
            put_cover(job, jpeg)
    return show_done(job, fresh=True)


def make_playlist(token, uris, name):
    uris = list(dict.fromkeys(uris))
    error = None
    try:
        url, added = spotify.create_playlist(token, name, uris)
    except spotify.PartialError as partial:
        url, added, error = partial.url, partial.added, str(partial)
        if partial.status == 401:
            STATE.pop("token", None)
    except spotify.SpotifyError as failure:
        if failure.status == 401:
            raise
        raise spotify.SpotifyError(f"{t(str(failure))} {t(CHECK)}", failure.status) from None
    except Exception as failure:
        app.logger.exception("Falha inesperada ao criar")
        raise RuntimeError(UNEXPECTED) from failure
    return {"url": url, "id": urlsplit(url).path.rsplit("/", 1)[-1], "name": name,
            "chosen": set(uris), "added": set(uris[:added]), "error": error}


def update_playlist(token, uris, name, target):
    """Acrescenta só o que a playlist ainda não tem."""
    have = set(target["faixas"])
    new = [uri for uri in dict.fromkeys(uris) if uri not in have]
    playlist_id = urlsplit(target["link"]).path.rsplit("/", 1)[-1]
    error = None
    try:
        added = spotify.add_items(token, playlist_id, new)
    except spotify.PartialError as partial:
        if partial.status == 401 and not partial.added:
            raise
        added, error = partial.added, str(partial)
    if name != target["nome"]:
        try:
            spotify.rename_playlist(token, playlist_id, name)
        except spotify.SpotifyError:
            STATE["notice"] = "Não foi possível mudar o nome da playlist."
            name = target["nome"]
    return {"url": target["link"], "id": playlist_id, "name": name, "new": added,
            "chosen": have | set(new), "added": have | set(new[:added]), "error": error}


def put_cover(job, jpeg):
    """A foto escolhida ou a capa do vídeo; qualquer falha vira só um aviso, a playlist já existe."""
    if not (jpeg or job["video"]):
        return
    try:
        image = jpeg
        if not image:
            response = requests.get(thumbnail(job["video"]),
                                    timeout=10, allow_redirects=False)
            if response.status_code != 200:
                raise ValueError(f"imagem respondeu {response.status_code}")
            image = response.content
        spotify.set_cover(STATE["token"], job["done"]["id"], image)
        if jpeg:
            job["done"]["cover"] = jpeg
    except Exception:
        app.logger.warning("Falha ao colocar a capa", exc_info=True)
        STATE["notice"] = "Não foi possível colocar a capa. Toque na capa para enviar outra foto."


@app.post("/add")
def add():
    job = current_job()
    if not job or "done" not in job:
        return back(EXPIRED)
    failures = job.get("add_failures", 0)
    with CREATE_LOCK:
        done = job["done"]
        if job.get("add_failures", 0) != failures:  # o primeiro clique falhou: não repetir sozinho
            return redirect("/review")
        picked = chosen(job["results"], request.form)
        if not picked:
            return back(PICK_ONE, "/review")
        uris = [uri for uri in dict.fromkeys(picked.values()) if uri not in done["added"]]
        if not uris:  # reenvio, ou a música já entrou por outra linha
            mark_entered(job, picked)
            return redirect("/review")
        token = current_token()
        if not token:
            return ask_login()
        done["chosen"].update(uris)
        job.pop("add_form", None)
        try:
            spotify.add_items(token, done["id"], uris)
            done["added"].update(uris)
            if "new" in done:
                done["new"] += len(uris)
            done["error"] = None
        except spotify.PartialError as partial:
            done["added"].update(uris[:partial.added])
            if "new" in done:
                done["new"] += partial.added
            done["error"] = str(partial)
            job["add_failures"] = failures + 1
            if partial.status == 401:
                STATE.pop("token", None)
        mark_entered(job, picked)
        remember(done)
    return redirect("/review")


def edit_playlist(change, success):
    """Nome e capa: mesma conferência de mix, login e erro."""
    job = current_job()
    if not job or "done" not in job:
        return back(EXPIRED)
    token = current_token()
    if not token:
        return ask_login()
    try:
        change(token, job["done"])
    except spotify.SpotifyError as error:
        if error.status == 401:
            raise
        return back(str(error), "/review")
    return back(success, "/review")


@app.post("/rename")
def rename():
    name = " ".join(request.form.get("name", "").split())[:100]
    if not name:
        return back("Escreva um nome para a playlist.", "/review")

    def change(token, done):
        spotify.rename_playlist(token, done["id"], name)
        done["name"] = name
        remember(done)

    return edit_playlist(change, "Nome atualizado.")


@app.post("/cover")
def cover():
    def change(token, done):
        upload = request.files.get("cover")
        jpeg = upload.read() if upload else b""
        spotify.set_cover(token, done["id"], jpeg)
        done["cover"] = jpeg  # a tela mostra a foto enviada

    return edit_playlist(change, "Capa enviada.")


@app.post("/logout")
def logout():
    if CREATE_LOCK.locked():
        return page(notice=CREATING)
    try:
        with TOKEN_LOCK:  # uma renovação em andamento regravaria o arquivo depois de apagado
            spotify.forget_refresh(token_file())
            STATE.clear()
            STATE["switch"] = True
    except OSError:
        return page(notice="Não foi possível apagar o login salvo (pasta .contas/logins). Apague o arquivo à mão.")
    return back("Você saiu do Spotify neste computador.")


class Handler(WSGIRequestHandler):
    def version_string(self):
        return "MixPonte"  # sem dizer as versões do Python e do servidor

    def log_request(self, *args):
        self.path = self.path.split("?")[0]  # a volta do login traz o code na URL
        super().log_request(*args)


class Server(ThreadedWSGIServer):
    """Porta só desta instância: no Windows outro programa poderia escutar junto e receber o cookie."""
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def exclusive_socket(host, port):
    """No Windows o waitress deixaria outro programa escutar na mesma porta."""
    server = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    server.bind((host, port))
    return server


def main():
    if PUBLIC:  # o https fica com o proxy do serviço; BIND=0.0.0.0 só se ele vier de fora da máquina
        host, port = setting("BIND", "127.0.0.1"), int(setting("PORT", "8888"))
        where = {"sockets": [exclusive_socket(host, port)]} if os.name == "nt" else {"host": host, "port": port}
        serve(app, **where, threads=16, ident="MixPonte", max_request_body_size=9 * 1024 * 1024,
              clear_untrusted_proxy_headers=False)
        return
    try:
        server = Server("127.0.0.1", 8888, app, handler=Handler)
    except SystemExit:  # o Werkzeug sai assim quando a porta está ocupada
        print(f"A porta 8888 já está em uso. Se o MixPonte já está aberto, abra {URL} no navegador; "
              "se não, feche o programa que está usando a porta.")
        sys.exit(1)
    print(f"MixPonte em {URL} (Ctrl+C para fechar)")
    if "--abrir" in sys.argv:
        webbrowser.open(URL)
    server.serve_forever()


if __name__ == "__main__":
    main()
