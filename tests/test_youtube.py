import pytest

from matching import Track
from youtube import personal, read_mix, video_id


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


@pytest.mark.parametrize("u", ["", "abc", "https://youtu.be/ctETsCsIRgk",
    "https://youtube.com/playlist?list=PL123", "https://youtube.com/playlist?list=RDMM",
    "https://evil.com/playlist?list=RDctETsCsIRgk", "https://[youtube.com"])
def test_links_invalidos(u):
    with pytest.raises(ValueError, match="Cole o link"):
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
