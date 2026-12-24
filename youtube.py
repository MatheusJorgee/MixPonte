"""Leitura de um mix do YouTube (anônima, sem login)."""
import re
from urllib.parse import parse_qs, urlparse

from ytmusicapi import YTMusic

from matching import Track

HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}


def personal(url):
    """Mix montado para a conta do usuário (RDMM, RDGMEM...): sem login não dá para ler a mesma lista."""
    return bool(re.search(r"[?&]list=RD(?:MM|GMEM)", url))


def video_id(url):
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlparse(url)
        if parts.hostname in HOSTS:
            match = re.fullmatch(r"RD(?:AMVM)?([\w-]{11})", parse_qs(parts.query).get("list", [""])[0])
            if match:
                return match[1]
            video = parse_qs(parts.query).get("v", [""])[0]
            if personal(url) and re.fullmatch(r"[\w-]{11}", video):
                return video  # usa o mix da música que está tocando
    except ValueError:  # urlparse recusa colchetes soltos, com mensagem em inglês
        pass
    raise ValueError("Cole o link de um mix de música do YouTube (o endereço tem list=RD...).")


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
