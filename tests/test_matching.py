from matching import Track as T, clean, classify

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
    assert status(T("Meu Bem", ["João Gomes"], 115), T("Meu Bem", ["João Gomes"], 132)) == "conferir"

def test_versao_so_de_um_lado():
    assert status(T("Sinônimos", ["Guilherme Ferri"], 167), T("Sinônimos - Ao Vivo", ["Guilherme Ferri"], 167)) == "conferir"

def test_acustico_sumiu():
    src = T("Naquela Mesa (Acoustic) (feat. Luysa Sapucahy)", ["Leandro Sapucahy"], 161)
    assert status(src, T("Naquela Mesa", ["Leandro Sapucahy"], 101)) == "conferir"

def test_limpeza():
    assert clean(T("Devolva-me (Clipe Oficial) [DVD Ao Vivo em Recife]", ["X"], 1)).title.startswith("Devolva-me")
    assert "oficial" not in clean(T("Timidez (Vídeo Oficial)", ["Cavalo de Pau"], 1)).title.lower()

def test_artista_colado():
    assert status(T("Deslocado", ["EdGama"], 151), T("Deslocado", ["Ed Gama"], 151)) == "certa"

def test_nao_encontrada():
    assert classify(T("Tubarões", ["Éder Teixeira"], 180), [T("Locutor", ["Marquinhos"], 180)]) == ("nao_encontrada", [])
    assert classify(T("Tubarões", ["Éder Teixeira"], 180), []) == ("nao_encontrada", [])

def test_versao_dentro_de_bloco_dvd_nao_conta():
    assert status(T("Devolva-me [DVD Ao Vivo em Recife]", ["X"], 100), T("Devolva-me", ["X"], 100)) == "certa"

def test_artista_no_titulo_nao_vira_musica():
    for title, expected in [("João Gomes - Meu Bem", "Meu Bem"), ("Meu Bem - João Gomes", "Meu Bem"),
                            ("João Gomes - Meu Bem - Ao Vivo", "Meu Bem - Ao Vivo")]:
        c = clean(T(title, ["João Gomes"], 1))
        assert (c.title, c.artists) == (expected, ["João Gomes"])

def test_certa_vem_primeiro_e_no_maximo_tres():
    src = T("Meu Bem", ["João Gomes"], 115)
    sure = T("Meu Bem", ["João Gome"], 125, "ok")
    others = [T("Meu Bem - Remix", ["João Gomes"], 115, str(i)) for i in range(3)]
    result, alts = classify(src, others + [sure])
    assert (result, len(alts), alts[0].uri) == ("certa", 3, "ok")
