"""O modo publicado é decidido ao importar o app: cada caso roda num Python novo."""
import json
import os
import subprocess
import sys
from pathlib import Path

from cryptography.fernet import Fernet

from mixponte import spotify

ROOT = Path(__file__).resolve().parent.parent


def run(code, **env):
    env = {**os.environ, "SPOTIFY_CLIENT_ID": "x", "PUBLIC_URL": "https://ponte.example",
           "MIXPONTE_KEY": Fernet.generate_key().decode(), **env}
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)


def test_publicado_liga_https_cookie_seguro_e_so_o_proprio_endereco():
    out = run("""
import json
from mixponte import config, web
client = web.app.test_client()
page = client.get("/", base_url="https://ponte.example")
other = client.get("/", base_url="https://outro.example")
print(json.dumps([page.status_code, page.headers["Set-Cookie"], page.headers["Strict-Transport-Security"],
                  other.status_code, config.REDIRECT_URI]))
""")
    status, cookie, hsts, other, redirect = json.loads(out.stdout)
    assert (status, other, redirect) == (200, 400, "https://ponte.example/callback")
    assert cookie.startswith("__Host-mixponte=") and "Secure" in cookie and "HttpOnly" in cookie
    assert "max-age" in hsts


def test_o_limite_conta_quem_visita_e_nao_o_proxy():
    out = run("""
from mixponte import security, web
security.MAX_POSTS = 1
security.check_csrf.__code__ = (lambda: None).__code__
def send(who):
    return web.app.test_client().post("/logout", base_url="https://ponte.example",
                                      headers={"X-Forwarded-For": who}).status_code
print(send("1.1.1.1"), send("2.2.2.2"), send("1.1.1.1"))
""")
    codes = out.stdout.split()
    assert codes[1] != "429" and codes[2] == "429", out.stderr


def test_nao_sobe_publicado_sem_protecao():
    assert "https" in run("import app", PUBLIC_URL="http://ponte.example").stderr
    assert "MIXPONTE_KEY" in run("import app", MIXPONTE_KEY="").stderr
    for url in ("https://ponte.example/app", "https://ponte.example?x=1"):  # quebrariam a volta do login
        assert "PUBLIC_URL" in run("import app", PUBLIC_URL=url).stderr


def test_publicado_nao_diz_que_so_roda_neste_computador():
    out = run("""
from mixponte import web
print("só neste computador" in web.app.test_client().get("/", base_url="https://ponte.example").text)
""")
    assert out.stdout.strip() == "False", out.stderr


def test_login_gravado_criptografado(tmp_path, monkeypatch):
    path = tmp_path / "login.json"
    monkeypatch.setenv("MIXPONTE_KEY", Fernet.generate_key().decode())
    spotify.save_refresh("segredo-do-login", path, "usuario")
    assert "segredo-do-login" not in path.read_text()
    assert spotify.load_refresh(path) == "segredo-do-login"
    monkeypatch.setenv("MIXPONTE_KEY", Fernet.generate_key().decode())
    assert spotify.load_refresh(path) is None


def test_bind_em_branco_fica_so_neste_computador():
    out = run("""
import app
seen = {}
app.serve = lambda _, **where: seen.update(where)
app.main()
address = seen["sockets"][0].getsockname()[0] if "sockets" in seen else seen["host"]
print(address)
""", BIND="", PORT="0", PROXY_HOPS="")
    assert out.stdout.strip() == "127.0.0.1", out.stderr
