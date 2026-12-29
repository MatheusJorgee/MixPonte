import pytest

from mixponte.matching import Track as T, clean, classify, near, read_list, write_list

def status(src, cand): return classify(src, [cand])[0]

def test_exata():
    assert status(T("Ainda Gosto Dela", ["Jhonatan Cruz"], 162), T("Ainda Gosto Dela", ["Jhonatan Cruz"], 162)) == "certa"

def test_pontuacao_de_versao_diferente():
    assert status(T("Ficar por Ficar - Na Sanfona (Instrumental)", ["Talyson do acordeon"], 109),
                  T("Ficar por Ficar - Na Sanfona - Instrumental", ["Talyson do acordeon"], 109)) == "certa"

def test_outra_musica_nao_passa():
    src = T("João Gomes - Flor de Tangerina (Lançamento Oficial) MF EXPLODE", ["MF EXPLODE 1.0"], 158)
    assert status(src, T("Flor de Flamboyant", ["João Gomes"], 207)) != "certa"

def test_upload_de_canal():
    c = clean(T("João Gomes - Flor de Tangerina (Lançamento Oficial) MF EXPLODE", ["MF EXPLODE 1.0"], 158))
    assert (c.title, c.artists) == ("Flor de Tangerina", ["João Gomes"])

def test_duracao_diferente():
    assert status(T("Meu Bem", ["João Gomes"], 115), T("Meu Bem", ["João Gomes"], 132)) == "certa"

def test_versao_so_de_um_lado():
    assert status(T("Sinônimos", ["Guilherme Ferri"], 167), T("Sinônimos - Ao Vivo", ["Guilherme Ferri"], 167)) == "certa"

def test_acustico_sumiu():
    src = T("Naquela Mesa (Acoustic) (feat. Luysa Sapucahy)", ["Leandro Sapucahy"], 161)
    assert status(src, T("Naquela Mesa", ["Leandro Sapucahy"], 101)) == "certa"

def test_limpeza():
    assert clean(T("Devolva-me (Clipe Oficial) [DVD Ao Vivo em Recife]", ["X"], 1)).title.startswith("Devolva-me")
    assert "oficial" not in clean(T("Timidez (Vídeo Oficial)", ["Cavalo de Pau"], 1)).title.lower()

def test_artista_colado():
    assert status(T("Deslocado", ["EdGama"], 151), T("Deslocado", ["Ed Gama"], 151)) == "certa"

def test_nao_encontrada():
    assert classify(T("Tubarões", ["Éder Teixeira"], 180), [T("Locutor", ["Marquinhos"], 180)]) == ("nao_encontrada", [])
    assert classify(T("Tubarões", ["Éder Teixeira"], 180), []) == ("nao_encontrada", [])

def pair(a, b): return status(T(a, ["X"], 100), T(b, ["X"], 100))

@pytest.mark.parametrize("title", ["Meu Bem [DVD Remix em Recife]", "Meu Bem (Remix no DVD)", "Meu Bem (CD Instrumental)"])
def test_versao_dentro_de_bloco_de_disco_conta(title):
    assert pair(title, "Meu Bem") == "conferir"

def test_mesma_versao_dentro_e_fora_do_bloco():
    assert pair("Meu Bem (Ao Vivo)", "Meu Bem [DVD Ao Vivo]") == "certa"

@pytest.mark.parametrize("a, b", [("Saudade Parte 1", "Saudade Parte 2"),
                                  ("Meu Pedaço de Pecado", "Meu Pedaço de Pecado 2"),
                                  ("Meu Amor", "Teu Amor"), ("Amor de Verão", "Amor de Verdade"),
                                  ("Saudade Part 1", "Saudade Part 2"), ("The Best Part of Me", "The Best Part of You")])
def test_palavras_ou_numeros_diferentes(a, b):
    assert pair(a, b) == "conferir"

def test_caixa_acento_pontuacao_e_espaco_nao_contam():
    assert pair("Devolva-me, Coração!", "devolva me coracao") == "certa"
    assert pair("Pout Pourri", "Poutpourri") == "certa"

@pytest.mark.parametrize("credit", ["ft. Fulano", "(ft. Fulano)", "ft Fulano", "part. Fulano", "(Part. Fulano)",
                                    "[part. especial Fulano]", "feat. Fulano", "(feat Fulano)"])
def test_creditos_nao_contam(credit):
    assert pair(f"Meu Bem {credit}", "Meu Bem") == "certa"

@pytest.mark.parametrize("title", ["", "???", "(Clipe Oficial)"])
def test_titulo_vazio_nunca_e_certa(title):
    assert pair(title, title) != "certa"

def test_artista_no_titulo_nao_vira_musica():
    for title, expected in [("João Gomes - Meu Bem", "Meu Bem"), ("Meu Bem - João Gomes", "Meu Bem"),
                            ("João Gomes - Meu Bem - Ao Vivo", "Meu Bem - Ao Vivo")]:
        c = clean(T(title, ["João Gomes"], 1))
        assert (c.title, c.artists) == (expected, ["João Gomes"])

def test_certa_vem_primeiro_e_no_maximo_tres():
    src = T("Meu Bem", ["João Gomes"], 115)
    sure = T("Meu Bem", ["João Gomes"], 125, "ok")
    others = [T("Meu Bem - Remix", ["João Gomes"], 115, str(i)) for i in range(3)]
    result, alts = classify(src, others + [sure])
    assert (result, len(alts), alts[0].uri) == ("certa", 3, "ok")

@pytest.mark.parametrize("a, b", [("João Gomes", "João Torres"), ("João Gomes", "João Bosco"),
                                  ("Guilherme Ferri", "Guilherme Arantes"), ("Felipe Amorim", "Felipe Araújo"),
                                  ("João Gomes", "João Gome")])
def test_artista_parecido_nao_e_certa(a, b):
    assert status(T("Meu Bem", [a], 100), T("Meu Bem", [b], 105)) == "conferir"

def test_basta_um_artista_igual():
    assert status(T("Meu Bem", ["João Gomes", "Mestrinho"], 100), T("Meu Bem", ["Outro", "mestrinho"], 100)) == "certa"

def test_artista_certo_vem_antes_do_errado():
    src = T("Sinônimos", ["Guilherme Ferri"], 167)
    wrong = T("Sinônimos", ["Guilherme Arantes"], 167, "errado")
    right = T("Sinônimos - Remix", ["Guilherme Ferri"], 200, "certo")
    result, alts = classify(src, [wrong, right])
    assert (result, alts[0].uri) == ("conferir", "certo")

POSTINHO = "POSTINHO DE GASOLINA - Enzo O Bruxo - REPERTÓRIO PROMOCIONAL SETEMBRO"

def test_segmento_de_repertorio_sai_do_titulo():
    c = clean(T(POSTINHO, ["Enzo o Bruxo", "Cheiro de Amor"], 1))
    assert (c.title, c.artists) == ("POSTINHO DE GASOLINA", ["Enzo o Bruxo", "Cheiro de Amor"])

@pytest.mark.parametrize("segment", ["Repertorio Novo", "DVD Em Recife", "CD 2026"])
def test_segmentos_de_disco(segment):
    assert clean(T(f"Meu Bem - {segment}", ["X"], 1)).title == "Meu Bem"

def test_versao_em_segmento_removido_conta():
    assert pair("Meu Bem - DVD Remix", "Meu Bem") == "conferir"
    assert pair("Meu Bem - DVD Remix", "Meu Bem - Remix") == "certa"

def test_escolhe_a_mesma_versao_e_a_duracao_mais_proxima():
    src = T("Fada", ["X"], 229)
    found = [T("Fada", ["X"], 100, "curta"), T("Fada - Ao Vivo", ["X"], 229, "viva"), T("Fada", ["X"], 220, "perto")]
    assert classify(src, found)[1][0].uri == "perto"

def test_cover_so_no_candidato_nao_e_certa():
    assert pair("Meu Bem [Cover]", "Meu Bem") == "certa"
    assert pair("Meu Bem", "Meu Bem (Cover)") == "conferir"

@pytest.mark.parametrize("title, artists", [("Victor & Leo - Vida Boa (Villa Country)", ["Victor & Leo"]),
    ("Hugo e Guilherme - Vida Boa - DVD No Pelo", ["Hugo & Guilherme"]),
    ("Victor & Leo - Vida Boa (Revivem a História - Ao Vivo em Uberlândia)", ["Victor & Leo"])])
def test_legendas_saem_do_titulo(title, artists):
    assert status(T(title, artists, 200), T("Vida Boa", artists, 200)) == "certa"


@pytest.mark.parametrize("line,artist,title", [
    ("Falamansa - Xote da Alegria", ["Falamansa"], "Xote da Alegria"),
    ("  3. Falamansa – Xote - Ao Vivo ", ["Falamansa"], "Xote - Ao Vivo"),
    ("12) Falamansa — Xote", ["Falamansa"], "Xote"),
    ("01 - Falamansa - Xote", ["Falamansa"], "Xote"),
    ("02 Falamansa - Xote", ["Falamansa"], "Xote"),
    ("311 - Down", ["311"], "Down"),
    ("50 Cent - In da Club", ["50 Cent"], "In da Club"),
    ("Anti-Herói", [], "Anti-Herói")])
def test_linha_da_lista(line, artist, title):
    assert read_list(f"\n{line}\n\n") == ("Minha lista", [T(title, artist, 0)], None, "")


def test_lista_cortada_avisa():
    _, tracks, _, note = read_list("\n".join(f"A - M{n}" for n in range(103)))
    assert len(tracks) == 100 and "3 ficaram de fora" in note


def test_lista_vazia():
    with pytest.raises(ValueError, match="pelo menos uma música"):
        read_list(" \n\n")


def test_sem_duracao_mantem_a_ordem_do_spotify():
    first = T("Xote", ["Falamansa"], 240, "uri:1")
    second = T("Xote", ["Falamansa"], 100, "uri:2")
    status, found = classify(T("Xote", ["Falamansa"], 0), [first, second])
    assert status == "certa" and found == [first, second]


def test_sem_artista_vai_para_conferir():
    assert classify(T("Xote", [], 0), [T("Xote", ["Falamansa"], 100)])[0] == "conferir"

@pytest.mark.parametrize("title, channel, song, artists", [
    ("Teto - Liame", "30PRAUM", "Liame", ["Teto"]),
    ("BRANDÃO85, JAPA - TALISMÃ", "30PRAUM", "TALISMÃ", ["Brandão85", "Japa"]),
    ("5 . Djonga - SOLTO pt. Hot", "Djonga", "SOLTO", ["Djonga", "Hot"]),
    ("Aliança - Tribalistas Ao Vivo", "Marisa Monte", "Aliança - Ao Vivo", ["Tribalistas"]),
    ("Planeta de Cores", "Tropykalia", "Planeta de Cores", ["Forrozão Tropykalia"]),
    ("Amor e Fé (Acústico)", "Hungria Hip-Hop", "Amor e Fé - Acústico", ["Hungria"]),
    ("DINO - Lanterna dos Afogados Feat. Rionegro | DVD Barzim", "Dino Fonseca", "Lanterna dos Afogados", ["Dino Fonseca"])])
def test_canal_ou_grafia_diferente_do_artista(title, channel, song, artists):
    assert status(T(title, [channel], 200), T(song, artists, 204)) == "certa"

@pytest.mark.parametrize("title, channel, song, artist, seconds", [
    ("Teto - Liame", "30PRAUM", "Liame", "Outro Cantor", 200),
    ("Saudade - Parte 2", "X", "Saudade", "X", 200),
    ("Planeta de Cores", "Tropykalia", "Planeta de Cores", "Forrozão Tropykalia", 300),
    ("Meu Bem", "João Gomes", "Meu Bem", "João Torres", 200)])
def test_continua_duvidosa(title, channel, song, artist, seconds):
    assert status(T(title, [channel], 200), T(song, [artist], seconds)) != "certa"

def test_local_da_gravacao_ao_vivo_nao_faz_parte_do_nome():
    assert status(T("Pra Me Refazer (Ao Vivo No Rio De Janeiro / 2020)", ["ANAVITÓRIA"], 210),
                  T("Pra Me Refazer - Ao Vivo", ["Sandy", "ANAVITÓRIA"], 208)) == "certa"


@pytest.mark.parametrize("artist", ["", "a – ", "– a", " - "])
def test_artista_estranho_sobrevive_a_salvar_e_reler(artist):
    saved = write_list([T("Timidez", [artist], 0)])
    assert write_list(read_list(saved)[1]) == saved


def test_formato_do_txt():
    tracks = [T("Xote  da Alegria", ["Falamansa", "Outro"], 0), T("Down - Live", ["311"], 0), T("A - B", [], 0)]
    assert write_list(tracks) == "Falamansa - Xote da Alegria\n2. 311 - Down - Live\nA-B\n"


def test_lista_com_o_limite_exato_nao_avisa_e_linha_enorme_e_cortada():
    assert read_list("\n".join(f"A - M{n}" for n in range(100)))[3] == ""
    assert read_list("x" * 500)[1][0].title == "x" * 200


@pytest.mark.parametrize("a, b, expected", [("Hungria", "Hungria Hip-Hop", True), ("Hungria Hip-Hop", "Hungria", True),
                                            ("João Gomes", "João Gomes", True), ("Ana", "Ana Castela", False),
                                            ("Anav", "Anav Vitória", True), ("", "Hungria", False),
                                            ("João Gomes", "João Torres", False)])
def test_nome_contido_no_outro(a, b, expected):
    assert near(a, b) is expected


@pytest.mark.parametrize("seconds, expected", [(210, "certa"), (211, "conferir"), (190, "certa"), (189, "conferir")])
def test_nome_parecido_so_vale_com_ate_dez_segundos(seconds, expected):
    assert status(T("Amor e Fé", ["Hungria Hip-Hop"], 200), T("Amor e Fé", ["Hungria"], seconds)) == expected


@pytest.mark.parametrize("first", ["123", "Zeca"])
def test_artista_sem_assinatura_no_titulo_passa_para_o_proximo(first):
    assert clean(T("João Gomes - Meu Bem", [first, "João Gomes"], 1)).title == "Meu Bem"


def test_metade_parecida_ainda_aparece_para_conferir():
    assert status(T("ab", ["X"], 100), T("ac", ["Y"], 100)) == "conferir"
    assert status(T("abc", ["X"], 100), T("xyz", ["Y"], 100)) == "nao_encontrada"


@pytest.mark.parametrize("better, worse", [
    (("Meu Bem", "Zeca", 100), ("Meu Bem", "Zeca", 130)),           # duração mais próxima
    (("Meu Bem", "Zeca", 130), ("Meu Bem", "Zeca", 155)),
    (("Meu Bem", "João Gome", 100), ("Meu Bem", "Zeca", 100)),      # artista mais parecido
    (("Meu Bem", "Zeca", 100), ("Meu Bom", "Zeca", 100)),           # título mais parecido
    (("Meu Bem", "Zeca", 160), ("Meu", "Zeca", 100)),               # o título pesa mais que a duração
    (("Meu Bem", "João Gome", 900), ("Meu Bem", "Zeca", 100))])     # a duração pesa no máximo um minuto
def test_ordem_das_duvidosas(better, worse):
    src = T("Meu Bem", ["João Gomes"], 100)
    a, b = (T(title, [artist], seconds, uri) for (title, artist, seconds), uri in [(better, "melhor"), (worse, "pior")])
    assert [c.uri for c in classify(src, [b, a])[1]] == ["melhor", "pior"]
