"""Lista de texto e comparação de músicas com o Spotify (sem rede)."""
import re
import unicodedata
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from idioma import t


@dataclass
class Track:
    title: str
    artists: list[str]
    seconds: int
    uri: str = ""
    image: str = ""  # capa do álbum, quando vem do Spotify


LIMIT = 100  # faixas por playlist
VERSIONS = [r"ao vivo|live", r"acustico|acoustic", "remix", "instrumental", "sanfona", "versao", "cover", "playback"]
STRICT = {"remix", "instrumental", "sanfona", "versao", "playback"}  # mudam a música
VERSION_WORDS = rf"\b(?:{'|'.join(VERSIONS)})\b"
DISC_BLOCK = r"(?i)[(\[](?:[^()\[\]]*\b(?:dvd|cd|repert[óo]rio|ao vivo)\b[^()\[\]]*|[^()\[\]\d]*)[)\]]"
# "ft" e "part" também são palavras comuns: "6 ft" e "Part 2" não são créditos.
CREDIT = r"(?i)(?:\bfeat\b|(?<!\d )\bft\b|\b(?:part|pt)\.(?!\s*(?:\d|[ivx]+\b))).*?(?=[()\[\]]| - |$)"
DISC_SEGMENT = r"(?i)(?:repert[óo]rio|dvd|cd)\b"
NOISE = r"(?i)\b(?:(?:clipe|v[íi]deo) oficial|official (?:music )?video|lyric video|lyrics|lan[çc]amento oficial)\b"


# numeração: "1." e "1)" sempre; "1 -" só se sobrar outro separador ("311 - Down" é banda)
NUMBER = r"^\s*(?:\d{1,3}\s*[.)]|0\d(?=\s)|\d{1,3}\s+[-–—](?=.*\s[-–—]\s))\s*(?:[-–—]\s+)?"
SEPARATOR = r"\s+[-–—]\s+"


def read_list(text):
    """Uma música por linha, "Artista - Música": (nome, faixas, sem capa, aviso de corte)."""
    tracks, total = [], 0
    for raw in text.splitlines():
        line = re.sub(NUMBER, "", raw[:200]).strip()
        if not line:
            continue
        parts = re.split(SEPARATOR, line, maxsplit=1)
        total += 1
        if total <= LIMIT:  # das demais só a contagem: uma lista enorme não vira milhões de objetos
            tracks.append(Track(parts[-1], parts[:-1], 0))
    if not tracks:
        raise ValueError("Cole pelo menos uma música, uma por linha.")
    left = total - LIMIT
    note = t("A lista tem {total} músicas; usei as {limit} primeiras ({left} ficaram de fora).",
             total=total, limit=LIMIT, left=left) if left > 0 else ""
    return t("Minha lista"), tracks, None, note


def write_list(tracks):
    """O contrário de read_list. Só o primeiro artista: "A, B" seria relido como o nome de uma banda."""
    lines = []
    for number, track in enumerate(tracks, 1):
        title = " ".join(track.title.split())
        artist = " ".join(track.artists[0].split()) if track.artists else ""
        artist = re.sub(SEPARATOR, "-", f" {artist} ").strip()  # "a –" viraria um segundo separador
        line = f"{artist} - {title}" if artist else re.sub(SEPARATOR, "-", title)
        if re.match(NUMBER, line):  # "311 - Down - Live" perderia o começo; com numeração, só ela sai
            line = f"{number}. {line}"
        lines.append(line + "\n")
    return "".join(lines)


def normalize(text):
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(re.findall(r"[^\W_]+", text))


def versions(title):
    text = normalize(title)
    return {v for v in VERSIONS if re.search(rf"\b(?:{v})\b", text)}


def name(title):
    """Título só com o nome da música; vazio se houver apenas palavras de versão."""
    return " ".join(re.sub(VERSION_WORDS, " ", normalize(re.sub(CREDIT, " ", title))).split())


def clean(track):
    title = re.sub(NOISE, " ", re.sub(DISC_BLOCK, " ", track.title))
    title = re.sub(r"(?i)^\s*pot[- ]?pourri\s*:", " ", title)
    title = " ".join(re.sub(r"\(\s*\)|\[\s*\]", " ", title).split())
    if " - " in title:  # as palavras de versão ainda contam: classify as lê do título original
        title = " - ".join(p for p in title.split(" - ") if not re.match(DISC_SEGMENT, p))
    artists = track.artists
    for artist in artists:
        words = [w for w in re.findall(r"[^\W\d_]+", artist) if w.lower() != "e"]
        if not words or " - " not in title:
            continue
        signature = r"(?<!\w)" + r"(?:[\W_]|\be\b)+".join(words) + r"(?!\w)"
        if not re.search(signature, title, re.I):
            continue
        parts = [" ".join(p.split()) for p in re.sub(signature, " ", title, flags=re.I).split(" - ")]
        parts = [p for p in parts if normalize(p)]
        if sum(bool(name(p)) for p in parts) >= 2:  # sobrou "Artista - Música": a assinatura era do canal
            artists, parts = [parts[0]], parts[1:]
        title = " - ".join(parts) or title
        break
    return replace(track, title=title, artists=artists)


def key(title):
    """Nome para comparar; cai no título normalizado se só houver palavras de versão."""
    return name(title) or normalize(title)


def ratio(a, b):
    return SequenceMatcher(None, a, b).ratio()


def artist_key(artist):
    return normalize(artist).replace(" ", "")


def near(a, b):
    """Um nome contido no outro: "Hungria" e "Hungria Hip-Hop". Só vale com a duração batendo."""
    a, b = set(normalize(a).split()), set(normalize(b).split())
    return bool(a and b) and (a <= b or b <= a) and len("".join(min(a, b, key=len))) >= 4


def reads_as(source, candidate, diff):
    """O título do vídeo diz esta música e este artista? O canal nem sempre é o artista."""
    wanted = key(clean(candidate).title).replace(" ", "")
    if not wanted:
        return False

    def is_artist(text):
        return any(artist_key(text) == artist_key(a) or (source.seconds and diff <= 10 and near(text, a)) for a in candidate.artists)

    def is_song(text):
        return key(text).replace(" ", "") == wanted

    if is_song(clean(source).title) and any(map(is_artist, source.artists)):
        return True
    title = re.sub(r"^\s*\d{1,3}\s*[.)]\s+", "", re.sub(NOISE, " ", re.sub(DISC_BLOCK, " ", source.title)))
    parts = re.split(r"\s+[-–—]\s+", title)  # "Artista - Música" ou "Música - Artista"
    for index, part in enumerate(parts):
        others = [name(p) for i, p in enumerate(parts) if i != index]
        names = [n for p in parts[:index] + parts[index + 1:] for n in re.split(r"(?i),|&|\+|\bx\b|\be\b", p)]
        if is_song(part) and any(map(is_artist, others + [name(n) for n in names])):
            return True
    return False


def classify(source, candidates):
    """Devolve (status, até 3 candidatos); em "certa" o primeiro é o escolhido."""
    src = clean(source)
    scored = []
    for candidate in candidates:
        cand = clean(candidate)
        a_key, b_key = key(src.title), key(cand.title)
        title = ratio(a_key, b_key)
        diff = abs(source.seconds - candidate.seconds) if source.seconds else 0  # lista de texto não tem duração
        read = reads_as(source, candidate, diff)
        if title < 0.5 and not read:
            continue
        pairs = [(artist_key(a), artist_key(b)) for a in src.artists for b in cand.artists]
        artist = max((ratio(a, b) for a, b in pairs), default=0)
        same_artist = any(a and a == b for a, b in pairs)  # parecido não basta: "João Gomes" x "João Torres"
        wanted, found = versions(source.title), versions(candidate.title)
        # "ao vivo"/"acústico" e a duração variam entre o vídeo e o Spotify: só escolhem a melhor versão
        other = (wanted ^ found) & STRICT or "cover" in found - wanted
        sure = read and not other
        same_artist = same_artist or read
        score = 0.55 * title + 0.35 * artist + 0.10 * (1 - min(diff, 60) / 60)
        scored.append(((sure, same_artist, sure and wanted == found, -diff if sure else score), candidate))
    if not scored:
        return "nao_encontrada", []
    scored.sort(key=lambda s: s[0], reverse=True)
    return "certa" if scored[0][0][0] else "conferir", [s[1] for s in scored[:3]]
