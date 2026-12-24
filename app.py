"""MixPonte: página local que leva um mix do YouTube para uma playlist no Spotify."""
import os
import secrets

from dotenv import load_dotenv
from flask import Flask, redirect, render_template, request
from werkzeug.exceptions import HTTPException

import spotify
from matching import classify, clean
from youtube import read_mix, video_id

load_dotenv()

REDIRECT_URI = "http://127.0.0.1:8888/callback"
NO_CLIENT_ID = "Falta o SPOTIFY_CLIENT_ID no arquivo .env. Veja o README e reinicie o programa."
UNEXPECTED = "Algo não saiu como esperado. Confira no Spotify se a playlist foi criada antes de tentar de novo."

app = Flask(__name__)
app.config["TRUSTED_HOSTS"] = ["127.0.0.1"]  # barra DNS rebinding

# Um único usuário: o estado (inclusive o token) vive só na memória deste processo.
STATE = {}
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
        return "Formulário expirado. Volte à página inicial e recarregue.", 400


@app.after_request
def no_framing(response):
    response.headers["X-Frame-Options"] = "DENY"
    return response


def page(**context):
    notice = STATE.pop("notice", None) or (None if client_id() else NO_CLIENT_ID)
    context.setdefault("notice", notice)
    return render_template("index.html", retry="tracks" in STATE, **context)


def back(notice, url="/"):
    STATE["notice"] = notice
    return redirect(url)


def authorize_url():
    url, STATE["oauth_state"], STATE["verifier"] = spotify.auth_url(client_id(), REDIRECT_URI)
    return url


@app.errorhandler(Exception)
def friendly(error):
    if isinstance(error, HTTPException):
        return error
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
    try:
        video = video_id(request.form.get("link", ""))
    except ValueError as error:
        return page(notice=str(error))
    tracks = read_mix(video)
    STATE.pop("results", None)
    STATE["tracks"], STATE["mix"] = tracks, secrets.token_urlsafe(8)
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
    STATE["token"] = spotify.get_token(client_id(), REDIRECT_URI, code, verifier)
    return redirect("/review")


def find(token, track):
    cleaned = clean(track)
    title = cleaned.title or track.title
    status, candidates = classify(track, spotify.search(token, " ".join([title, *cleaned.artists[:1]])))
    if status == "nao_encontrada" and cleaned.artists:
        status, candidates = classify(track, spotify.search(token, title))
    return {"source": track, "status": status, "candidates": candidates}


@app.get("/review")
def review():
    if "tracks" not in STATE:
        return back("Cole o link de um mix para começar.")
    if "token" not in STATE:
        return page(notice="Entre no Spotify para continuar.", login_url=authorize_url())
    if "results" not in STATE:
        # shortcut: busca em série dentro da requisição e recomeça se falhar; fila e progresso se virar site
        STATE["results"] = [find(STATE["token"], track) for track in STATE["tracks"]]
    groups = {"certa": [], "conferir": [], "nao_encontrada": []}
    for number, result in enumerate(STATE["results"]):
        groups[result["status"]].append((number, result))
    return render_template("review.html", groups=groups, mix=STATE["mix"], notice=STATE.pop("notice", None))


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
    if "results" not in STATE or request.form.get("mix") != STATE["mix"]:
        return back("Essa revisão não vale mais. Cole o link do mix de novo.")
    if "token" not in STATE:
        return redirect("/review")
    # retira antes de criar: dois cliques não geram duas playlists
    results = STATE.pop("results", None)
    if results is None:
        return back("A playlist já está sendo criada.")
    uris, left_out = chosen(results, request.form)
    if not uris:
        STATE["results"] = results
        return back("Marque pelo menos uma música.", "/review")
    name = f"Mix: {STATE['tracks'][0].title}"[:100]
    error = None
    try:
        url, added = spotify.create_playlist(STATE["token"], name, uris)
    except spotify.PartialError as partial:
        url, added, error = partial.url, partial.added, str(partial)
        if partial.status == 401:
            STATE.pop("token", None)
    except Exception:
        STATE["results"] = results
        raise
    del STATE["tracks"]
    return render_template("done.html", url=url, added=added, total=len(uris), left_out=left_out, error=error)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8888, debug=False)
