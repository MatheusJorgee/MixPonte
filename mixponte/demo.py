"""Modo demonstração (python app.py --demo): Spotify e YouTube de mentira, músicas inventadas.

Troca as funções que falam com os dois serviços; o resto do app é o de verdade."""
import atexit
import itertools
import os
import shutil
import tempfile
import time
from pathlib import Path

from . import history, lookup, playlists, security, sessions, spotify, storage, views, web, youtube
from .i18n import english
from .matching import Track
from .search_cache import SearchCache

COVERS = "/static/demo/"
# (título, artista, duração); a última não existe no "Spotify" e a de número 2 fica em dúvida
SONGS = {
    "pt": [("Lua de Barro", "Banda Candeeiro", 214), ("Estrada de Junho", "Trio Umbuzeiro", 187),
           ("Rio Acima", "Banda Candeeiro", 222), ("Café no Terreiro", "Zé do Vale", 201),
           ("Poeira Mansa", "Trio Umbuzeiro", 176), ("Fita Amarela", "Zé do Vale", 233),
           ("Sereno", "Banda Candeeiro", 198), ("Cantiga Sem Nome", "Dona Lia", 240)],
    "en": [("Clay Moon", "The Lantern Band", 214), ("Porch Lights", "Cedar Trio", 187),
           ("Upriver", "The Lantern Band", 222), ("Morning Coffee", "Sam Vale", 201),
           ("Quiet Dust", "Cedar Trio", 176), ("Yellow Ribbon", "Sam Vale", 233),
           ("Night Dew", "The Lantern Band", 198), ("Song With No Name", "Lia Monroe", 240)],
}
DOUBTFUL = 2  # posição da música que só existe em outras versões
OTHER_VERSION = {"pt": "Playback", "en": "Instrumental"}


def language():
    return "en" if english() else "pt"


def cover(number):
    return f"{COVERS}{number % 4}.svg"


def read_mix(*_):
    return [Track(name, [artist], length) for name, artist, length in SONGS[language()]]


def mix_name():
    return "Friday night mix" if english() else "Mix de sexta"


def find_song(*_):
    name, artist, _length = SONGS[language()][0]
    return "demodemo000", name, [artist]


def results(query):
    """O que o "Spotify" acha: a música pedida, duas versões dela (a duvidosa) ou nada (a última)."""
    for code, songs in SONGS.items():
        for number, (name, artist, length) in enumerate(songs[:-1]):
            if not query.casefold().startswith(name.casefold()):
                continue
            if number == DOUBTFUL:
                return [Track(f"{name} - {OTHER_VERSION[code]}", [artist], length - 32, "demo:a", cover(1)),
                        Track(f"{name} - Remix", [artist], length + 46, "demo:b", cover(2))]
            return [Track(name, [artist], length, f"demo:{number}", cover(number))]
    return []


def install(patch=setattr, pause=0.3):
    """Liga o modo; `patch` deixa os testes desfazerem as trocas. pause: para dar para ver a busca andando."""
    def search(token, query):
        time.sleep(pause)
        return results(query)

    def auth_url(client_id, redirect_uri):  # o "login" volta direto para o app
        return "/callback?code=demo&state=demo", "demo", "demo"

    def put_cover(job, jpeg):
        if jpeg:
            job["done"]["cover"] = jpeg

    numbers = itertools.count(1)

    def create_playlist(token, name, uris):  # link diferente a cada vez: o histórico é uma linha por link
        return f"https://open.spotify.com/playlist/demo{next(numbers)}", len(uris)

    def offline(*args, **kw):
        raise spotify.SpotifyError("Não foi possível falar com o Spotify.")

    # nada do que é de verdade é lido ou gravado: logins, histórico e buscas vão para uma pasta temporária
    folder = Path(tempfile.mkdtemp(prefix="mixponte-demo-"))
    atexit.register(shutil.rmtree, folder, True)
    patch(storage, "DATA_DIR", folder / "contas")
    patch(storage, "LOG_FILE", folder / "resultados.jsonl")
    patch(lookup, "SEARCHES", SearchCache(folder / "buscas.json"))
    os.environ["SPOTIFY_CLIENT_ID"] = "demo"
    # cookie próprio: com o mesmo nome, a demonstração trocaria o do app de verdade e derrubaria o login
    cookie = f"{sessions.COOKIE}-demo"  # mantém o __Host- quando publicado
    for module in (sessions, security):
        patch(module, "COOKIE", cookie)

    patch(youtube, "read_mix", read_mix)
    patch(youtube, "read_playlist", lambda *_: (mix_name(), read_mix(), None, ""))
    patch(youtube, "find_song", find_song)
    patch(spotify, "_call", offline)  # o que escapar das trocas abaixo não sai do computador
    patch(spotify, "auth_url", auth_url)
    patch(spotify, "get_token", lambda *args: ("demo", "demo"))
    patch(spotify, "refresh", lambda *args: ("demo", "demo"))
    patch(spotify, "me", lambda token: (sessions.sid(), "Demo"))  # uma "conta" por visitante: o histórico não se mistura
    patch(spotify, "search", search)
    patch(spotify, "create_playlist", create_playlist)
    patch(spotify, "add_items", lambda token, playlist, uris: len(uris))
    patch(spotify, "rename_playlist", lambda *args: None)
    patch(spotify, "set_cover", lambda *args: None)
    patch(web, "put_cover", put_cover)
    patch(views, "thumbnail", lambda video: None)  # sem capa de vídeo a tela monta o mosaico dos álbuns
    patch(playlists, "thumbnail", lambda video: cover(0))  # a estante precisa de uma capa
    for module in (history, web):
        patch(module, "COVER_HOSTS", (*history.COVER_HOSTS, COVERS))
    web.app.jinja_env.globals["demo"] = True
