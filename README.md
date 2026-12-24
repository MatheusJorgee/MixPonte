# MixPonte (nome provisório)

Página local que lê um mix do YouTube e cria uma playlist privada no Spotify, depois de você conferir as músicas.

## Preparar

1. Você precisa de Spotify Premium e de Python (testado com 3.12).
2. Em <https://developer.spotify.com/dashboard>, crie um app (Web API).
3. No app, cadastre o Redirect URI exatamente assim: `http://127.0.0.1:8888/callback`
4. Copie `.env.example` para `.env` e preencha `SPOTIFY_CLIENT_ID`. Não é preciso client secret.
5. Instale (Windows, PowerShell):

       python -m venv .venv
       .venv\Scripts\pip install -r requirements.txt

## Usar

    .venv\Scripts\python app.py

Abra <http://127.0.0.1:8888> (use `127.0.0.1`, não `localhost`) e cole o link do mix.

O token do Spotify fica só na memória: ao fechar o programa, é preciso entrar de novo.

## Testes

    .venv\Scripts\python -m pytest -v
