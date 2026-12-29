"""As rotas."""
import secrets
import threading

from werkzeug.datastructures import MultiDict
from werkzeug.exceptions import HTTPException
from flask import Flask, Response, abort, redirect, render_template, request

from . import config, lookup, security, spotify
from .account import account_name, authorize_url, current_token, keep_login, logged
from .config import REDIRECT_URI, URL, client_id
from .downloads import mss, write_csv
from .history import COVER_HOSTS, playlist_of, read_history, remember
from .i18n import LANGUAGE_COOKIE, english, t
from .lookup import log_results, save_searches, search
from .matching import write_list
from .playlists import CHECK, UNEXPECTED, chosen, cover_images, make_playlist, mark_entered, put_cover, update_playlist
from .security import slot
from .sessions import CREATE_LOCK, STATE, TOKEN_LOCK, csrf_for, renew_session, sid, token_file
from .sources import request_source
from .views import ask_login, back, cover_src, grouped, labels, page, show_done, waiting
from .youtube import personal

CREATING = "A playlist está sendo criada. Aguarde um pouco e recarregue a página."
ERRORS = {400: "Pedido inválido ou formulário expirado. Abra {url} e tente de novo.",
          404: "Página não encontrada.", 405: "Essa página não pode ser aberta desse jeito.",
          413: "Envio grande demais. Escolha uma imagem menor ou uma lista mais curta.",
          429: "Muitos pedidos seguidos. Espere um minuto e tente de novo."}
EXPIRED = "Essa revisão não vale mais. Cole o link ou a lista de novo."
PICK_ONE = "Marque pelo menos uma música."
PAGES = ("/", "/historico", "/review")  # telas para onde o botão de idioma volta
MAX_HITS = 5  # resultados mostrados em uma busca à mão
# trabalho lento em outros serviços nunca ocupa os 16 pedidos simultâneos do servidor
READS = threading.BoundedSemaphore(8)  # leituras do YouTube e trocas de código no Spotify
SEARCHING = threading.BoundedSemaphore(4)  # buscas de listas inteiras
app = Flask("mixponte")
app.config["TRUSTED_HOSTS"] = ["127.0.0.1"]  # barra DNS rebinding
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
security.install(app)
app.add_template_global(t)
app.add_template_global(english)
app.jinja_env.globals["demo"] = False  # quem liga é o demo.install()
app.add_template_filter(mss, "mss")


@app.context_processor
def context():
    return {"csrf": csrf_for(sid()), "account": account_name(), "public": bool(config.PUBLIC)}


@app.errorhandler(Exception)
def friendly(error):
    if isinstance(error, HTTPException):
        if error.code < 400:
            return error
        message = t(ERRORS.get(error.code, "Não foi possível atender esse pedido."), url=URL)
        return render_template("error.html", notice=message, url=URL), error.code
    if isinstance(error, spotify.SpotifyError) and error.status == 401:
        STATE.pop("token", None)
        # link em vez de redirect: um 401 persistente viraria um laço de login
        return page(notice="O login no Spotify expirou. Entre de novo.", login_url=authorize_url())
    if isinstance(error, (spotify.SpotifyError, RuntimeError)):
        return page(notice=str(error))
    app.logger.exception("Falha inesperada")
    return page(notice=UNEXPECTED)


@app.get("/idioma/<any(pt, en):code>")
def language(code):
    """Guarda o idioma escolhido e volta para a tela de onde veio (só as deste app)."""
    back_to = request.args.get("volta")
    response = redirect(back_to if back_to in PAGES else "/")
    response.set_cookie(LANGUAGE_COOKIE, code, max_age=365 * 24 * 3600, httponly=True, samesite="Lax",
                        secure=bool(config.PUBLIC))
    return response


@app.get("/")
def index():
    return page()


def created(job):
    return "done" in job or "failed" in job  # já criou, ou pode ter criado


def keeps(job):
    """Colar de novo a mesma origem volta ao desfecho; se dá para atualizar a playlist, lê outra vez."""
    return created(job) and not ("done" in job and playlist_of(job["source"]))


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
                results = lookup.find_all(token, job)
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
    return render_template("my_playlists.html", entries=read_history(), logged=logged())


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
