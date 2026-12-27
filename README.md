# MixPonte (nome provisório)

Página local que cria uma playlist privada no Spotify a partir de um mix do YouTube, de uma playlist do YouTube, de uma lista de músicas em texto ou do nome de uma música. Nada é criado antes de você conferir e confirmar.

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

Ou dê dois cliques em `MixPonte.bat`, que abre a página e liga o programa.

Abra <http://127.0.0.1:8888> (use `127.0.0.1`, não `localhost`). Há um campo só; o app entende sozinho o que você colou:

- **Link de mix** do YouTube ou YouTube Music (`list=RD...`, até 50 músicas).
- **Link de um vídeo** (`youtu.be/...`, `watch?v=...` ou `shorts/...`): carrega o mix daquele vídeo.
- **Link de playlist** ou álbum (`list=PL...` ou `OLAK5uy_...`), pública ou não listada. Entram até 100 músicas; o app avisa quando corta.
- **Várias linhas**: lista com uma música por linha, `Artista - Música` (até 100). Linha sem artista vai para "Conferir".
- **Uma linha de texto**: nome de música ou de artista. O app usa o primeiro resultado do YouTube Music, carrega o mix dessa música e mostra na prévia qual foi ("Mix a partir de «Título – Artista»").

Outros links são recusados com um aviso. Enter busca, Shift+Enter pula linha, e colar um link de vídeo, mix ou playlist já inicia a busca. Na prévia você escolhe nome, capa e músicas e clica em "Criar playlist privada"; no resultado ainda dá para mudar o nome e a capa e acrescentar músicas.

Em cada música de "Conferir" ou "Não encontradas", **Buscar outro nome** procura no Spotify o que você escrever e mostra até 5 resultados para escolher. O que já estava marcado continua marcado, e nada entra na playlist sem o clique de criar ou acrescentar.

Você entra no Spotify uma vez em cada navegador: o login fica salvo na pasta `.contas/logins`, dentro da pasta do programa. Quem tiver esses arquivos consegue alterar suas playlists privadas; não os compartilhe. "Sair ou trocar de conta" apaga o do seu navegador. Use o MixPonte só em um computador em que você confia: o navegador envia o cookie do login a qualquer programa que responda em outra porta de 127.0.0.1. Confira o nome da conta antes de criar uma playlist. Cada navegador tem sua própria conferência, e um não vê a do outro.

No fim da prévia e do resultado dá para **baixar a lista original** inteira, na ordem lida: em `.txt` (`Artista - Música`, só com o primeiro artista, que você pode colar de volta no app) ou em `.csv` para o Excel.

**Histórico**, no topo, mostra as playlists criadas: data, nome, link e quantidade de músicas. Cada conta do Spotify tem o seu, na pasta `.contas/historicos`; apague o arquivo para limpar. Sair do Spotify não apaga o histórico, mas ele só aparece para a mesma conta.

Cada busca é anotada em `.resultados.jsonl` (músicas da origem e candidatos, sem tokens), para ajustar a comparação.

O que o Spotify já respondeu fica guardado por 7 dias em `.buscas.json` (até 1000 buscas, só dados públicos das músicas, sem login), para uma música repetida aparecer na hora. Pode apagar o arquivo quando quiser.

Se você já usava uma versão anterior, o Spotify vai pedir permissão de novo (agora inclui enviar a capa).

## Atalho na área de trabalho

No Explorador de Arquivos, clique com o botão direito em `MixPonte.bat`, escolha **Mostrar mais opções** > **Enviar para** > **Área de trabalho (criar atalho)**. Para parar o programa, feche a janela preta.

## Testes

    .venv\Scripts\python -m pytest -v

## Publicar

No seu computador nada disto é preciso. Para colocar num servidor, defina as variáveis de ambiente:

- `PUBLIC_URL`: o endereço do site, com `https://`. Liga o modo publicado.
- `MIXPONTE_KEY`: criptografa os logins salvos. Gere uma vez com `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` e guarde no cofre de segredos do serviço, nunca no git. Se trocar, todos entram de novo.
- `SPOTIFY_CLIENT_ID`: como no computador.
- `PORT` e `BIND`: porta (8888) e interface (127.0.0.1). Em serviços como Render, Railway e Fly.io use `BIND=0.0.0.0`.
- `PROXY_HOPS`: quantos proxies há na frente do app (1). Um número maior que o real deixa burlar o limite por minuto.

No painel do Spotify, cadastre `PUBLIC_URL` + `/callback` como Redirect URI. Depois rode `python app.py`.

O app não faz HTTPS sozinho: o serviço de hospedagem ou um proxy (Caddy, nginx) faz. Rode um processo só, porque as sessões ficam na memória dele. A pasta `.contas` precisa sobreviver a reinícios. Não copie para o servidor o `.contas`, o `.historico.json` nem o `.resultados.jsonl` do seu computador. E o Spotify libera o app para apenas 5 contas cadastradas enquanto ele estiver em modo de desenvolvimento.
