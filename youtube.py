"""Leitura de mix ou playlist do YouTube (anônima, sem login)."""
import re
from urllib.parse import parse_qs, urlparse

from ytmusicapi import YTMusic

from matching import LIMIT, Track

HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
# com http, www ou barra depois do domínio; sem isso, só finais comuns ("will.i.am" é artista)
LINK = re.compile(r"(?i:\S*://\S*|www\.\S+|(?:[\w-]+\.)+(?:com|br|net|org|be)(?:[/?:#]\S*)?)|(?:[\w-]+\.)+[a-z]{2,}/\S+")
NO_PLAYLIST = ("Não consegui ler essa playlist. Confira se ela existe, tem músicas e é pública "
               "ou não listada.")


def has_link(text):
    return any(LINK.fullmatch(word) for word in text.split())


def personal(url):
    """Mix montado para a conta do usuário (RDMM, RDGMEM...): sem login não dá para ler a mesma lista."""
    return bool(re.search(r"[?&]list=RD(?:MM|GMEM)", url))


def query(url):
    """Parâmetros de um link do YouTube; vazio se não for um."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlparse(url)
        return parse_qs(parts.query) if parts.hostname in HOSTS else {}
    except ValueError:  # urlparse recusa colchetes soltos, com mensagem em inglês
        return {}


def playlist_id(url):
    """Id de uma playlist comum ou de um álbum; None para mix ou outra coisa."""
    found = query(url).get("list", [""])[0]
    return found if re.fullmatch(r"(?:PL|OLAK5uy_)[\w-]{10,}", found) else None


def video_id(url):
    params = query(url)
    match = re.fullmatch(r"RD(?:AMVM)?([\w-]{11})", params.get("list", [""])[0])
    if match:
        return match[1]
    video = params.get("v", [""])[0]
    if params and personal(url) and re.fullmatch(r"[\w-]{11}", video):
        return video  # usa o mix da música que está tocando
    raise ValueError("Não consigo usar esse link. Cole o link de um mix ou de uma playlist do YouTube, "
                     "ou escreva o nome de uma música.")


def seconds(length):
    total = 0
    for part in length.split(":") if length else []:
        total = total * 60 + int(part)
    return total


def read_mix(video_id, client=None):
    try:
        client = client or YTMusic()
        data = client.get_watch_playlist(videoId=video_id, playlistId="RD" + video_id, limit=50)
        tracks = [Track(t["title"], [a["name"] for a in t.get("artists") or []], seconds(t.get("length")))
                  for t in data["tracks"][:50]]
    except Exception as error:
        raise RuntimeError("O YouTube não respondeu como esperado.") from error
    if not tracks:
        raise RuntimeError("O YouTube não respondeu como esperado.")
    return tracks


def find_song(text, client=None):
    """(id do vídeo, título, artistas) do primeiro resultado da busca pelo nome."""
    try:
        client = client or YTMusic()
        songs = [(s["videoId"], s["title"], [a["name"] for a in s.get("artists") or []])
                 for s in client.search(text, filter="songs") if re.fullmatch(r"[\w-]{11}", s.get("videoId") or "")]
    except Exception as error:
        raise RuntimeError("O YouTube não respondeu como esperado.") from error
    if not songs:
        raise RuntimeError("Não encontrei essa música. Confira o nome ou cole um link.")
    return songs[0]


def read_playlist(playlist_id, client=None):
    """(nome, até 100 faixas, id do vídeo da capa ou None, aviso de corte)."""
    try:
        client = client or YTMusic()
        data = client.get_playlist(playlistId=playlist_id, limit=LIMIT + 1)  # +1: saber se há mais
        available = [t for t in data["tracks"] if t.get("isAvailable", True)]
        tracks = [Track(t["title"], [a["name"] for a in t.get("artists") or []], t.get("duration_seconds") or 0)
                  for t in available[:LIMIT]]
    except Exception as error:
        raise RuntimeError(NO_PLAYLIST) from error
    if not tracks:
        raise RuntimeError(NO_PLAYLIST)
    video = available[0].get("videoId") or ""
    total = data.get("trackCount")
    note = ""
    if isinstance(total, int) and total > LIMIT:
        note = f"A playlist tem {total} músicas; usei só {len(tracks)} ({total - len(tracks)} ficaram de fora)."
    elif len(data["tracks"]) > LIMIT:
        note = f"A playlist tem mais de {LIMIT} músicas; usei só as {LIMIT} primeiras."
    return (str(data.get("title") or "Playlist do YouTube"), tracks,
            video if re.fullmatch(r"[\w-]{11}", video) else None, note)
