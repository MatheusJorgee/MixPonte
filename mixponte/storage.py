"""Onde ficam os arquivos do programa, sempre legíveis só pelo dono."""
import hashlib
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent  # a pasta do projeto, seja de onde for aberto
DATA_DIR = APP_DIR / ".contas"  # logins (um por navegador) e históricos (um por conta do Spotify)
LOG_FILE = APP_DIR / ".resultados.jsonl"


def private(folder, key):
    return DATA_DIR / folder / (hashlib.sha256(key.encode()).hexdigest() + ".json")


def only_owner(path, flags):
    return os.open(path, flags, 0o600)


def private_dirs(folder):
    for directory in (DATA_DIR, folder):  # um de cada vez: mkdir só aplica o modo na última pasta
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
