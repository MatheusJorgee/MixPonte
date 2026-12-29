"""MixPonte: página local que leva um mix, uma playlist do YouTube ou uma lista para o Spotify.

Só liga o servidor; o programa está na pasta mixponte."""
import os
import socket
import sys
import webbrowser

from waitress import serve
from werkzeug.serving import ThreadedWSGIServer
from werkzeug.serving import WSGIRequestHandler

from mixponte import config
from mixponte import demo
from mixponte.config import URL, setting
from mixponte.web import app


class Handler(WSGIRequestHandler):
    def version_string(self):
        return "MixPonte"  # sem dizer as versões do Python e do servidor

    def log_request(self, *args):
        self.path = self.path.split("?")[0]  # a volta do login traz o code na URL
        super().log_request(*args)


class Server(ThreadedWSGIServer):
    """Porta só desta instância: no Windows outro programa poderia escutar junto e receber o cookie."""
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def exclusive_socket(host, port):
    """No Windows o waitress deixaria outro programa escutar na mesma porta."""
    server = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    server.bind((host, port))
    return server


def local_host():
    """No computador só ele mesmo; o 0.0.0.0 é do contêiner, onde quem limita o acesso é o `-p` do Docker."""
    return "0.0.0.0" if setting("MIXPONTE_CONTAINER") == "1" else "127.0.0.1"


def main():
    unknown = [option for option in sys.argv[1:] if option not in ("--demo", "--abrir")]
    if unknown:  # "--Demo" ignorado abriria o app de verdade para quem queria a demonstração
        sys.exit(f"Opção desconhecida: {' '.join(unknown)}. Use --demo ou --abrir.")
    if "--demo" in sys.argv:
        demo.install()
        print("Modo demonstração: músicas inventadas, nada é criado no Spotify.")
    if config.PUBLIC:  # o https fica com o proxy do serviço; BIND=0.0.0.0 só se ele vier de fora da máquina
        host, port = setting("BIND", "127.0.0.1"), int(setting("PORT", "8888"))
        where = {"sockets": [exclusive_socket(host, port)]} if os.name == "nt" else {"host": host, "port": port}
        serve(app, **where, threads=16, ident="MixPonte", max_request_body_size=9 * 1024 * 1024,
              clear_untrusted_proxy_headers=False)
        return
    try:
        server = Server(local_host(), 8888, app, handler=Handler)
    except SystemExit:  # o Werkzeug sai assim quando a porta está ocupada
        print(f"A porta 8888 já está em uso. Se o MixPonte já está aberto, abra {URL} no navegador; "
              "se não, feche o programa que está usando a porta.")
        sys.exit(1)
    print(f"MixPonte em {URL} (Ctrl+C para fechar)")
    if "--abrir" in sys.argv:
        webbrowser.open(URL)
    server.serve_forever()


if __name__ == "__main__":
    main()
