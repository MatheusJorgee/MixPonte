"""Resultados de busca do Spotify guardados em disco: música repetida não espera a rede. Sem token nem conta."""
import json
import os
import threading
import time
from dataclasses import astuple
from pathlib import Path

from .matching import Track

MAX_AGE = 7 * 24 * 3600  # segundos; depois disso o Spotify pode ter mudado
MAX_ENTRIES = 1000  # perguntas guardadas (perto de 2 MB)


def _key(query):
    return " ".join(query.casefold().split())


def _fresh(when):
    return 0 <= time.time() - when < MAX_AGE


def _valid(track):
    return (all(isinstance(text, str) for text in (track.title, track.uri, track.image)) and track.uri
            and type(track.seconds) is int and isinstance(track.artists, list)
            and all(isinstance(artist, str) for artist in track.artists))


class SearchCache:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.entries = None  # {pergunta: (quando, músicas)}, da mais antiga para a mais nova; lido no primeiro uso

    def _load(self):
        if self.entries is not None:
            return self.entries
        self.entries = {}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8")).items()
        except (OSError, ValueError, AttributeError, RecursionError):  # sem arquivo ou estragado: começa vazio
            return self.entries
        for query, entry in saved:
            try:
                when, hits = entry
                tracks = [Track(*hit) for hit in hits]
                if tracks and _fresh(when) and all(map(_valid, tracks)):
                    self.entries[query] = (when, tracks)
            except (TypeError, ValueError):
                continue
        return self.entries

    def get(self, query):
        """As músicas guardadas, ou None."""
        with self.lock:
            when, tracks = self._load().get(_key(query), (0, []))
            return list(tracks) if tracks and _fresh(when) else None

    def put(self, query, tracks):
        """Sem resultado não é guardado: a música pode entrar no Spotify amanhã."""
        if not tracks:
            return
        with self.lock:
            entries = self._load()
            entries.pop(_key(query), None)
            entries[_key(query)] = (time.time(), list(tracks))
            while len(entries) > MAX_ENTRIES:
                del entries[next(iter(entries))]

    def save(self):
        """Troca o arquivo inteiro de uma vez; OSError fica para quem chama."""
        with self.lock:
            if not self.entries:
                return
            data = {query: (when, [astuple(track) for track in tracks])
                    for query, (when, tracks) in self.entries.items()}
            draft = self.path.with_name(self.path.name + ".tmp")
            draft.write_text(json.dumps(data), encoding="utf-8")
            os.replace(draft, self.path)
