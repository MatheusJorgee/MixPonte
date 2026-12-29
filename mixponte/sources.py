"""O que a pessoa colou: link, lista ou nome de música."""
import hashlib

from . import youtube
from .i18n import t
from .matching import read_list
from .youtube import has_link, playlist_id, video_id


def request_source(text):
    """(tipo, referência, leitor) do que foi colado; o leitor devolve (nome, faixas, id do vídeo, aviso)."""
    if not text:
        raise ValueError("Cole um link, uma lista ou escreva o nome de uma música.")
    if has_link(text):
        if len(text.split()) > 1:
            raise ValueError("Cole só o link, sem outro texto junto.")
        if playlist := playlist_id(text):
            return "playlist", playlist, lambda: youtube.read_playlist(playlist)
        video = video_id(text)

        def mix_reader():
            tracks = youtube.read_mix(video)
            return f"Mix: {tracks[0].title}", tracks, video, ""

        return "mix", video, mix_reader
    if len(text.splitlines()) > 1:
        found = read_list(text)
        key = hashlib.sha256(repr(found[1]).encode()).hexdigest()
        return "lista", key, lambda: found
    name = text[:200]

    def name_reader():
        video, title, artists = youtube.find_song(name)
        song = " – ".join([title, *([", ".join(artists)] if artists else [])])
        return f"Mix: {title}", youtube.read_mix(video), video, t("Mix a partir de «{song}»", song=song)

    return "nome", name.casefold(), name_reader
