"""Cria e muda a playlist no Spotify."""
import logging
from urllib.parse import urlsplit

import requests

from . import spotify
from .i18n import t
from .sessions import STATE

log = logging.getLogger(__name__)
CHECK = "Confira no Spotify se a playlist foi criada antes de tentar de novo."
UNEXPECTED = f"Algo não saiu como esperado. {CHECK}"


def thumbnail(video):
    return f"https://i.ytimg.com/vi/{video}/hqdefault.jpg"


def cover_images(job):
    """Capas para a estante: a do vídeo, ou até quatro dos álbuns que entraram."""
    if job["video"]:
        return [thumbnail(job["video"])]
    added = job["done"]["added"]
    images = [c.image for r in job["results"] for c in r["candidates"] if c.uri in added and c.image]
    return list(dict.fromkeys(images))[:4]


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
        log.exception("Falha inesperada ao criar")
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
        log.warning("Falha ao colocar a capa", exc_info=True)
        STATE["notice"] = "Não foi possível colocar a capa. Toque na capa para enviar outra foto."
