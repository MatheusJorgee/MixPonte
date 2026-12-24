"""Comparação de músicas entre o mix do YouTube e o Spotify (sem rede)."""
import re
import unicodedata
from dataclasses import dataclass, replace
from difflib import SequenceMatcher


@dataclass
class Track:
    title: str
    artists: list[str]
    seconds: int
    uri: str = ""


VERSIONS = [r"ao vivo|live", r"acustico|acoustic", "remix", "instrumental", "sanfona", "versao", "cover", "playback"]
VERSION_WORDS = rf"\b(?:{'|'.join(VERSIONS)})\b"
DISC_BLOCK = r"(?i)[(\[][^()\[\]]*\b(?:dvd|cd|repert[óo]rio)\b[^()\[\]]*[)\]]"
NOISE = r"(?i)\b(?:(?:clipe|v[íi]deo) oficial|official (?:music )?video|lyric video|lyrics|lan[çc]amento oficial)\b"


def normalize(text):
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(re.findall(r"[^\W_]+", text))


def versions(title):
    text = normalize(re.sub(DISC_BLOCK, " ", title))
    return {v for v in VERSIONS if re.search(rf"\b(?:{v})\b", text)}


def name(title):
    """Título só com o nome da música; vazio se houver apenas palavras de versão."""
    title = re.sub(r"(?i)\bfeat\b.*?(?=[()\[\]]| - |$)", " ", title)
    return " ".join(re.sub(VERSION_WORDS, " ", normalize(title)).split())


def clean(track):
    title = re.sub(NOISE, " ", re.sub(DISC_BLOCK, " ", track.title))
    title = " ".join(re.sub(r"\(\s*\)|\[\s*\]", " ", title).split())
    artists = track.artists
    for artist in artists:
        words = re.findall(r"[^\W\d_]+", artist)
        if not words or " - " not in title:
            continue
        signature = r"(?<!\w)" + r"[\W_]+".join(words) + r"(?!\w)"
        if not re.search(signature, title, re.I):
            continue
        parts = [" ".join(p.split()) for p in re.sub(signature, " ", title, flags=re.I).split(" - ")]
        parts = [p for p in parts if normalize(p)]
        if sum(bool(name(p)) for p in parts) >= 2:  # sobrou "Artista - Música": a assinatura era do canal
            artists, parts = [parts[0]], parts[1:]
        title = " - ".join(parts) or title
        break
    return replace(track, title=title, artists=artists)


def ratio(a, b):
    return SequenceMatcher(None, a, b).ratio()


def classify(source, candidates):
    """Devolve (status, até 3 candidatos); em "certa" o primeiro é o escolhido."""
    src = clean(source)
    scored = []
    for candidate in candidates:
        cand = clean(candidate)
        title = ratio(name(src.title) or normalize(src.title), name(cand.title) or normalize(cand.title))
        if title < 0.5:
            continue
        artist = max((ratio(normalize(a).replace(" ", ""), normalize(b).replace(" ", ""))
                      for a in src.artists for b in cand.artists), default=0)
        diff = abs(source.seconds - candidate.seconds)
        sure = (title >= 0.85 and artist >= 0.6 and diff <= 10
                and versions(source.title) == versions(candidate.title))
        score = 0.55 * title + 0.35 * artist + 0.10 * (1 - min(diff, 60) / 60)
        scored.append((sure, score, candidate))
    if not scored:
        return "nao_encontrada", []
    scored.sort(key=lambda s: s[:2], reverse=True)
    return "certa" if scored[0][0] else "conferir", [s[2] for s in scored[:3]]
