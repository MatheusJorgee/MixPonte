"""Monta as telas."""
import base64

from flask import redirect, render_template

from .account import authorize_url, logged
from .config import NO_CLIENT_ID, client_id
from .playlists import thumbnail
from .sessions import STATE


def page(**context):
    notice = STATE.pop("notice", None) or (None if client_id() else NO_CLIENT_ID)
    context.setdefault("notice", notice)
    context.setdefault("typed", STATE.pop("typed", ""))
    job = STATE.get("job")
    return render_template("home.html", retry=bool(job) and not {"done", "stale"} & job.keys(),
                           logged=logged(), **context)


def back(notice, url="/"):
    STATE["notice"] = notice
    return redirect(url)


def ask_login():
    return page(notice="Entre no Spotify para continuar.", login_url=authorize_url())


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
    return render_template("result.html", done=done, groups=groups, mix=job["id"], logged=logged(),
                           picked=form.getlist("certa") if form else [], choices=form or {},
                           entered=list(entered.values()), fresh=fresh, total=len(job["tracks"]),
                           cover=cover_src(job, done.get("cover")),
                           personal=job["personal"], notice=STATE.pop("notice", None), **labels(job))


def waiting(job, busy=False):
    """A tela de espera; busy: a busca já roda em outro pedido, então só olhar de novo daqui a pouco."""
    html = render_template("searching.html", total=len(job["tracks"]), busy=busy, logged=logged(), **labels(job))
    return html, {"Refresh": "3"} if busy else {}
