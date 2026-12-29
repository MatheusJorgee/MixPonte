import pytest

from mixponte.matching import Track
from mixponte.youtube import find_song, personal, playlist_id, read_mix, read_playlist, video_id


def test_links_validos():
    for u in ["https://youtube.com/playlist?list=RDctETsCsIRgk&playnext=1&si=x",
              "https://www.youtube.com/watch?v=ctETsCsIRgk&list=RDctETsCsIRgk",
              "https://m.youtube.com/playlist?list=RDctETsCsIRgk",
              "https://music.youtube.com/playlist?list=RDAMVMctETsCsIRgk"]:
        assert video_id(u) == "ctETsCsIRgk"


@pytest.mark.parametrize("lista", ["RDGMEMwszhvUZfropUEAqlbVQgiA", "RDMM"])
def test_mix_personalizado_usa_o_video(lista):
    u = f"https://www.youtube.com/watch?v=QjDuJfygyTk&list={lista}&start_radio=1"
    assert personal(u) and video_id(u) == "QjDuJfygyTk"


@pytest.mark.parametrize("u", [
    "https://youtu.be/ctETsCsIRgk", "youtu.be/ctETsCsIRgk?si=abc&t=10",
    "https://www.youtube.com/watch?v=ctETsCsIRgk", "https://m.youtube.com/watch?app=desktop&v=ctETsCsIRgk&t=3s",
    "https://music.youtube.com/watch?v=ctETsCsIRgk&si=x", "https://youtube.com/shorts/ctETsCsIRgk",
    "https://www.youtube.com/shorts/ctETsCsIRgk/?feature=share", "https://youtu.be/ctETsCsIRgk?list=RDMM"])
def test_link_de_um_video(u):
    assert video_id(u) == "ctETsCsIRgk" and playlist_id(u) is None


def test_link_curto_com_lista_vale_a_lista():
    assert video_id("https://youtu.be/QjDuJfygyTk?list=RDctETsCsIRgk") == "ctETsCsIRgk"
    assert playlist_id("https://youtu.be/QjDuJfygyTk?list=PLFgquLnL59alCl") == "PLFgquLnL59alCl"


@pytest.mark.parametrize("u", ["", "abc", "https://youtu.be/", "https://youtu.be/curto", "https://youtube.com/ctETsCsIRgk",
    "https://youtu.be/ctETsCsIRgk/outra", "https://evil.com/shorts/ctETsCsIRgk", "https://evil.com/watch?v=ctETsCsIRgk",
    "https://youtube.com/watch?v=ctETsCsIRgk&list=WL", "https://youtube.com/watch?v=ctETsCsIRg٣",
    "https://youtu.be/ctETsCsIRgé", "https://youtube.com/playlist?list=RDctETsCsIRgé",
    "https://youtube.com/playlist?list=RDMM",
    "https://evil.com/playlist?list=RDctETsCsIRgk", "https://[youtube.com"])
def test_links_invalidos(u):
    with pytest.raises(ValueError, match="Não consigo usar esse link"):
        video_id(u)


class Fake:
    def __init__(self, tracks):
        self.tracks = tracks

    def get_watch_playlist(self, **kw):
        self.kw = kw
        return {"tracks": self.tracks}


def test_leitura():
    t = {"title": "Timidez", "artists": [{"name": "Cavalo de Pau"}], "length": "3:10"}
    client = Fake([t] * 60)
    assert read_mix("ctETsCsIRgk", client) == [Track("Timidez", ["Cavalo de Pau"], 190)] * 50
    assert client.kw == {"videoId": "ctETsCsIRgk", "playlistId": "RDctETsCsIRgk", "limit": 50}


def test_duracao_longa_e_campos_ausentes():
    tracks = [{"title": "A", "artists": [{"name": "B"}], "length": "1:02:03"},
              {"title": "C", "artists": None}]
    assert read_mix("ctETsCsIRgk", Fake(tracks)) == [Track("A", ["B"], 3723), Track("C", [], 0)]


def test_vazio():
    with pytest.raises(RuntimeError, match="O YouTube não respondeu como esperado."):
        read_mix("ctETsCsIRgk", Fake([]))


def test_erro_da_biblioteca():
    class Quebrado:
        def get_watch_playlist(self, **kw):
            raise KeyError("contents")

    with pytest.raises(RuntimeError, match="O YouTube não respondeu como esperado."):
        read_mix("ctETsCsIRgk", Quebrado())


def test_link_sem_https():
    for u in ["youtube.com/playlist?list=RDctETsCsIRgk",
              " music.youtube.com/playlist?list=RDAMVMctETsCsIRgk "]:
        assert video_id(u) == "ctETsCsIRgk"


@pytest.mark.parametrize("u,expected", [
    ("https://youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI", "PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"),
    ("music.youtube.com/watch?v=ctETsCsIRgk&list=OLAK5uy_abcdefghij", "OLAK5uy_abcdefghij"),
    ("https://youtube.com/playlist?list=RDctETsCsIRgk", None),
    ("https://youtube.com/playlist?list=PL123", None),
    ("https://youtube.com/playlist?list=PLFgquLnL59alClé", None),
    ("https://evil.com/playlist?list=PLFgquLnL59alCl", None),
    ("https://[youtube.com", None), ("abc", None)])
def test_link_de_playlist(u, expected):
    assert playlist_id(u) == expected


def item(number, **extra):
    return {"title": f"M{number}", "artists": [{"name": "A"}], "duration_seconds": 100,
            "videoId": f"video{number:06d}", **extra}


class Playlist:
    def __init__(self, tracks, **data):
        self.data = {"title": "Forró", "tracks": tracks, **data}

    def get_playlist(self, playlistId, **kw):
        self.kw = {"playlistId": playlistId, **kw}
        return self.data


def test_le_playlist_e_pula_indisponivel():
    client = Playlist([item(1, isAvailable=False), item(2), item(3, artists=None)], trackCount=3)
    assert read_playlist("PLx", client) == ("Forró", [Track("M2", ["A"], 100), Track("M3", [], 100)],
                                            "video000002", "")
    assert client.kw == {"playlistId": "PLx", "limit": 101}


@pytest.mark.parametrize("count,note", [(182, "82 ficaram de fora"), (None, "mais de 100")])
def test_playlist_grande_e_cortada_com_aviso(count, note):
    name, tracks, _, text = read_playlist("PLx", Playlist([item(n) for n in range(101)], trackCount=count))
    assert len(tracks) == 100 and note in text


@pytest.mark.parametrize("video", ["../x", "ctETsCsIRgé"])
def test_capa_so_com_id_de_video_valido(video):
    assert read_playlist("PLx", Playlist([item(1, videoId=video)]))[2] is None


@pytest.mark.parametrize("client", [Playlist([]), Playlist([item(1, isAvailable=False)]), object()])
def test_playlist_vazia_privada_ou_inexistente(client):
    with pytest.raises(RuntimeError, match="Não consegui ler essa playlist"):
        read_playlist("PLx", client)


class Search:
    def __init__(self, found):
        self.found = found

    def search(self, query, **kw):
        self.call = query, kw
        return self.found


SONG = {"videoId": "ctETsCsIRgk", "title": "Timidez", "artists": [{"name": "Cavalo de Pau"}]}


def test_nome_usa_o_primeiro_resultado_que_da_para_tocar():
    client = Search([{**SONG, "videoId": None}, SONG, {**SONG, "title": "Outra"}])
    assert find_song("timidez", client) == ("ctETsCsIRgk", "Timidez", ["Cavalo de Pau"])
    assert client.call == ("timidez", {"filter": "songs"})


def test_nome_sem_artista_no_resultado():
    assert find_song("x", Search([{**SONG, "artists": None}])) == ("ctETsCsIRgk", "Timidez", [])


def test_nome_sem_resultado():
    with pytest.raises(RuntimeError, match="Não encontrei essa música"):
        find_song("x", Search([]))


def test_nome_com_erro_da_biblioteca():
    with pytest.raises(RuntimeError, match="O YouTube não respondeu como esperado."):
        find_song("x", object())


def test_link_vale_ate_2048_caracteres():
    base = "https://www.youtube.com/watch?v=ctETsCsIRgk&x="
    assert video_id(base + "a" * (2048 - len(base))) == "ctETsCsIRgk"
    with pytest.raises(ValueError):
        video_id(base + "a" * (2049 - len(base)))


def test_parametro_repetido_vale_o_primeiro():
    assert video_id("https://youtube.com/watch?v=ctETsCsIRgk&v=QjDuJfygyTk") == "ctETsCsIRgk"
    assert video_id("https://youtube.com/watch?list=RDctETsCsIRgk&list=WL&list=RDQjDuJfygyTk") == "ctETsCsIRgk"
    assert playlist_id("https://youtube.com/playlist?list=PLFgquLnL59alCl&list=WL&list=PLoutraoutraoutra") == "PLFgquLnL59alCl"


def test_minutos_e_segundos_somam():
    assert read_mix("ctETsCsIRgk", Fake([{"title": "A", "length": "1:07"}]))[0].seconds == 67


def test_playlist_sem_duracao_fica_zero():
    assert read_playlist("PLx", Playlist([item(1, duration_seconds=None)]))[1][0].seconds == 0


@pytest.mark.parametrize("count", [100, None])
def test_playlist_com_o_limite_exato_nao_avisa(count):
    assert read_playlist("PLx", Playlist([item(n) for n in range(100)], trackCount=count))[3] == ""


def test_aviso_conta_o_que_entrou_e_o_que_ficou():
    note = read_playlist("PLx", Playlist([item(n) for n in range(101)], trackCount=101))[3]
    assert note == "A playlist tem 101 músicas; usei só 100 (1 ficaram de fora)."
