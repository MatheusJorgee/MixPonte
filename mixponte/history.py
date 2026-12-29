"""As playlists criadas por cada conta, uma por linha."""
from datetime import datetime
import json
import logging
import os
import threading

from .account import current_user
from .i18n import english
from .storage import only_owner, private, private_dirs

log = logging.getLogger(__name__)
MAX_PLAYLISTS = 200  # guardadas no histórico de cada conta
HISTORY_LOCK = threading.Lock()


def history_file(user):
    return private("historicos", user)


COVER_HOSTS = ("https://i.scdn.co/", "https://i.ytimg.com/", "https://mosaic.scdn.co/")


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
        log.warning("Não foi possível gravar o histórico")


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
