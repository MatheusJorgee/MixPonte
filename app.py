"""MixPonte: página local que leva um mix do YouTube para uma playlist no Spotify."""
import os
import secrets
import threading

from dotenv import load_dotenv
from flask import Flask, abort, redirect, render_template, request
from werkzeug.exceptions import HTTPException

import spotify
from matching import classify, clean
from youtube import read_mix, video_id

load_dotenv()

REDIRECT_URI = "http://127.0.0.1:8888/callback"
NO_CLIENT_ID = "Falta o SPOTIFY_CLIENT_ID no arquivo .env. Veja o README e reinicie o programa."
CHECK = "Confira no Spotify se a playlist foi criada antes de tentar de novo."
UNEXPECTED = f"Algo não saiu como esperado. {CHECK}"
CREATING = "A playlist está sendo criada. Aguarde um pouco e recarregue a página."
ERRORS = {400: "Pedido inválido ou formulário expirado. Abra http://127.0.0.1:8888 e tente de novo.",
          404: "Página não encontrada.", 405: "Essa página não pode ser aberta desse jeito."}

app = Flask(__name__)
app.config["TRUSTED_HOSTS"] = ["127.0.0.1"]  # barra DNS rebinding

# Um único usuário: o estado (inclusive o token) vive só na memória deste processo.
# STATE["job"] junta id, músicas, resultados e playlist de um mix: um mix novo troca o objeto inteiro.
STATE = {}
CREATE_LOCK = threading.Lock()  # preso enquanto uma playlist está sendo criada
CSRF = secrets.token_urlsafe(32)


def client_id():
    return os.environ.get("SPOTIFY_CLIENT_ID", "").strip()


@app.template_filter("mss")
def mss(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


@app.context_processor
def context():
    return {"csrf": CSRF}


@app.before_request
def check_csrf():
    if request.method == "POST" and not secrets.compare_digest(request.form.get("csrf", "").encode(), CSRF.encode()):
        abort(400)


@app.after_request
def no_framing(response):
    response.headers["X-Frame-Options"] = "DENY"
    return response


def page(**context):
    notice = STATE.pop("notice", None) or (None if client_id() else NO_CLIENT_ID)
    context.setdefault("notice", notice)
    job = STATE.get("job")
    return render_template("index.html", retry=bool(job) and not {"done", "stale"} & job.keys(), **context)


def back(notice, url="/"):
    STATE["notice"] = notice
    return redirect(url)


def authorize_url():
    url, STATE["oauth_state"], STATE["verifier"] = spotify.auth_url(client_id(), REDIRECT_URI)
    return url


@app.errorhandler(Exception)
def friendly(error):
    if isinstance(error, HTTPException):
        if error.code < 400:
            return error
        message = ERRORS.get(error.code, "Não foi possível atender esse pedido.")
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


@app.post("/mix")
def mix():
    if not client_id():
        return page()
    if "job" in STATE:  # pediu outro mix: o anterior não é mais oferecido, mesmo se a leitura falhar
        STATE["job"]["stale"] = True
    try:
        video = video_id(request.form.get("link", ""))
    except ValueError as error:
        return page(notice=str(error))
    if CREATE_LOCK.locked():
        return page(notice=CREATING)
    tracks = read_mix(video)
    if not CREATE_LOCK.acquire(blocking=False):  # a criação pode ter começado durante a leitura
        return page(notice=CREATING)
    try:
        STATE["job"] = {"id": secrets.token_urlsafe(8), "tracks": tracks}
    finally:
        CREATE_LOCK.release()
    return redirect("/review" if "token" in STATE else authorize_url())


@app.get("/callback")
def callback():
    expected = STATE.pop("oauth_state", None)
    verifier = STATE.pop("verifier", None)
    if request.args.get("error"):
        return back("O acesso ao Spotify não foi autorizado.")
    code = request.args.get("code")
    if not (code and expected and secrets.compare_digest(request.args.get("state", "").encode(), expected.encode())):
        return back("Não foi possível confirmar o login. Cole o link e tente de novo.")
    STATE["token"], _ = spotify.get_token(client_id(), REDIRECT_URI, code, verifier)
    return redirect("/review")


def find(token, track):
    cleaned = clean(track)
    title = cleaned.title or track.title
    found = spotify.search(token, " ".join([title, *cleaned.artists[:1]]))
    status, candidates = classify(track, found)
    if status != "certa" and cleaned.artists:
        union = {c.uri: c for c in found + spotify.search(token, title)}
        status, candidates = classify(track, list(union.values()))
    return {"source": track, "status": status, "candidates": candidates}


@app.get("/review")
def review():
    job = STATE.get("job")
    if not job:
        return back("Cole o link de um mix para começar.")
    if "done" in job:
        return render_template("done.html", **job["done"])
    if CREATE_LOCK.locked():
        return page(notice=CREATING)
    if "token" not in STATE:
        return page(notice="Entre no Spotify para continuar.", login_url=authorize_url())
    if "results" not in job:
        # shortcut: busca em série dentro da requisição e recomeça se falhar; fila e progresso se virar site
        results = [find(STATE["token"], track) for track in job["tracks"]]
        if STATE["job"] is not job:  # outro mix foi colado durante a busca
            return redirect("/review")
        job.setdefault("results", results)  # a primeira busca vale: os índices da tela apontam para ela
    groups = {"certa": [], "conferir": [], "nao_encontrada": []}
    for number, result in enumerate(job["results"]):
        groups[result["status"]].append((number, result))
    return render_template("review.html", groups=groups, mix=job["id"], notice=STATE.pop("notice", None))


def chosen(results, form):
    """URIs aprovadas, na ordem do mix, e os títulos que ficaram de fora."""
    certain = set(form.getlist("certa"))
    uris, left_out = [], []
    for number, result in enumerate(results):
        candidates = result["candidates"]
        pick = None
        if result["status"] == "certa" and str(number) in certain:
            pick = candidates[0]
        elif result["status"] == "conferir":
            options = {str(i): candidate for i, candidate in enumerate(candidates)}
            pick = options.get(form.get(f"escolha{number}"))
        if pick:
            uris.append(pick.uri)
        else:
            left_out.append(result["source"])
    return uris, left_out


@app.post("/create")
def create():
    job = STATE.get("job")
    if not job or "results" not in job or request.form.get("mix") != job["id"]:
        return back("Essa revisão não vale mais. Cole o link do mix de novo.")
    failures = job.get("failures", 0)
    with CREATE_LOCK:  # um segundo clique espera aqui e recebe o mesmo desfecho
        if "done" in job:
            return render_template("done.html", **job["done"])
        if job.get("failures", 0) != failures:  # o primeiro clique falhou: não tentar sozinho
            raise job["error"]
        if STATE["job"] is not job:
            return back("Essa revisão não vale mais. Cole o link do mix de novo.")
        if "token" not in STATE:
            return redirect("/review")
        uris, left_out = chosen(job["results"], request.form)
        if not uris:
            return back("Marque pelo menos uma música.", "/review")
        try:
            job["done"] = make_playlist(job, uris, left_out)
        except Exception as error:
            job["error"], job["failures"] = error, failures + 1
            raise
    return render_template("done.html", **job["done"])


def make_playlist(job, uris, left_out):
    name = f"Mix: {job['tracks'][0].title}"[:100]
    error = None
    try:
        url, added = spotify.create_playlist(STATE["token"], name, uris)
    except spotify.PartialError as partial:
        url, added, error = partial.url, partial.added, str(partial)
        if partial.status == 401:
            STATE.pop("token", None)
    except spotify.SpotifyError as failure:
        if failure.status == 401:
            raise
        raise spotify.SpotifyError(f"{failure} {CHECK}", failure.status) from None
    except Exception as failure:
        app.logger.exception("Falha inesperada ao criar")
        raise RuntimeError(UNEXPECTED) from failure
    return {"url": url, "added": added, "total": len(uris), "left_out": left_out, "error": error}


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8888, debug=False)
