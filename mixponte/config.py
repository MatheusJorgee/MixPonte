"""O que muda de um computador para outro: modo publicado, endereço e client id."""
import os

from dotenv import load_dotenv

load_dotenv()
# vazio = só neste computador. Com endereço https, liga o modo publicado (README, "Publicar")


def setting(name, default=""):
    return os.environ.get(name, "").strip() or default  # "NOME=" em branco no .env vale o padrão


PUBLIC = setting("PUBLIC_URL").rstrip("/")
URL = PUBLIC or "http://127.0.0.1:8888"
REDIRECT_URI = URL + "/callback"
NO_CLIENT_ID = "Falta o SPOTIFY_CLIENT_ID no arquivo .env. Veja o README e reinicie o programa."


def client_id():
    return os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
