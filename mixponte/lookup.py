"""Procura no Spotify cada música lida."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import datetime
import json
import logging
import threading

from . import config, spotify, storage
from .matching import Track, classify, clean
from .search_cache import SearchCache
from .storage import APP_DIR, only_owner

log = logging.getLogger(__name__)
SEARCHES = SearchCache(APP_DIR / ".buscas.json")  # só músicas públicas: nada de token ou conta
SEARCH_WORKERS = 4  # buscas simultâneas no Spotify; poucas, para não provocar 429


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
        log.warning("Não foi possível guardar as buscas")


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

    if config.PUBLIC:  # o registro serve para afinar a busca no computador; publicado, juntaria o que cada um ouve
        return
    now = datetime.now().isoformat(timespec="seconds")
    lines = [json.dumps({"data": now, "origem": data(r["source"]), "status": r["status"],
                         "candidatos": [data(c) for c in r["candidates"]]}, ensure_ascii=False) + "\n"
             for r in results]
    try:
        with open(storage.LOG_FILE, "a", encoding="utf-8", opener=only_owner) as file:
            file.writelines(lines)
    except OSError:
        log.warning("Não foi possível gravar o registro de resultados")
