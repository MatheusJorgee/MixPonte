"""Leitura de mix ou playlist do YouTube (anônima, sem login)."""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlparse

from ytmusicapi import YTMusic

from matching import LIMIT, Track

HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
VIDEO = r"(?a:[\w-]{11})"  # id de vídeo; (?a:) porque \w também aceita letras com acento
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
    """Parâmetros de um link do YouTube ("v" também vem de youtu.be/ID e shorts/ID); vazio se não for um."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlparse(url)
    except ValueError:  # urlparse recusa colchetes soltos, com mensagem em inglês
        return {}
    if parts.hostname not in HOSTS:
        return {}
    params = parse_qs(parts.query)
    folder = "/" if parts.hostname == "youtu.be" else "/shorts/"
    if short := re.fullmatch(rf"{folder}({VIDEO})/?", parts.path):
        params["v"] = [short[1]]
    return params


def playlist_id(url):
    """Id de uma playlist comum ou de um álbum; None para mix ou outra coisa."""
    found = query(url).get("list", [""])[0]
    return found if re.fullmatch(r"(?:PL|OLAK5uy_)(?a:[\w-]{10,})", found) else None


def video_id(url):
    """O vídeo cujo mix será lido, de um link de mix ou de um vídeo só."""
    params = query(url)
    match = re.fullmatch(rf"RD(?:AMVM)?({VIDEO})", params.get("list", [""])[0])
    if match:
        return match[1]
    video = params.get("v", [""])[0]
    # vídeo sozinho ou tocando em um mix personalizado; outras listas são recusadas, para não trocar uma pela outra
    if ("list" not in params or personal(url)) and re.fullmatch(VIDEO, video):
        return video
    raise ValueError("Não consigo usar esse link. Cole o link de um vídeo, mix ou playlist do YouTube, "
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
                 for s in client.search(text, filter="songs") if re.fullmatch(VIDEO, s.get("videoId") or "")]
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
            video if re.fullmatch(VIDEO, video) else None, note)


TOP_PLAYLIST = "PL4fGSI1pDJn4Gs2meaJRo9O8PNYvhjHIg"  # "Top 100 vídeos de música — Brasil", do YouTube Charts
TOP_SHOWN = 30  # uma busca por capa; o bastante para trocar por uns dois minutos sem repetir
ART_HOSTS = ("https://yt3.googleusercontent.com/", "https://lh3.googleusercontent.com/")


def top_songs(client=None):
    """Músicas do Top 100 do Brasil com a capa quadrada do disco, para enfeitar o início.

    A playlist é de vídeos, com miniatura retangular; a capa sai da busca de músicas.
    """
    client = client or YTMusic(language="pt", location="BR")
    tracks = client.get_playlist(TOP_PLAYLIST, limit=100)["tracks"][:TOP_SHOWN]
    with ThreadPoolExecutor(4) as pool:
        return [song for song in pool.map(lambda track: album_cover(client, track), tracks) if song]


def album_cover(client, track):
    """A música correspondente no YouTube Music, ou None: melhor faltar que mostrar a capa de outra."""
    artists = [a["name"] for a in track.get("artists") or []]
    if not artists:
        return None
    name = re.split(r"[(\[]", track["title"])[0].strip()
    try:
        found = client.search(f"{name} {artists[0]}", filter="songs", limit=1)[:1]
    except Exception:  # uma busca que falha não derruba as outras
        return None
    for song in found:
        cover = (song.get("thumbnails") or [{}])[-1].get("url", "")
        same = {a["name"].casefold() for a in song.get("artists") or []} & {a.casefold() for a in artists}
        if same and cover.startswith(ART_HOSTS):
            return {"title": song["title"], "artist": ", ".join(artists),
                    "cover": re.sub(r"=w\d+-h\d+", "=w544-h544", cover)}
    return None
